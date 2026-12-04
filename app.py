
import os
import re
import json
import time
import shutil
import zipfile
import subprocess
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

BASE = Path(".")
DOWNLOADS = BASE / "downloads"
CLIPS = BASE / "clips"
TEMP = BASE / "temp"

for folder in [DOWNLOADS, CLIPS, TEMP]:
    folder.mkdir(exist_ok=True)

MODEL = "gemini-3.5-flash-lite"
MAX_VIDEO_MB = 500
MAX_VIDEO_SECONDS = 3600

st.title("🎬 NEXVYRO AI CLIPPER")
st.caption("AI Highlights • Auto Captions • Gaming Shorts")


# ==========================================
# SETTINGS
# ==========================================

st.sidebar.title("⚙️ Settings")

clip_min = st.sidebar.slider(
    "Minimum Clip Duration (minutes)",
    min_value=1,
    max_value=5,
    value=1
)

clip_max = st.sidebar.slider(
    "Maximum Clip Duration (minutes)",
    min_value=clip_min,
    max_value=5,
    value=5
)

max_clips = st.sidebar.slider(
    "Maximum Number of Clips",
    min_value=1,
    max_value=10,
    value=5
)

make_shorts = st.sidebar.checkbox(
    "Create 9:16 Shorts",
    value=True
)

add_captions = st.sidebar.checkbox(
    "Automatic Captions",
    value=True
)

st.sidebar.info("Maximum video duration: 1 hour")
st.sidebar.info("Maximum video size: 500 MB")


# ==========================================
# GEMINI API KEY
# ==========================================

api_key = os.getenv("GEMINI_API_KEY", "")

try:
    api_key = st.secrets.get(
        "GEMINI_API_KEY",
        api_key
    )
except Exception:
    pass

if not api_key:
    api_key = st.sidebar.text_input(
        "Gemini API Key",
        type="password"
    )


# ==========================================
# COMMON FUNCTIONS
# ==========================================

def run_command(command):

    result = subprocess.run(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True
    )

    if result.returncode != 0:
        raise RuntimeError(
            result.stderr[-3000:]
        )

    return result.stdout


def check_tools():

    for tool in ["ffmpeg", "ffprobe"]:

        if not shutil.which(tool):
            raise RuntimeError(
                tool + " is not installed."
            )


def get_info(video):

    output = run_command([
        "ffprobe",
        "-v", "error",
        "-select_streams", "v:0",
        "-show_entries",
        "format=duration,size:stream=width,height",
        "-of", "json",
        str(video)
    ])

    data = json.loads(output)

    duration = float(
        data["format"]["duration"]
    )

    size = int(
        data["format"].get("size", 0)
    )

    streams = data.get("streams", [])

    if not streams:
        raise RuntimeError(
            "No video stream found."
        )

    width = int(streams[0]["width"])
    height = int(streams[0]["height"])

    if duration <= 0:
        raise RuntimeError(
            "Invalid video duration."
        )

    if duration > MAX_VIDEO_SECONDS:
        raise RuntimeError(
            "Video exceeds 1 hour."
        )

    if size > MAX_VIDEO_MB * 1024 * 1024:
        raise RuntimeError(
            "Video exceeds 500 MB."
        )

    return duration, size, width, height


# ==========================================
# YOUTUBE DOWNLOAD
# ==========================================

def download_youtube(url):

    for old in DOWNLOADS.glob("source.*"):
        old.unlink()

    options = {
        "format": "bv*+ba/b",
        "outtmpl": str(
            DOWNLOADS / "source.%(ext)s"
        ),
        "merge_output_format": "mp4",
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "retries": 5,
        "fragment_retries": 5,
        "force_ipv4": True,
        "socket_timeout": 30,
        "max_filesize": MAX_VIDEO_MB * 1024 * 1024,
        "match_filter": yt_dlp.utils.match_filter_func(
            "duration <= 3600"
        ),
        "js_runtimes": {
            "node": {}
        },
        "remote_components": [
            "ejs:github"
        ]
    }

    with yt_dlp.YoutubeDL(options) as ydl:
        ydl.download([url])

    files = [
        f for f in DOWNLOADS.glob("source.*")
        if f.suffix.lower() in [
            ".mp4",
            ".mkv",
            ".webm",
            ".mov"
        ]
    ]

    if not files:
        raise RuntimeError(
            "Downloaded video not found."
        )

    return files[0]


# ==========================================
# GEMINI VIDEO ANALYSIS
# ==========================================

def analyze_video(video_path, duration, client):

    status = st.empty()

    status.info(
        "Uploading video to Gemini AI..."
    )

    uploaded = client.files.upload(
        file=str(video_path)
    )

    while uploaded.state.name == "PROCESSING":

        time.sleep(5)

        uploaded = client.files.get(
            name=uploaded.name
        )

    if uploaded.state.name == "FAILED":
        raise RuntimeError(
            "Gemini could not process this video."
        )

    status.success(
        "Video uploaded to Gemini."
    )

    prompt = f"""
You are an expert gaming video editor.

Analyze this complete video.

Video duration: {duration} seconds.

Find the most interesting real moments:
- Exciting gameplay
- Funny moments
- Important kills
- Reactions
- Unexpected events
- Clutch moments
- Interesting conversations

Select up to {max_clips} clips.

Each clip must be between
{clip_min * 60} and {clip_max * 60} seconds.

Rules:
1. Never invent timestamps.
2. Do not select overlapping clips.
3. Use real moments from the video.
4. Keep clips inside the video duration.
5. Rank the most interesting moments first.
6. Captions must contain understandable speech only.
7. Use empty captions if speech is unclear.

Return ONLY valid JSON:

{{
  "clips": [
    {{
      "title": "Clip title",
      "start": 120,
      "end": 240,
      "reason": "Why this moment is interesting",
      "captions": [
        {{
          "start": 0,
          "end": 3,
          "text": "Caption text"
        }}
      ]
    }}
  ]
}}

Caption timestamps must be relative to the
beginning of each clip.
"""

    response = client.models.generate_content(
        model=MODEL,
        contents=[
            uploaded,
            prompt
        ],
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.3
        )
    )

    if not response.text:
        raise RuntimeError(
            "Gemini returned an empty response."
        )

    result = json.loads(response.text)

    return result.get("clips", [])


# ==========================================
# SUBTITLE FUNCTIONS
# ==========================================

def timestamp(seconds):

    seconds = max(0, float(seconds))

    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = int(seconds % 60)

    millis = int(
        (seconds - int(seconds)) * 1000
    )

    return (
        f"{hours:02}:"
        f"{minutes:02}:"
        f"{secs:02},"
        f"{millis:03}"
    )


def create_srt(captions, path):

    lines = []
    index = 1

    for caption in captions:

        start = float(
            caption.get("start", 0)
        )

        end = float(
            caption.get(
                "end",
                start + 2
            )
        )

        text = str(
            caption.get("text", "")
        ).strip()

        if not text or end <= start:
            continue

        lines.extend([
            str(index),
            f"{timestamp(start)} --> {timestamp(end)}",
            text,
            ""
        ])

        index += 1

    path.write_text(
        "\n".join(lines),
        encoding="utf-8"
    )


# ==========================================
# VIDEO CLIP CREATION
# ==========================================

def create_video(
    source,
    output,
    start,
    duration,
    captions,
    index,
    width,
    height
):

    subtitle_path = None

    if add_captions and captions:

        subtitle_path = (
            TEMP / f"captions_{index}.srt"
        )

        create_srt(
            captions,
            subtitle_path
        )

        if not subtitle_path.exists():
            subtitle_path = None

        elif subtitle_path.stat().st_size == 0:
            subtitle_path = None

    if make_shorts:

        # Assumption:
        # Facecam is at lower-left.
        # Gameplay is mainly on the right.

        face_x = 0
        face_y = int(height * 0.44)

        face_w = int(width * 0.32)
        face_h = height - face_y

        game_x = int(width * 0.32)
        game_y = 0

        game_w = width - game_x
        game_h = height

        face_w -= face_w % 2
        face_h -= face_h % 2
        game_w -= game_w % 2
        game_h -= game_h % 2

        if min(
            face_w,
            face_h,
            game_w,
            game_h
        ) < 2:

            raise RuntimeError(
                "Video resolution is too small for Shorts."
            )

        filters = (
            f"[0:v]split=2[face_src][game_src];"

            f"[face_src]"
            f"crop={face_w}:{face_h}:{face_x}:{face_y},"
            f"scale=1080:960:force_original_aspect_ratio=decrease,"
            f"pad=1080:960:(ow-iw)/2:(oh-ih)/2[face];"

            f"[game_src]"
            f"crop={game_w}:{game_h}:{game_x}:{game_y},"
            f"scale=1080:960:force_original_aspect_ratio=decrease,"
            f"pad=1080:960:(ow-iw)/2:(oh-ih)/2[game];"

            f"[face][game]vstack=inputs=2[out]"
        )

        if subtitle_path:

            escaped = (
                str(subtitle_path.resolve())
                .replace("\\", "/")
                .replace(":", "\\:")
                .replace("'", "\\'")
            )

            filters += (
                f";[out]subtitles='{escaped}':"
                "force_style='FontSize=18,"
                "Outline=2,Alignment=2,"
                "MarginV=35'[final]"
            )

            video_map = [
                "-filter_complex",
                filters,
                "-map",
                "[final]"
            ]

        else:

            video_map = [
                "-filter_complex",
                filters,
                "-map",
                "[out]"
            ]

    else:

        video_filter = "null"

        if subtitle_path:

            escaped = (
                str(subtitle_path.resolve())
                .replace("\\", "/")
                .replace(":", "\\:")
                .replace("'", "\\'")
            )

            video_filter += (
                f",subtitles='{escaped}':"
                "force_style='FontSize=18,"
                "Outline=2,Alignment=2,"
                "MarginV=35'"
            )

        video_map = [
            "-vf",
            video_filter
        ]

    command = [
        "ffmpeg",
        "-y",
        "-ss", str(start),
        "-i", str(source),
        "-t", str(duration),
        *video_map,
        "-map", "0:a?",
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "18",
        "-c:a", "aac",
        "-b:a", "192k",
        "-pix_fmt", "yuv420p",
        "-movflags", "+faststart",
        str(output)
    ]

    run_command(command)

    if not output.exists() or output.stat().st_size == 0:
        raise RuntimeError(
            "Clip creation failed."
        )


# ==========================================
# VIDEO SOURCE SELECTION
# ==========================================

st.header("📥 Select Your Video")

source_method = st.radio(
    "Choose video source",
    [
        "YouTube Video Link",
        "Upload Video"
    ],
    horizontal=True
)


# ==========================================
# YOUTUBE SOURCE
# ==========================================

if source_method == "YouTube Video Link":

    url = st.text_input(
        "Paste YouTube Video URL",
        placeholder="https://www.youtube.com/watch?v=..."
    )

    if st.button(
        "⬇️ Download Video",
        type="primary"
    ):

        if not url.strip():

            st.error(
                "Please enter a YouTube URL."
            )

        else:

            try:

                check_tools()

                with st.spinner(
                    "Downloading YouTube video..."
                ):

                    source = download_youtube(url)

                    duration, size, width, height = (
                        get_info(source)
                    )

                st.session_state["source"] = str(source)
                st.session_state["duration"] = duration
                st.session_state["width"] = width
                st.session_state["height"] = height

                st.success(
                    "Video downloaded successfully!"
                )

            except Exception as error:

                st.error(
                    f"Download failed: {error}"
                )


# ==========================================
# UPLOAD SOURCE
# ==========================================

else:

    uploaded_file = st.file_uploader(
        "Choose video from your mobile or computer",
        type=[
            "mp4",
            "mov",
            "mkv",
            "webm"
        ]
    )

    if uploaded_file is not None:

        if st.button(
            "📤 Upload Video",
            type="primary"
        ):

            try:

                check_tools()

                if uploaded_file.size > (
                    MAX_VIDEO_MB * 1024 * 1024
                ):

                    raise RuntimeError(
                        "Video exceeds 500 MB."
                    )

                suffix = Path(
                    uploaded_file.name
                ).suffix.lower()

                source = DOWNLOADS / (
                    "uploaded_source" + suffix
                )

                with st.spinner(
                    "Saving uploaded video..."
                ):

                    source.write_bytes(
                        uploaded_file.getbuffer()
                    )

                    duration, size, width, height = (
                        get_info(source)
                    )

                st.session_state["source"] = str(source)
                st.session_state["duration"] = duration
                st.session_state["width"] = width
                st.session_state["height"] = height

                st.success(
                    "Video uploaded successfully!"
                )

            except Exception as error:

                st.error(
                    f"Upload failed: {error}"
                )


# ==========================================
# VIDEO PREVIEW
# ==========================================

if "source" in st.session_state:

    source = Path(
        st.session_state["source"]
    )

    if source.exists():

        st.divider()

        st.subheader(
            "🎥 Source Video"
        )

        st.video(str(source))

        duration = st.session_state["duration"]
        width = st.session_state["width"]
        height = st.session_state["height"]

        st.write(
            f"Duration: {duration / 60:.1f} minutes"
        )

        st.write(
            f"Original Resolution: {width} × {height}"
        )

        # ======================================
        # AI CLIPPING
        # ======================================

        st.divider()

        st.header(
            "🤖 AI Automatic Clipping"
        )

        if st.button(
            "🚀 Analyze & Create Clips",
            type="primary"
        ):

            if not api_key:

                st.error(
                    "Enter your Gemini API Key in sidebar."
                )

            else:

                try:

                    check_tools()

                    client = genai.Client(
                        api_key=api_key
                    )

                    with st.spinner(
                        "Gemini AI is finding highlights..."
                    ):

                        clips = analyze_video(
                            source,
                            duration,
                            client
                        )

                    if not clips:

                        raise RuntimeError(
                            "AI did not find any clips."
                        )

                    valid_clips = []

                    for clip in clips:

                        try:

                            start = float(
                                clip["start"]
                            )

                            end = float(
                                clip["end"]
                            )

                        except (
                            KeyError,
                            TypeError,
                            ValueError
                        ):

                            continue

                        length = end - start

                        if (
                            start >= 0
                            and end <= duration
                            and clip_min * 60 <= length
                            and length <= clip_max * 60
                        ):

                            valid_clips.append(clip)

                    valid_clips = valid_clips[:max_clips]

                    if not valid_clips:

                        raise RuntimeError(
                            "No valid clips found in the "
                            "selected duration range. "
                            "Try again or change the duration."
                        )

                    progress = st.progress(0)
                    status = st.empty()

                    created = []

                    for i, clip in enumerate(valid_clips):

                        start = float(
                            clip["start"]
                        )

                        end = float(
                            clip["end"]
                        )

                        length = end - start

                        safe_title = re.sub(
                            r"[^a-zA-Z0-9_-]",
                            "_",
                            str(
                                clip.get(
                                    "title",
                                    "clip"
                                )
                            )
                        )[:40]

                        output = CLIPS / (
                            f"nexvyro_{i+1}_{safe_title}.mp4"
                        )

                        status.write(
                            f"Processing Clip "
                            f"{i+1}/{len(valid_clips)}..."
                        )

                        create_video(
                            source,
                            output,
                            start,
                            length,
                            clip.get("captions", []),
                            i,
                            width,
                            height
                        )

                        created.append({
                            "path": output,
                            "title": clip.get(
                                "title",
                                "Gaming Clip"
                            ),
                            "reason": clip.get(
                                "reason",
                                ""
                            )
                        })

                        progress.progress(
                                                    )

                    # ZIP FILE
                    zip_path = BASE / "Nexvyro_Clips.zip"

                    with zipfile.ZipFile(
                        zip_path,
                        "w",
                        zipfile.ZIP_DEFLATED
                    ) as archive:

                        for item in created:
                            archive.write(
                                item["path"],
                                arcname=item["path"].name
                            )

                    st.success(
                        f"Successfully created {len(created)} clips!"
                    )

                    # SHOW AND DOWNLOAD CLIPS
                    for item in created:

                        st.subheader(item["title"])

                        if item["reason"]:
                            st.caption(item["reason"])

                        st.video(str(item["path"]))

                        with open(item["path"], "rb") as file:
                            video_data = file.read()

                        st.download_button(
                            label="⬇️ Download This Clip",
                            data=video_data,
                            file_name=item["path"].name,
                            mime="video/mp4",
                            key=f"download_{item['path'].name}"
                        )

                    with open(zip_path, "rb") as file:
                        zip_data = file.read()

                    st.download_button(
                        label="📦 Download All Clips (ZIP)",
                        data=zip_data,
                        file_name="Nexvyro_Clips.zip",
                        mime="application/zip",
                        key="download_all_clips"
                    )

                except Exception as error:
                    st.error(f"Processing failed: {error}")
                            (i + 1) / len(valid_clips)
  )
