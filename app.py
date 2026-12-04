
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
# SIDEBAR
# ==========================================

st.sidebar.title("⚙️ Settings")

clip_min = st.sidebar.slider(
    "Minimum Clip Duration (minutes)",
    2, 5, 2
)

clip_max = st.sidebar.slider(
    "Maximum Clip Duration (minutes)",
    clip_min, 5, 5
)

max_clips = st.sidebar.slider(
    "Maximum Number of Clips",
    1, 10, 5
)

make_shorts = st.sidebar.checkbox(
    "Create 9:16 Shorts",
    value=True
)

add_captions = st.sidebar.checkbox(
    "Automatic Captions",
    value=True
)

face_position = st.sidebar.selectbox(
    "Facecam Position",
    ["Top - Gameplay Bottom"]
)

st.sidebar.info("Maximum video duration: 1 hour")
st.sidebar.info("Maximum download size: 500 MB")

# ==========================================
# API
# ==========================================

api_key = st.secrets.get("GEMINI_API_KEY", "")

if not api_key:
    api_key = os.getenv("GEMINI_API_KEY", "")

if not api_key:
    api_key = st.sidebar.text_input(
        "Gemini API Key",
        type="password"
    )

# ==========================================
# HELPERS
# ==========================================

def run_command(command):
    result = subprocess.run(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True
    )

    if result.returncode != 0:
        raise RuntimeError(result.stderr[-3000:])

    return result.stdout


def check_tools():
    for tool in ["ffmpeg", "ffprobe"]:
        if not shutil.which(tool):
            raise RuntimeError(f"{tool} is not installed.")


def get_info(video):
    output = run_command([
        "ffprobe",
        "-v", "error",
        "-show_entries",
        "format=duration:format=size:stream=width,height",
        "-of", "json",
        str(video)
    ])

    data = json.loads(output)

    duration = float(data["format"]["duration"])
    size = int(data["format"].get("size", 0))

    stream = next(
        s for s in data["streams"]
        if "width" in s
    )

    return (
        duration,
        size,
        int(stream["width"]),
        int(stream["height"])
    )


# ==========================================
# YOUTUBE DOWNLOAD
# ==========================================

def download_youtube(url):

    for old in DOWNLOADS.glob("source.*"):
        old.unlink()

    options = {
        "format": "bv*+ba/b",
        "outtmpl": str(DOWNLOADS / "source.%(ext)s"),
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
    }

    with yt_dlp.YoutubeDL(options) as ydl:
        ydl.download([url])

    files = list(DOWNLOADS.glob("source.*"))

    files = [
        f for f in files
        if f.suffix.lower() in
        [".mp4", ".mkv", ".webm", ".mov"]
    ]

    if not files:
        raise RuntimeError("Downloaded video not found.")

    return files[0]


# ==========================================
# GEMINI AI ANALYSIS
# ==========================================

def analyze_video(video_path, duration, client):

    uploaded = client.files.upload(
        file=str(video_path)
    )

    status = st.empty()
    status.info("Uploading video to Gemini AI...")

    while uploaded.state.name == "PROCESSING":
        time.sleep(5)

        uploaded = client.files.get(
            name=uploaded.name
        )

    if uploaded.state.name == "FAILED":
        raise RuntimeError("Gemini video processing failed.")

    status.success("AI video analysis started.")

    prompt = f"""
You are an expert gaming video editor.

Analyze this complete video.

Video duration: {duration} seconds.

Find the most interesting moments:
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
1. Do not invent timestamps.
2. Do not select overlapping clips.
3. Use actual moments from the video.
4. Keep clips inside video duration.
5. Rank the most interesting moments first.

Return ONLY valid JSON:

{{
  "clips": [
    {{
      "title": "Clip title",
      "start": 120,
      "end": 300,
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

Caption times must be relative to the beginning
of each clip. Use empty captions if speech
cannot be understood.
"""

    response = client.models.generate_content(
        model=MODEL,
        contents=[uploaded, prompt],
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.3
        )
    )

    result = json.loads(response.text)

    return result.get("clips", [])


# ==========================================
# SRT CAPTIONS
# ==========================================

def timestamp(seconds):

    seconds = max(0, float(seconds))

    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    millis = int((seconds - int(seconds)) * 1000)

    return (
        f"{hours:02}:"
        f"{minutes:02}:"
        f"{secs:02},"
        f"{millis:03}"
    )


def create_srt(captions, path):

    lines = []

    for index, caption in enumerate(captions, 1):

        start = float(caption.get("start", 0))
        end = float(caption.get("end", start + 2))
        text = str(caption.get("text", "")).strip()

        if not text:
            continue

        lines.extend([
            str(index),
            f"{timestamp(start)} --> {timestamp(end)}",
            text,
            ""
        ])

    path.write_text(
        "\n".join(lines),
        encoding="utf-8"
    )


# ==========================================
# SHORTS VIDEO PROCESSING
# ==========================================

def create_video(
    source,
    output,
    start,
    duration,
    width,
    height,
    captions,
    index
):

    if make_shorts:

        # Facecam: lower-left area of original video
        # Gameplay: main right-side gameplay area

        face_x = 0
        face_y = int(height * 0.44)
        face_w = int(width * 0.32)
        face_h = int(height * 0.56)

        game_x = int(width * 0.28)
        game_y = 0
        game_w = width - game_x
        game_h = height

        face_x = max(0, face_x)
        face_y = min(height - 2, face_y)

        face_w = min(face_w, width - face_x)
        face_h = min(face_h, height - face_y)

        game_w = min(game_w, width - game_x)

        # Even dimensions required by H264
        face_w -= face_w % 2
        face_h -= face_h % 2
        game_w -= game_w % 2
        game_h -= game_h % 2

        filters = (
            f"[0:v]split=2[f][g];"
            f"[f]crop={face_w}:{face_h}:{face_x}:{face_y},"
            f"scale=1080:960:force_original_aspect_ratio=decrease,"
            f"pad=1080:960:(ow-iw)/2:(oh-ih)/2[face];"
            f"[g]crop={game_w}:{game_h}:{game_x}:{game_y},"
            f"scale=1080:960:force_original_aspect_ratio=decrease,"
            f"pad=1080:960:(ow-iw)/2:(oh-ih)/2[game];"
            f"[face][game]vstack=inputs=2[out]"
        )

        video_map = ["-filter_complex", filters, "-map", "[out]"]

    else:
        filters = (
            "scale=1080:1920:"
            "force_original_aspect_ratio=decrease,"
            "pad=1080:1920:(ow-iw)/2:(oh-ih)/2"
        )

        video_map = ["-vf", filters]

    subtitle_path = None

    if add_captions and captions:

        subtitle_path = TEMP / f"captions_{index}.srt"

        create_srt(
            captions,
            subtitle_path
        )

        escaped = (
            str(subtitle_path.resolve())
            .replace("\\", "/")
            .replace(":", "\\:")
            .replace("'", "\\'")
        )

        subtitle_filter = (
            f"subtitles='{escaped}':"
            "force_style='FontSize=18,"
            "Outline=2,Alignment=2,"
            "MarginV=35'"
        )

        if make_shorts:
            filters += (
                f";[out]{subtitle_filter}[final]"
            )

            video_map = [
                "-filter_complex", filters,
                "-map", "[final]"
            ]

        else:
            filters += "," + subtitle_filter
            video_map = ["-vf", filters]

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
        "-crf", "23",
        "-c:a", "aac",
        "-b:a", "128k",
        "-pix_fmt", "yuv420p",
        "-movflags", "+faststart",
        str(output)
    ]

    run_command(command)


# ==========================================
# MAIN INTERFACE
# ==========================================

st.header("📥 Video Downloader")

url = st.text_input(
    "YouTube Video URL",
    placeholder="Paste your YouTube video link here"
)

if st.button("⬇️ Download Video", type="primary"):

    if not url.strip():
        st.error("Please enter a YouTube URL.")

    else:

        try:
            check_tools()

            with st.spinner("Downloading YouTube video..."):

                source = download_youtube(url)

                duration, size, width, height = get_info(source)

                if duration > MAX_VIDEO_SECONDS:
                    raise RuntimeError(
                        "Video exceeds 1 hour."
                    )

                if size > MAX_VIDEO_MB * 1024 * 1024:
                    raise RuntimeError(
                        "Video exceeds 500 MB."
                    )

                st.session_state["source"] = str(source)
                st.session_state["duration"] = duration
                st.session_state["width"] = width
                st.session_state["height"] = height

            st.success("Video downloaded successfully!")

            st.video(str(source))

            st.write(
                f"Duration: {duration / 60:.1f} minutes"
            )

            st.write(
                f"Resolution: {width} × {height}"
            )

        except Exception as error:
            st.error(f"Download failed: {error}")


# ==========================================
# AI CLIPPING
# ==========================================

if "source" in st.session_state:

    st.divider()
    st.header("🤖 AI Automatic Clipping")

    if st.button("🚀 Analyze & Create Clips", type="primary"):

        if not api_key:
            st.error("Enter your Gemini API Key in sidebar.")

        else:

            try:

                client = genai.Client(
                    api_key=api_key
                )

                source = Path(
                    st.session_state["source"]
                )

                duration = st.session_state["duration"]
                width = st.session_state["width"]
                height = st.session_state["height"]

                with st.spinner(
                    "Gemini AI is finding interesting moments..."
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

                # Validate timestamps
                valid_clips = []

                for clip in clips:

                    start = float(clip["start"])
                    end = float(clip["end"])

                    length = end - start

                    if (
                        start < 0
                        or end > duration
                        or length <= 0
                        or length > clip_max * 60
                    ):
                        continue

                    valid_clips.append(clip)

                valid_clips = valid_clips[:max_clips]

                if not valid_clips:
                    raise RuntimeError(
                        "AI returned invalid timestamps."
                    )

                progress = st.progress(0)
                status = st.empty()

                created = []

                for i, clip in enumerate(valid_clips):

                    start = float(clip["start"])
                    end = float(clip["end"])
                    length = end - start

                    safe_title = re.sub(
                        r"[^a-zA-Z0-9_-]",
                        "_",
                        str(clip.get("title", "clip"))
                    )[:40]

                    output = CLIPS / (
                        f"nexvyro_{i+1}_{safe_title}.mp4"
                    )

                    status.write(
                        f"Processing Clip {i+1}/{len(valid_clips)}"
                    )

                    create_video(
                        source,
                        output,
                        start,
                        length,
                        width,
                        height,
                        clip.get("captions", []),
                        i
                    )

                    created.append({
                        "path": output,
                        "title": clip.get("title", "Gaming Clip"),
                        "reason": clip.get("reason", ""),
                    })

                    progress.progress(
                        (i + 1) / len(valid_clips)
                    )

                # ZIP DOWNLOAD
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

                for item in created:

                    st.subheader(item["title"])

                    if item["reason"]:
                        st.caption(item["reason"])

                    st.video(str(item["path"]))

                    with open(item["path"], "rb") as file:
                        st.download_button(
                            "⬇️ Download This Clip",
                            data=file.read(),
                            file_name=item["path"].name,
                            mime="video/mp4",
                            key=item["path"].name
                        )

                with open(zip_path, "rb") as file:

                    st.download_button(
                        "📦 Download All Clips (ZIP)",
                        data=file.read(),
                        file_name="Nexvyro_Clips.zip",
                        mime="application/zip",
                        type="primary"
                    )

            except Exception as error:
                st.error(
                    f"Processing failed: {error}"
                )

st.divider()

st.caption(
    "NEXVYRO AI CLIPPER | Made for Gaming Creators"
  )
      
