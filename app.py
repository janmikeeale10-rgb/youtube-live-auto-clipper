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

for folder in (DOWNLOADS, CLIPS, TEMP):
    folder.mkdir(parents=True, exist_ok=True)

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
    "Create 9:16 Shorts (Fit - no main-video crop)",
    value=True
)

add_captions = st.sidebar.checkbox(
    "Add AI captions",
    value=True
)

st.sidebar.info("Maximum video duration: 1 hour")
st.sidebar.info("Maximum video size: 500 MB")


# ==========================================
# GEMINI API KEY
# ==========================================

api_key = os.getenv("GEMINI_API_KEY", "")

try:
    api_key = st.secrets.get("GEMINI_API_KEY", api_key)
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
        error_text = result.stderr[-3000:] or "Unknown FFmpeg error."
        raise RuntimeError(error_text)

    return result.stdout


def check_tools():
    for tool in ("ffmpeg", "ffprobe"):
        if shutil.which(tool) is None:
            raise RuntimeError(f"{tool} is not installed.")


def get_info(video_path):
    output = run_command([
        "ffprobe",
        "-v", "error",
        "-select_streams", "v:0",
        "-show_entries", "format=duration,size:stream=width,height",
        "-of", "json",
        str(video_path)
    ])

    data = json.loads(output)
    format_data = data.get("format", {})
    streams = data.get("streams", [])

    if not streams:
        raise RuntimeError("No video stream found in this file.")

    duration = float(format_data.get("duration", 0))
    size = int(format_data.get("size", video_path.stat().st_size))
    width = int(streams[0].get("width", 0))
    height = int(streams[0].get("height", 0))

    if duration <= 0 or width <= 0 or height <= 0:
        raise RuntimeError("Could not read the video information.")

    if duration > MAX_VIDEO_SECONDS:
        raise RuntimeError("Video exceeds the 1-hour limit.")

    if size > MAX_VIDEO_MB * 1024 * 1024:
        raise RuntimeError("Video exceeds the 500 MB limit.")

    return duration, size, width, height


def clean_old_files(folder, pattern):
    for old_file in folder.glob(pattern):
        try:
            if old_file.is_file():
                old_file.unlink()
        except OSError:
            pass


# ==========================================
# YOUTUBE DOWNLOAD
# ==========================================

def download_youtube(url):
    clean_old_files(DOWNLOADS, "source.*")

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
        "js_runtimes": {
            "node": {}
        },
        "remote_components": [
            "ejs:github"
        ]
    }

    with yt_dlp.YoutubeDL(options) as ydl:
        ydl.download([url])

    possible_files = [
        file_path
        for file_path in DOWNLOADS.glob("source.*")
        if file_path.suffix.lower() in (
            ".mp4", ".mkv", ".webm", ".mov", ".m4v"
        )
    ]

    if not possible_files:
        raise RuntimeError(
            "Downloaded video was not found. Check the YouTube link."
        )

    return max(possible_files, key=lambda item: item.stat().st_size)


# ==========================================
# GEMINI VIDEO ANALYSIS
# ==========================================

def analyze_video(video_path, duration, client):
    status = st.empty()
    status.info("Uploading video to Gemini AI...")

    uploaded = client.files.upload(file=str(video_path))

    while getattr(uploaded.state, "name", "") == "PROCESSING":
        time.sleep(5)
        uploaded = client.files.get(name=uploaded.name)

    state_name = getattr(uploaded.state, "name", "")
    if state_name == "FAILED":
        raise RuntimeError("Gemini could not process this video.")

    status.success("Video uploaded. Gemini is analyzing it...")

    prompt = f"""
You are an expert gaming and livestream video editor.

Analyze the supplied video and find the most interesting real moments.

Video duration: {duration:.2f} seconds.
Select no more than {max_clips} clips.
Each clip must be between {clip_min * 60} and {clip_max * 60} seconds.

Look for:
- Exciting gameplay and important kills
- Funny moments and reactions
- Clutch moments and unexpected events
- Interesting conversations
- Strong emotional or entertaining moments

Rules:
1. Use only moments that actually appear in the video.
2. Do not invent timestamps or events.
3. Do not create overlapping clips.
4. Keep every timestamp within the video duration.
5. Rank the most interesting clips first.
6. Captions should contain only words that are clearly understandable.
7. If speech is unclear or there is no speech, return an empty captions list.
8. Caption start and end times must be relative to the beginning of that clip.

Return ONLY valid JSON in this exact structure:
{{
  "clips": [
    {{
      "title": "Short clip title",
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
"""

    response = client.models.generate_content(
        model=MODEL,
        contents=[uploaded, prompt],
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.2
        )
    )

    response_text = getattr(response, "text", None)
    if not response_text:
        raise RuntimeError("Gemini returned an empty response.")

    try:
        result = json.loads(response_text)
    except json.JSONDecodeError as error:
        raise RuntimeError(
            f"Gemini returned invalid JSON: {error}"
        )

    clips = result.get("clips", [])
    if not isinstance(clips, list):
        raise RuntimeError("Gemini response did not contain a clips list.")

    return clips


# ==========================================
# SUBTITLE FUNCTIONS
# ==========================================

def timestamp(seconds):
    seconds = max(0.0, float(seconds))

    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    whole_seconds = int(seconds % 60)
    milliseconds = int(round((seconds - int(seconds)) * 1000))

    if milliseconds >= 1000:
        whole_seconds += 1
        milliseconds = 0

    return (
        f"{hours:02}:"
        f"{minutes:02}:"
        f"{whole_seconds:02},"
        f"{milliseconds:03}"
    )


def create_srt(captions, output_path, clip_duration):
    lines = []
    subtitle_index = 1

    for caption in captions:
        if not isinstance(caption, dict):
            continue

        try:
            start = float(caption.get("start", 0))
            end = float(caption.get("end", start + 2))
        except (TypeError, ValueError):
            continue

        text_value = str(caption.get("text", "")).strip()
        text_value = text_value.replace("\n", " ")

        start = max(0.0, min(start, clip_duration))
        end = max(0.0, min(end, clip_duration))

        if not text_value or end <= start:
            continue

        lines.extend([
            str(subtitle_index),
            f"{timestamp(start)} --> {timestamp(end)}",
            text_value,
            ""
        ])
        subtitle_index += 1

    output_path.write_text(
        "\n".join(lines),
        encoding="utf-8"
    )

    return output_path.exists() and output_path.stat().st_size > 0


def escape_subtitle_path(path):
    return (
        str(path.resolve())
        .replace("\\", "/")
        .replace(":", r"\:")
        .replace("'", r"\'")
        .replace("[", r"\[")
        .replace("]", r"\]")
        .replace(",", r"\,")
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
    index
):
    subtitle_path = None

    if add_captions and captions:
        possible_subtitle = TEMP / f"captions_{index}.srt"
        if create_srt(captions, possible_subtitle, duration):
            subtitle_path = possible_subtitle

    if make_shorts:
        # Keep the complete original frame visible.
        # The blurred background fills the vertical 9:16 canvas.
        video_filter = (
            "[0:v]split=2[background][foreground];"
            "[background]"
            "scale=1080:1920:force_original_aspect_ratio=increase,"
            "crop=1080:1920,"
            "boxblur=22:10[bg];"
            "[foreground]"
            "scale=1080:1920:force_original_aspect_ratio=decrease[fg];"
            "[bg][fg]"
            "overlay=(W-w)/2:(H-h)/2"
        )

        if subtitle_path:
            subtitle_filter = escape_subtitle_path(subtitle_path)
            video_filter += (
                f",subtitles='{subtitle_filter}':"
                "force_style='FontSize=18,"
                "Outline=2,Shadow=1,Alignment=2,MarginV=70'"
            )

        video_map = [
            "-vf",
            video_filter
        ]

    else:
        video_filter = "null"

        if subtitle_path:
            subtitle_filter = escape_subtitle_path(subtitle_path)
            video_filter += (
                f",subtitles='{subtitle_filter}':"
                "force_style='FontSize=18,"
                "Outline=2,Shadow=1,Alignment=2,MarginV=35'"
            )

        video_map = [
            "-vf",
            video_filter
        ]

    command = [
        "ffmpeg",
        "-y",
        "-ss", str(max(0, start)),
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
        raise RuntimeError("Clip creation failed.")


# ==========================================
# VIDEO SOURCE SELECTION
# ==========================================

st.header("📥 Select Your Video")

source_method = st.radio(
    "Choose video source",
    ["YouTube Video Link", "Upload Video"],
    horizontal=True
)


# ==========================================
# YOUTUBE SOURCE
# ==========================================

if source_method == "YouTube Video Link":
    youtube_url = st.text_input(
        "Paste YouTube Video URL",
        placeholder="https://www.youtube.com/watch?v=..."
    )

    if st.button("⬇️ Download Video", type="primary"):
        if not youtube_url.strip():
            st.error("Please enter a YouTube URL.")
        else:
            try:
                check_tools()

                with st.spinner("Downloading YouTube video..."):
                    source_file = download_youtube(youtube_url)
                    duration, file_size, video_width, video_height = get_info(
                        source_file
                    )

                st.session_state["source"] = str(source_file)
                st.session_state["duration"] = duration
                st.session_state["width"] = video_width
                st.session_state["height"] = video_height

                st.success("Video downloaded successfully!")

            except Exception as error:
                st.error(f"Download failed: {error}")


# ==========================================
# UPLOAD SOURCE
# ==========================================

else:
    uploaded_file = st.file_uploader(
        "Choose video from your mobile or computer",
        type=["mp4", "mov", "mkv", "webm", "m4v"]
    )

    if uploaded_file is not None:
        if st.button("📤 Upload Video", type="primary"):
            try:
                check_tools()

                if uploaded_file.size > MAX_VIDEO_MB * 1024 * 1024:
                    raise RuntimeError("Video exceeds 500 MB.")

                suffix = Path(uploaded_file.name).suffix.lower()
                if not suffix:
                    suffix = ".mp4"

                source_file = DOWNLOADS / f"uploaded_source{suffix}"

                with st.spinner("Saving and checking uploaded video..."):
                    source_file.write_bytes(uploaded_file.getbuffer())

                    duration, file_size, video_width, video_height = get_info(
                        source_file
                    )

                st.session_state["source"] = str(source_file)
                st.session_state["duration"] = duration
                st.session_state["width"] = video_width
                st.session_state["height"] = video_height

                st.success("Video uploaded successfully!")

            except Exception as error:
                st.error(f"Upload failed: {error}")


# ==========================================
# VIDEO PREVIEW AND CLIPPING
# ==========================================

if "source" in st.session_state:
    source_file = Path(st.session_state["source"])

    if source_file.exists():
        st.divider()
        st.subheader("🎥 Source Video")
        st.video(str(source_file))

        duration = float(st.session_state["duration"])
        video_width = int(st.session_state["width"])
        video_height = int(st.session_state["height"])

        st.write(f"Duration: {duration / 60:.1f} minutes")
        st.write(f"Original Resolution: {video_width} × {video_height}")

        st.divider()
        st.header("🤖 AI Automatic Clipping")

        if st.button("🚀 Analyze & Create Clips", type="primary"):
            if not api_key:
                st.error("Enter your Gemini API Key in the sidebar.")
            else:
                try:
                    check_tools()

                    # Remove previous clip outputs before creating a new batch.
                    clean_old_files(CLIPS, "*.mp4")
                    clean_old_files(TEMP, "*.srt")

                    client = genai.Client(api_key=api_key)

                    with st.spinner("Gemini AI is finding highlights..."):
                        clips = analyze_video(
                            source_file,
                            duration,
                            client
                        )

                    if not clips:
                        raise RuntimeError(
                            "AI did not find any clips. Try another video."
                        )

                    valid_clips = []

                    for clip in clips:
                        if not isinstance(clip, dict):
                            continue

                        try:
                            start_time = float(clip["start"])
                            end_time = float(clip["end"])
                        except (KeyError, TypeError, ValueError):
                            continue

                        clip_length = end_time - start_time

                        if (
                            start_time >= 0
                            and end_time <= duration
                            and end_time > start_time
                            and clip_min * 60 <= clip_length
                            and clip_length <= clip_max * 60
                        ):
                            valid_clips.append(clip)

                    valid_clips = valid_clips[:max_clips]

                    if not valid_clips:
                        raise RuntimeError(
                            "No valid clips were found in the selected "
                            "duration range. Change the duration settings "
                            "and try again."
                        )

                    progress = st.progress(0)
                    status = st.empty()
                    created_clips = []

                    for clip_index, clip in enumerate(valid_clips):
                        start_time = float(clip["start"])
                        end_time = float(clip["end"])
                        clip_length = end_time - start_time

                        raw_title = str(
                            clip.get("title", f"Gaming_Clip_{clip_index + 1}")
                        )
                        safe_title = re.sub(
                            r"[^a-zA-Z0-9_-]+",
                            "_",
                            raw_title
                        ).strip("_")[:45]

                        if not safe_title:
                            safe_title = f"Gaming_Clip_{clip_index + 1}"

                        output_file = CLIPS / (
                            f"nexvyro_{clip_index + 1}_{safe_title}.mp4"
                        )

                        status.write(
                            f"Processing Clip {clip_index + 1}/"
                            f"{len(valid_clips)}..."
                        )

                        create_video(
                            source_file,
                            output_file,
                            start_time,
                            clip_length,
                            clip.get("captions", []),
                            clip_index
                        )

                        created_clips.append({
                            "path": output_file,
                            "title": raw_title,
                            "reason": str(clip.get("reason", ""))
                        })

                        progress.progress(
                            (clip_index + 1) / len(valid_clips)
                        )

                    # Create ZIP containing every generated clip.
                    zip_path = BASE / "Nexvyro_Clips.zip"

                    with zipfile.ZipFile(
                        zip_path,
                        "w",
                        compression=zipfile.ZIP_DEFLATED
                    ) as zip_file:
                        for clip_item in created_clips:
                            zip_file.write(
                                clip_item["path"],
                                arcname=clip_item["path"].name
                            )

                    status.success("All clips have been created!")
                    st.success(
  
