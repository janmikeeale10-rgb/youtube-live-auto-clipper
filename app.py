
import os
import re
import json
import time
import shutil
import zipfile
import subprocess
import tempfile
from pathlib import Path

import streamlit as st
import yt_dlp
from google import genai
from google.genai import types


# ==========================================
# NEXVYRO AI CLIPPER
# ==========================================

st.set_page_config(
    page_title="Nexvyro AI Clipper",
    page_icon="🎬",
    layout="wide"
)

MAX_FILE_SIZE = 300 * 1024 * 1024
MAX_VIDEO_DURATION = 3600
DEFAULT_MODEL = "gemini-3.5-flash-lite"

st.title("🎬 Nexvyro AI Clipper")
st.caption("AI-powered video clipping | Original quality preservation")


# ==========================================
# SIDEBAR SETTINGS
# ==========================================

with st.sidebar:
    st.header("⚙️ Settings")

    api_key = st.text_input(
        "Gemini API Key",
        type="password",
        help="Enter your Google Gemini API key"
    )

    model_name = st.text_input(
        "Gemini Model",
        value=DEFAULT_MODEL
    )

    st.divider()

    number_of_clips = st.slider(
        "Number of Clips",
        min_value=1,
        max_value=20,
        value=5
    )

    clip_length = st.slider(
        "Clip Duration (Seconds)",
        min_value=15,
        max_value=90,
        value=45
    )

    st.divider()

    st.markdown("### 🎥 Video Limits")
    st.write("Maximum upload: 300 MB")
    st.write("Maximum video duration: 1 hour")
    st.write("Maximum clips: 20")

    st.markdown("---")
    st.caption("Nexvyro AI Clipper")


# ==========================================
# FFMPEG CHECK
# ==========================================

def check_ffmpeg():
    return (
        shutil.which("ffmpeg") is not None
        and shutil.which("ffprobe") is not None
    )


# ==========================================
# VIDEO INFORMATION
# ==========================================

def get_video_info(video_path):

    command = [
        "ffprobe",
        "-v", "error",
        "-show_entries",
        "format=duration,bit_rate:stream=codec_name,width,height,r_frame_rate,codec_type,bit_rate",
        "-of", "json",
        str(video_path)
    ]

    result = subprocess.run(
        command,
        capture_output=True,
        text=True,
        check=True
    )

    return json.loads(result.stdout)


def get_duration(video_path):

    info = get_video_info(video_path)

    return float(info["format"]["duration"])


# ==========================================
# YOUTUBE DOWNLOAD
# ==========================================

def download_youtube_video(url, folder, progress_text):

    output_template = str(folder / "source.%(ext)s")

    options = {
        "format": "bv*+ba/b",
        "outtmpl": output_template,
        "merge_output_format": "mp4",
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "retries": 10,
        "fragment_retries": 10,
        "extractor_retries": 5,
        "socket_timeout": 30,
        "force_ipv4": True,
        "max_filesize": MAX_FILE_SIZE,

        "js_runtimes": {
            "node": {}
        },

        "remote_components": [
            "ejs:github"
        ],

        "progress_hooks": [
            lambda d: progress_text(
                "Downloading video..."
                if d["status"] == "downloading"
                else "Download complete..."
            )
        ]
    }

    with yt_dlp.YoutubeDL(options) as downloader:
        downloader.download([url])

    files = [
        p for p in folder.glob("source.*")
        if p.is_file()
        and not p.name.endswith(".part")
    ]

    if not files:
        raise Exception("Video download failed.")

    video_path = max(
        files,
        key=lambda p: p.stat().st_size
    )

    if video_path.stat().st_size > MAX_FILE_SIZE:
        raise Exception("Downloaded video exceeds 300 MB.")

    return video_path


# ==========================================
# GEMINI VIDEO ANALYSIS
# ==========================================

def analyze_video(video_path, api_key, model_name,
                  number_of_clips, clip_length):

    client = genai.Client(api_key=api_key)

    uploaded_file = None

    try:

        uploaded_file = client.files.upload(
            file=str(video_path)
        )

        status_text = st.empty()

        while True:

            uploaded_file = client.files.get(
                name=uploaded_file.name
            )

            state = str(uploaded_file.state).upper()

            if "ACTIVE" in state:
                break

            if "FAILED" in state:
                raise Exception(
                    "Gemini video processing failed."
                )

            status_text.info(
                "Gemini is processing your video..."
            )

            time.sleep(5)

        status_text.success(
            "Video ready for AI analysis!"
        )

        prompt = f"""
You are an expert viral video editor.

Analyze the entire video carefully.

Find the {number_of_clips} most interesting,
engaging and valuable moments.

Requirements:

1. Each clip should be approximately
   {clip_length} seconds long.

2. Avoid boring moments.

3. Prefer funny, exciting, emotional,
   surprising or informative moments.

4. Select moments that make sense independently.

5. Do not invent timestamps.

6. Every timestamp must be inside the video duration.

Return ONLY valid JSON in this format:

{{
  "clips": [
    {{
      "start": 10.0,
      "end": 55.0,
      "title": "Interesting moment",
      "reason": "Why this moment is engaging"
    }}
  ]
}}

Return no more than {number_of_clips} clips.
"""

        response = client.models.generate_content(
            model=model_name,
            contents=[
                types.Part.from_uri(
                    file_uri=uploaded_file.uri,
                    mime_type=uploaded_file.mime_type
                ),
                prompt
            ],
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=0.2
            )
        )

        result = json.loads(response.text)

        return result.get("clips", [])

    finally:

        if uploaded_file is not None:

            try:
                client.files.delete(
                    name=uploaded_file.name
                )
            except Exception:
                pass


# ==========================================
# CLEAN CLIP TITLE
# ==========================================

def safe_filename(title):

    title = re.sub(
        r"[^a-zA-Z0-9_-]",
        "_",
        str(title)
    )

    title = re.sub(
        r"_+",
        "_",
        title
    )

    return title[:45] or "Nexvyro_Clip"


# ==========================================
# ORIGINAL QUALITY CLIP EXPORT
# ==========================================

def create_clip(
    video_path,
    output_path,
    start,
    end
):

    duration = end - start

    if duration <= 0:
        raise Exception("Invalid clip duration.")

    command = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel", "error",
        "-y",

        "-i", str(video_path),

        "-ss", str(start),
        "-t", str(duration),

        "-map", "0",
        "-c", "copy",

        "-avoid_negative_ts", "make_zero"
    ]

    if output_path.suffix.lower() == ".mp4":
        command.extend([
            "-movflags", "+faststart"
        ])

    command.append(str(output_path))

    subprocess.run(
        command,
        capture_output=True,
        text=True,
        check=True
    )


# ==========================================
# MAIN INTERFACE
# ==========================================

if not check_ffmpeg():

    st.error(
        "FFmpeg or FFprobe is missing. "
        "Check packages.txt."
    )

    st.stop()


input_method = st.radio(
    "Choose Video Input",
    [
        "Upload Video",
        "YouTube Link"
    ],
    horizontal=True
)


uploaded_video = None
youtube_url = None


if input_method == "Upload Video":

    uploaded_video = st.file_uploader(
        "Upload your video",
        type=[
            "mp4",
            "mov",
            "mkv",
            "webm",
            "avi",
            "m4v"
        ]
    )

else:

    youtube_url = st.text_input(
        "Paste YouTube Video URL",
        placeholder="https://www.youtube.com/watch?v=..."
    )


st.divider()


# ==========================================
# PROCESS VIDEO
# ==========================================

if st.button(
    "🚀 Generate AI Clips",
    type="primary",
    use_container_width=True
):

    if not api_key:
        st.error("Please enter your Gemini API key.")

    elif (
        input_method == "Upload Video"
        and uploaded_video is None
    ):
        st.error("Please upload a video.")

    elif (
        input_method == "YouTube Link"
        and not youtube_url
    ):
        st.error("Please enter a YouTube URL.")

    else:

        try:

            with tempfile.TemporaryDirectory() as temp:

                work_dir = Path(temp)

                # --------------------------
                # GET SOURCE VIDEO
                # --------------------------

                if input_method == "Upload Video":

                    if uploaded_video.size > MAX_FILE_SIZE:
                        raise Exception(
                            "Video must be 300 MB or smaller."
                        )

                    suffix = Path(
                        uploaded_video.name
                    ).suffix.lower()

                    video_path = (
                        work_dir / ("source" + suffix)
                    )

                    with open(video_path, "wb") as f:
                        f.write(uploaded_video.getbuffer())

                else:

                    download_status = st.empty()

                    video_path = download_youtube_video(
                        youtube_url,
                        work_dir,
                        download_status.info
                    )

                # --------------------------
                # CHECK VIDEO
                # --------------------------

                duration = get_duration(video_path)

                if duration > MAX_VIDEO_DURATION:
                    raise Exception(
                        "Maximum video duration is 1 hour."
                    )

                if duration < 15:
                    raise Exception(
                        "Video is too short."
                    )

                video_info = get_video_info(video_path)

                st.success("Video loaded successfully!")

                with st.expander("Original Video Information"):

                    st.json(video_info)

                # --------------------------
                # GEMINI ANALYSIS
                # --------------------------

                with st.spinner(
                    "Gemini AI is finding the best moments..."
                ):

                    clips = analyze_video(
                        video_path,
                        api_key,
                        model_name,
                        number_of_clips,
                        clip_length
                    )

                if not clips:
                    raise Exception(
                        "Gemini could not find suitable clips."
                    )

                # --------------------------
                # CREATE CLIPS
                # --------------------------

                output_dir = work_dir / "clips"

                output_dir.mkdir(
                    parents=True,
                    exist_ok=True
                )

                progress = st.progress(0)

                status = st.empty()

                successful_clips = []

                for index, clip in enumerate(clips):

                    start = float(clip["start"])
                    end = float(clip["end"])

                    start = max(0, start)
                    end = min(duration, end)

                    if (
                        end <= start
                        or end - start < 15
                        or end - start > 90
                    ):
                        continue

                    title = safe_filename(
                        clip.get(
                            "title",
                            f"Clip_{index + 1}"
                        )
                    )

                    extension = video_path.suffix.lower()

                    output_path = (
                        output_dir /
                        f"Nexvyro_{index + 1}_{title}{extension}"
                    )

                    status.info(
                        f"Creating clip {index + 1}..."
                    )

                    try:

                        create_clip(
                            video_path,
                            output_path,
                            start,
                            end
                        )

                        if (
                            output_path.exists()
                            and output_path.stat().st_size > 0
                        ):

                            successful_clips.append({
                                "path": output_path,
                                "title": clip.get(
                                    "title",
                                    title
                                ),
                                "reason": clip.get(
                                    "reason",
                                    ""
                                ),
                                "start": start,
                                "end": end
                            })

                    except Exception as clip_error:

                        st.warning(
                            f"Clip {index + 1} failed: "
                            f"{clip_error}"
                        )

                    progress.progress(
                        (index + 1) / len(clips)
                    )

                if not successful_clips:
                    raise Exception(
                        "No clips could be exported."
                    )

                # --------------------------
                # ZIP DOWNLOAD
                # --------------------------

                zip_path = work_dir / "Nexvyro_Clips.zip"

                with zipfile.ZipFile(
                    zip_path,
                    "w",
                    zipfile.ZIP_DEFLATED
                ) as archive:

                    for clip in successful_clips:

                        archive.write(
                            clip["path"],
                            arcname=clip["path"].name
                        )

                # --------------------------
                # SHOW RESULTS
                # --------------------------

                st.session_state["nexvyro_clips"] = [
                    {
                        "name": c["path"].name,
                        "title": c["title"],
                        "reason": c["reason"],
                        "start": c["start"],
                        "end": c["end"],
                        "data": c["path"].read_bytes()
                    }
                    for c in successful_clips
                ]

                st.session_state["nexvyro_zip"] = (
                    zip_path.read_bytes()
                )

            status.success(
                "🎉 Your Nexvyro clips are ready!"
            )

        except Exception as error:

            st.error(
                f"Processing failed: {error}"
            )


# ==========================================
# DOWNLOAD RESULTS
# ==========================================

if st.session_state.get("nexvyro_clips"):

    st.divider()

    st.header("🎬 Your AI Clips")

    st.download_button(
        "📦 Download All Clips (ZIP)",
        data=st.session_state["nexvyro_zip"],
        file_name="Nexvyro_Clips.zip",
        mime="application/zip",
        use_container_width=True
    )

    for index, clip in enumerate(
        st.session_state["nexvyro_clips"]
    ):

        with st.container(border=True):

            st.subheader(
                f"{index + 1}. {clip['title']}"
            )

            st.write(clip["reason"])

            st.caption(
                f"Start: {clip['start']:.2f}s | "
                f"End: {clip['end']:.2f}s"
            )

            st.download_button(
                "⬇️ Download Clip",
                data=clip["data"],
                file_name=clip["name"],
                mime="application/octet-stream",
                key=f"download_{index}",
                use_container_width=True
            )

    st.success(
        "Nexvyro AI Clipper - Processing completed!"
)
