
import streamlit as st
import os
import re
import json
import time
import zipfile
import subprocess
import tempfile
from pathlib import Path

import yt_dlp
from google import genai
from google.genai import types

# =====================================
# NEXVYRO AI CLIPPER
# =====================================

st.set_page_config(
    page_title="Nexvyro AI Clipper",
    page_icon="🎬",
    layout="wide"
)

MODEL = "gemini-2.5-flash"
MAX_SIZE = 500 * 1024 * 1024
MAX_DURATION = 3600

st.title("🎬 Nexvyro AI Clipper")
st.caption("Turn long videos into engaging short videos with AI")

# =====================================
# HELPER FUNCTIONS
# =====================================

def run_command(command):
    result = subprocess.run(
        command,
        capture_output=True,
        text=True
    )

    if result.returncode != 0:
        raise RuntimeError(result.stderr[-2000:])

    return result.stdout


def get_duration(video_path):
    output = run_command([
        "ffprobe",
        "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        str(video_path)
    ])

    return float(output.strip())


def download_youtube(url, folder, status):

    options = {
        "format": "bv*+ba/b",
        "merge_output_format": "mp4",
        "outtmpl": str(folder / "nexvyro_video.%(ext)s"),
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "force_ipv4": True,
        "retries": 10,
        "fragment_retries": 10,
        "socket_timeout": 30,
        "max_filesize": MAX_SIZE,
        "js_runtimes": {"node": {}},
        "remote_components": ["ejs:github"],
        "progress_hooks": [
            lambda d: status.info(
                "Downloading YouTube video..."
                if d["status"] == "downloading"
                else "Download completed..."
            )
        ]
    }

    with yt_dlp.YoutubeDL(options) as ydl:

        info = ydl.extract_info(url, download=False)

        duration = info.get("duration")

        if not duration:
            raise ValueError("Could not detect video duration.")

        if duration > MAX_DURATION:
            raise ValueError("Maximum video duration is 1 hour.")

        ydl.download([url])

    files = list(folder.glob("nexvyro_video.*"))

    if not files:
        raise RuntimeError("YouTube download failed.")

    video_path = files[0]

    if video_path.stat().st_size > MAX_SIZE:
        raise ValueError("Video exceeds 500 MB.")

    return video_path


def extract_json(text):

    text = re.sub(
        r"```(?:json)?",
        "",
        text,
        flags=re.IGNORECASE
    )

    text = text.replace("```", "").strip()

    match = re.search(r"\{.*\}", text, re.DOTALL)

    if not match:
        raise ValueError("Invalid AI response.")

    return json.loads(match.group())


def wait_for_gemini(client, uploaded):

    for attempt in range(120):

        uploaded = client.files.get(
            name=uploaded.name
        )

        state = getattr(
            uploaded.state,
            "name",
            str(uploaded.state)
        ).upper()

        if "ACTIVE" in state:
            return uploaded

        if "FAILED" in state:
            raise RuntimeError("Gemini video processing failed.")

        time.sleep(5)

    raise TimeoutError("Gemini processing timed out.")


def analyze_video(
    client,
    uploaded,
    duration,
    clip_count,
    clip_seconds
):

    prompt = f"""
You are a professional short-form video editor.

Analyze this uploaded video.

Video duration: {duration} seconds.
Number of clips: {clip_count}.
Required clip duration: approximately {clip_seconds} seconds.

Find the most interesting moments.

Prioritize:
- Strong hooks
- Funny moments
- Interesting conversations
- Surprising moments
- Emotional moments
- Valuable information

Return ONLY valid JSON:

{{
  "clips": [
    {{
      "start": 10,
      "end": 160,
      "title": "Interesting moment",
      "reason": "Why this moment is engaging"
    }}
  ]
}}

Rules:
- Timestamps must be in seconds.
- Each clip must be at least {clip_seconds} seconds.
- Each clip must not exceed 300 seconds.
- Do not exceed the video duration.
- Never invent timestamps.
- Choose different moments.
"""

    response = client.models.generate_content(
        model=MODEL,
        contents=[uploaded, prompt]
    )

    if not response.text:
        raise RuntimeError("Gemini returned an empty response.")

    data = extract_json(response.text)

    return data.get("clips", [])


def render_clip(video_path, output_path, start, length):

    run_command([
        "ffmpeg",
        "-y",
        "-ss", str(start),
        "-i", str(video_path),
        "-t", str(length),
        "-vf",
        "scale=720:1280:force_original_aspect_ratio=increase,"
        "crop=720:1280,setsar=1",
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "23",
        "-c:a", "aac",
        "-b:a", "128k",
        "-pix_fmt", "yuv420p",
        "-movflags", "+faststart",
        str(output_path)
    ])


# =====================================
# VIDEO SOURCE
# =====================================

st.subheader("1. Choose video source")

source = st.radio(
    "Select source",
    ["YouTube Link", "Upload Video"],
    horizontal=True
)

youtube_url = ""
video = None

if source == "YouTube Link":

    youtube_url = st.text_input(
        "YouTube Video URL",
        placeholder="https://www.youtube.com/watch?v=..."
    )

else:

    video = st.file_uploader(
        "Upload video",
        type=["mp4", "mov", "mkv", "webm"]
    )

    if video:

        size_mb = video.size / (1024 * 1024)

        st.write(f"File size: {size_mb:.1f} MB")

        if video.size > MAX_SIZE:
            st.error("Maximum upload size is 500 MB.")


# =====================================
# CLIP SETTINGS
# =====================================

st.subheader("2. Clip settings")

col1, col2 = st.columns(2)

with col1:

    clip_count = st.selectbox(
        "Number of clips",
        [1, 2, 3, 5, 10],
        index=2
    )

with col2:

    clip_minutes = st.selectbox(
        "Clip duration",
        [2, 3, 4, 5],
        index=1,
        format_func=lambda x: f"{x} minutes"
    )


# =====================================
# GEMINI API
# =====================================

api_key = st.text_input(
    "Gemini API Key",
    type="password",
    placeholder="Enter Gemini API Key"
)

st.caption("Maximum video duration: 1 hour")
st.caption("Maximum upload size: 500 MB")
st.caption("Output format: Vertical 9:16 MP4")


# =====================================
# MAIN PROCESSING
# =====================================

if st.button(
    "🚀 Generate AI Clips",
    type="primary",
    use_container_width=True
):

    if not api_key:

        st.error("Enter your Gemini API key.")

    elif source == "YouTube Link" and not youtube_url.strip():

        st.error("Enter a YouTube video URL.")

    elif source == "Upload Video" and video is None:

        st.error("Upload a video first.")

    elif source == "Upload Video" and video.size > MAX_SIZE:

        st.error("Video exceeds 500 MB.")

    elif source == "YouTube Link" and not re.match(
        r"^https?://(www\.)?(youtube\.com|youtu\.be)/",
        youtube_url.strip()
    ):

        st.error("Enter a valid YouTube URL.")

    else:

        client = None
        uploaded = None

        try:

            client = genai.Client(api_key=api_key)

            with tempfile.TemporaryDirectory() as temp:

                folder = Path(temp)

                status = st.empty()
                progress = st.progress(0)

                # SAVE OR DOWNLOAD VIDEO

                if source == "Upload Video":

                    status.info("Saving uploaded video...")

                    video_path = folder / "nexvyro_video.mp4"

                    with open(video_path, "wb") as f:
                        f.write(video.getvalue())

                else:

                    status.info("Downloading YouTube video...")

                    video_path = download_youtube(
                        youtube_url.strip(),
                        folder,
                        status
                    )

                progress.progress(15)

                # CHECK VIDEO

                status.info("Checking video...")

                duration = get_duration(video_path)

                if duration <= 0 or duration > MAX_DURATION:

                    raise ValueError(
                        "Video must be between 1 second and 1 hour."
                    )

                required_seconds = clip_minutes * 60

                if duration < required_seconds:

                    raise ValueError(
                        "Video is shorter than selected clip duration."
                    )

                progress.progress(25)

                # GEMINI UPLOAD
                # ASCII ONLY FILENAME

                status.info("Uploading video to Gemini...")

                uploaded = client.files.upload(
                    file=str(video_path),
                    config=types.UploadFileConfig(
                        display_name="nexvyro_video.mp4"
                    )
                )

                progress.progress(30)

                # WAIT FOR GEMINI

                status.info("Gemini is processing your video...")

                uploaded = wait_for_gemini(
                    client,
                    uploaded
                )

                progress.progress(40)

                # AI ANALYSIS

                status.info("AI is finding the best moments...")

                clips = analyze_video(
                    client,
                    uploaded,
                    duration,
                    int(clip_count),
                    int(required_seconds)
                )

                if not clips:

                    raise RuntimeError(
                        "AI could not find suitable clips."
                    )

                progress.progress(50)

                # RENDER CLIPS

                output_dir = folder / "clips"
                output_dir.mkdir()

                valid_clips = []

                for index, clip in enumerate(clips, start=1):

                    try:

                        start = float(clip["start"])
                        end = float(clip["end"])

                        if start < 0 or end > duration or end <= start:
                            continue

                        length = end - start

                        if length < required_seconds or length > 300:
                            continue

                        output = output_dir / f"clip_{index:02d}.mp4"

                        status.info(
                            f"Creating clip {index} of {len(clips)}..."
                        )

                        render_clip(
                            video_path,
                            output,
                            start,
                            length
                        )

                        if output.exists() and output.stat().st_size > 0:

                            valid_clips.append({
                                "file": output,
                                "title": str(
                                    clip.get("title", f"Clip {index}")
                                ),
                                "reason": str(
                                    clip.get("reason", "")
                                )
                            })

                    except Exception as clip_error:

                        st.warning(
                            f"Clip {index} skipped: {clip_error}"
                        )

                    progress.progress(
                        50 + int(40 * index / len(clips))
                    )

                if not valid_clips:

                    raise RuntimeError(
                        "No valid clips could be created."
                    )

                # ZIP CREATION

                status.info("Preparing ZIP download...")

                zip_path = folder / "Nexvyro_Clips.zip"

                with zipfile.ZipFile(
                    zip_path,
                    "w",
                    zipfile.ZIP_DEFLATED
                ) as archive:

                    for item in valid_clips:

                        archive.write(
                            item["file"],
                            arcname=item["file"].name
                        )

                zip_data = zip_path.read_bytes()

                progress.progress(100)

                status.success(
                    f"Successfully created {len(valid_clips)} clips!"
                )

                # PREVIEW

                st.subheader("3. Your AI Clips")

                for item in valid_clips:

                    st.write(f"**{item['title']}**")

                    st.caption(item["reason"])

                    st.video(str(item["file"]))

                # DOWNLOAD

                st.download_button(
                    "⬇️ Download All Clips ZIP",
                    data=zip_data,
                    file_name="Nexvyro_Clips.zip",
                    mime="application/zip",
                    use_container_width=True
                )

                # GEMINI FILE CLEANUP

                try:

                    if uploaded:

                        client.files.delete(
                            name=uploaded.name
                        )

                except Exception:

                    pass

        except Exception as error:

            st.error(
                f"Processing failed: {str(error)}"
            )

st.divider()

st.caption(
    "Nexvyro AI Clipper | Powered by Gemini AI"
      )
  
