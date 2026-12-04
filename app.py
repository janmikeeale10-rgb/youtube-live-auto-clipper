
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


# ==========================================
# NEXVYRO AI CLIPPER
# ==========================================

st.set_page_config(
    page_title="Nexvyro AI Clipper",
    page_icon="✂️",
    layout="wide"
)

st.title("✂️ NEXVYRO AI CLIPPER")
st.caption("AI Powered YouTube Video to Shorts Converter")


# ==========================================
# SETTINGS
# ==========================================

MAX_SIZE = 500 * 1024 * 1024
MAX_DURATION = 3600
MAX_CLIPS = 10

OUTPUT_WIDTH = 1080
OUTPUT_HEIGHT = 1920

GEMINI_MODEL = "gemini-3.5-flash-lite"


# ==========================================
# SESSION STATE
# ==========================================

if "clips" not in st.session_state:
    st.session_state.clips = []

if "workdir" not in st.session_state:
    st.session_state.workdir = None


# ==========================================
# SYSTEM CHECK
# ==========================================

def check_ffmpeg():
    return shutil.which("ffmpeg") is not None


def check_ffprobe():
    return shutil.which("ffprobe") is not None


def get_duration(video_path):
    command = [
        "ffprobe",
        "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        str(video_path)
    ]

    result = subprocess.run(
        command,
        capture_output=True,
        text=True,
        check=True
    )

    return float(result.stdout.strip())


def format_time(seconds):
    seconds = int(seconds)
    hours = seconds // 3600
    minutes = (seconds % 3600) // 60
    secs = seconds % 60

    if hours:
        return f"{hours:02}:{minutes:02}:{secs:02}"

    return f"{minutes:02}:{secs:02}"


# ==========================================
# VIDEO DOWNLOAD
# ==========================================

def download_youtube(url, output_dir, progress_placeholder):

    output_template = str(
        Path(output_dir) / "source.%(ext)s"
    )

    options = {
        "format": "bv*+ba/b",
        "merge_output_format": "mp4",
        "outtmpl": output_template,
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "retries": 10,
        "fragment_retries": 10,
        "file_access_retries": 5,
        "force_ipv4": True,
        "max_filesize": MAX_SIZE,
        "socket_timeout": 30,
        "js_runtimes": {
            "node": {}
        },
        "remote_components": [
            "ejs:github"
        ]
    }

    progress_placeholder.info(
        "YouTube बाट भिडियो डाउनलोड हुँदैछ..."
    )

    with yt_dlp.YoutubeDL(options) as downloader:
        info = downloader.extract_info(
            url,
            download=True
        )

        duration = info.get("duration", 0)

        if duration and duration > MAX_DURATION:
            raise ValueError(
                "भिडियो 1 घण्टाभन्दा लामो छ।"
            )

    candidates = list(
        Path(output_dir).glob("source.*")
    )

    candidates = [
        p for p in candidates
        if p.is_file() and p.suffix.lower() in
        [".mp4", ".mkv", ".webm", ".mov"]
    ]

    if not candidates:
        raise RuntimeError(
            "डाउनलोड गरिएको भिडियो फेला परेन।"
        )

    video_path = max(
        candidates,
        key=lambda p: p.stat().st_size
    )

    if video_path.stat().st_size > MAX_SIZE:
        raise ValueError(
            "भिडियो 500 MB भन्दा ठूलो छ।"
        )

    return video_path


# ==========================================
# VIDEO UPLOAD
# ==========================================

def save_uploaded_video(uploaded_file, output_dir):

    if uploaded_file.size > MAX_SIZE:
        raise ValueError(
            "भिडियो 500 MB भन्दा ठूलो छ।"
        )

    extension = Path(
        uploaded_file.name
    ).suffix.lower()

    if extension not in [
        ".mp4", ".mov", ".mkv", ".webm"
    ]:
        raise ValueError(
            "MP4, MOV, MKV वा WEBM भिडियो मात्र अपलोड गर्नुहोस्।"
        )

    video_path = (
        Path(output_dir) / ("uploaded" + extension)
    )

    with open(video_path, "wb") as file:
        file.write(uploaded_file.getbuffer())

    return video_path


# ==========================================
# GEMINI AI ANALYSIS
# ==========================================

def analyze_video(video_path, api_key, clip_minutes, max_clips):

    client = genai.Client(api_key=api_key)

    uploaded = client.files.upload(
        file=str(video_path)
    )

    file_name = uploaded.name

    try:
        for _ in range(120):

            file_info = client.files.get(
                name=file_name
            )

            state = getattr(
                file_info.state,
                "name",
                str(file_info.state)
            )

            if state == "ACTIVE":
                break

            if state == "FAILED":
                raise RuntimeError(
                    "Gemini ले भिडियो प्रोसेस गर्न सकेन।"
                )

            time.sleep(5)

        else:
            raise TimeoutError(
                "Gemini भिडियो प्रोसेस गर्न धेरै समय लाग्यो।"
            )

        prompt = f"""
You are an expert viral YouTube Shorts editor.

Analyze the complete uploaded video.

Find the best {max_clips} interesting moments.

Rules:

1. Each clip should be between 1 and {clip_minutes} minutes.
2. Return fewer clips if the video does not contain enough good moments.
3. Never invent timestamps.
4. Choose entertaining, emotional, funny, surprising,
   educational or exciting moments.
5. Avoid unnecessary silence and boring sections.
6. Clips must not exceed the video duration.
7. Each clip must have a short engaging caption.
8. Timestamps must be in seconds.

Return ONLY valid JSON in this format:

{{
  "clips": [
    {{
      "start": 120,
      "end": 240,
      "title": "Interesting moment",
      "caption": "Watch this amazing moment!"
    }}
  ]
}}
"""

        response = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=[
                file_info,
                prompt
            ]
        )

        response_text = response.text or ""

        response_text = re.sub(
            r"^```(?:json)?\s*|\s*```$",
            "",
            response_text.strip(),
            flags=re.IGNORECASE
        )

        data = json.loads(response_text)

        clips = data.get("clips", [])

        if not isinstance(clips, list):
            raise ValueError(
                "Gemini बाट सही Clip सूची प्राप्त भएन।"
            )

        duration = get_duration(video_path)

        valid_clips = []

        for clip in clips:

            try:
                start = float(clip["start"])
                end = float(clip["end"])

                if (
                    start < 0
                    or end <= start
                    or end > duration
                ):
                    continue

                if end - start > clip_minutes * 60:
                    end = start + clip_minutes * 60

                if end > duration:
                    end = duration

                if end - start < 10:
                    continue

                valid_clips.append({
                    "start": start,
                    "end": end,
                    "title": str(
                        clip.get("title", "AI Highlight")
                    )[:100],
                    "caption": str(
                        clip.get("caption", "")
                    )[:150]
                })

            except (KeyError, ValueError, TypeError):
                continue

        return valid_clips[:max_clips]

    finally:
        try:
            client.files.delete(name=file_name)
        except Exception:
            pass


# ==========================================
# CAPTION FILTER
# ==========================================

def escape_filter_path(path):
    return (
        str(path)
        .replace("\\", "\\\\")
        .replace(":", "\\:")
        .replace("'", "\\'")
    )


# ==========================================
# SHORTS VIDEO CREATION
# ==========================================

def create_short(
    source,
    output,
    start,
    end,
    caption,
    workdir
):

    duration = end - start

    caption_file = (
        Path(workdir) /
        f"caption_{int(start)}.txt"
    )

    caption = re.sub(
        r"[\r\n]+",
        " ",
        caption
    ).strip()

    caption_file.write_text(
        caption,
        encoding="utf-8"
    )

    caption_path = escape_filter_path(
        caption_file
    )

    font_path = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"

    draw_text = (
        "drawtext="
        f"fontfile='{font_path}':"
        f"textfile='{caption_path}':"
        "fontcolor=white:"
        "fontsize=46:"
        "borderw=3:"
        "bordercolor=black:"
        "box=1:"
        "boxcolor=black@0.45:"
        "boxborderw=14:"
        "x=(w-text_w)/2:"
        "y=h-text_h-150"
    )

    # Background fills the portrait canvas.
    # Foreground video remains fully visible.
    # No destructive center crop of the main video.

    video_filter = (
        "[0:v]split=2[bg][fg];"
        "[bg]"
        "scale=1080:1920:force_original_aspect_ratio=increase,"
        "crop=1080:1920,"
        "boxblur=25:10[background];"
        "[fg]"
        "scale=1080:1920:force_original_aspect_ratio=decrease"
        "[foreground];"
        "[background][foreground]"
        "overlay=(W-w)/2:(H-h)/2,"
        f"{draw_text}"
        "[final]"
    )

    command = [
        "ffmpeg",
        "-y",
        "-ss", str(start),
        "-i", str(source),
        "-t", str(duration),
        "-filter_complex", video_filter,
        "-map", "[final]",
        "-map", "0:a?",
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "20",
        "-pix_fmt", "yuv420p",
        "-r", "30",
        "-c:a", "aac",
        "-b:a", "192k",
        "-ar", "44100",
        "-movflags", "+faststart",
        "-shortest",
        str(output)
    ]

    result = subprocess.run(
        command,
        capture_output=True,
        text=True
    )

    if result.returncode != 0:
        raise RuntimeError(
            "FFmpeg Error:\n" +
            result.stderr[-3000:]
        )

    if not output.exists() or output.stat().st_size == 0:
        raise RuntimeError(
            "Clip तयार हुन सकेन।"
        )

    return output


# ==========================================
# ZIP CREATION
# ==========================================

def create_zip(clips, zip_path):

    with zipfile.ZipFile(
        zip_path,
        "w",
        zipfile.ZIP_DEFLATED
    ) as archive:

        for clip in clips:
            archive.write(
                clip["path"],
                arcname=clip["path"].name
            )

    return zip_path


# ==========================================
# USER INTERFACE
# ==========================================

st.sidebar.title("⚙️ Settings")

api_key = st.sidebar.text_input(
    "Gemini API Key",
    type="password",
    help="आफ्नो Gemini API Key राख्नुहोस्।"
)

clip_minutes = st.sidebar.slider(
    "Maximum Clip Duration (Minutes)",
    min_value=1,
    max_value=5,
    value=1
)

max_clips = st.sidebar.slider(
    "Maximum Number of Clips",
    min_value=1,
    max_value=10,
    value=10
)

st.sidebar.caption(
    "Output: 1080 × 1920 | 9:16 | MP4 | 30 FPS"
)


# ==========================================
# SOURCE SELECTION
# ==========================================

st.subheader("📹 Select Your Video")

source_type = st.radio(
    "Video Source",
    ["YouTube URL", "Upload Video"],
    horizontal=True
)

youtube_url = ""

uploaded_file = None

if source_type == "YouTube URL":

    youtube_url = st.text_input(
        "Paste YouTube Video URL",
        placeholder="https://www.youtube.com/watch?v=..."
    )

else:

    uploaded_file = st.file_uploader(
        "Upload Your Video",
        type=["mp4", "mov", "mkv", "webm"],
        help="Maximum file size: 500 MB"
    )


# ==========================================
# PROCESS BUTTON
# ==========================================

process_button = st.button(
    "🚀 Generate AI Shorts",
    type="primary",
    use_container_width=True
)


# ==========================================
# MAIN PROCESS
# ==========================================

if process_button:

    if not api_key:
        st.error("Gemini API Key राख्नुहोस्।")
        st.stop()

    if source_type == "YouTube URL" and not youtube_url.strip():
        st.error("YouTube URL राख्नुहोस्।")
        st.stop()

    if source_type == "Upload Video" and uploaded_file is None:
        st.error("पहिले भिडियो Upload गर्नुहोस्।")
        st.stop()

    if not check_ffmpeg() or not check_ffprobe():
        st.error(
            "FFmpeg वा FFprobe उपलब्ध छैन। packages.txt जाँच गर्नुहोस्।"
        )
        st.stop()

    workdir = tempfile.mkdtemp(
        prefix="nexvyro_"
    )

    st.session_state.workdir = workdir
    st.session_state.clips = []

    progress = st.progress(0)
    status = st.empty()

    try:

        # STEP 1: GET VIDEO

        status.info("Step 1/4: भिडियो प्राप्त हुँदैछ...")

        if source_type == "YouTube URL":

            video_path = download_youtube(
                youtube_url,
                workdir,
                status
            )

        else:

            video_path = save_uploaded_video(
                uploaded_file,
                workdir
            )

        video_duration = get_duration(
            video_path
        )

        if video_duration > MAX_DURATION:
            raise ValueError(
                "भिडियो 1 घण्टाभन्दा लामो छ।"
            )

        if video_path.stat().st_size > MAX_SIZE:
            raise ValueError(
                "भिडियो 500 MB भन्दा ठूलो छ।"
            )

        progress.progress(20)

        st.success(
            f"Video Ready: {format_time(video_duration)}"
        )

        # STEP 2: GEMINI ANALYSIS

        status.info(
            "Step 2/4: Gemini AI ले Highlights खोज्दैछ..."
        )

        detected_clips = analyze_video(
            video_path,
            api_key,
            clip_minutes,
            max_clips
        )

        if not detected_clips:
            raise ValueError(
                "AI ले कुनै उपयुक्त Highlight फेला पारेन।"
            )

        progress.progress(40)

        st.success(
            f"{len(detected_clips)} वटा Highlights फेला परे।"
        )

        # STEP 3: GENERATE CLIPS

        status.info(
            "Step 3/4: Shorts तयार हुँदैछन्..."
        )

        output_dir = Path(workdir) / "clips"

        output_dir.mkdir(
            parents=True,
            exist_ok=True
        )

        generated_clips = []

        for index, clip in enumerate(
            detected_clips,
            start=1
        ):

            output_path = (
                output_dir /
                f"Nexvyro_Short_{index:02}.mp4"
            )

            create_short(
                video_path,
                output_path,
                clip["start"],
                clip["end"],
                clip["caption"],
                workdir
            )

            generated_clips.append({
                "path": output_path,
                "title": clip["title"],
                "start": clip["start"],
                "end": clip["end"],
                "caption": clip["caption"]
            })

            progress.progress(
                40 + int(
                    (index / len(detected_clips)) * 45
                )
            )

        st.session_state.clips = generated_clips

        # STEP 4: ZIP

        status.info(
            "Step 4/4: ZIP File तयार हुँदैछ..."
        )

        zip_path = (
            Path(workdir) /
            "Nexvyro_AI_Shorts.zip"
        )

        create_zip(
            generated_clips,
            zip_path
        )

        progress.progress(100)

        status.success(
            "🎉 सबै Shorts सफलतापूर्वक तयार भए!"
        )

    except Exception as error:

        status.error(
            f"Processing Failed: {error}"
        )

        st.exception(error)


# ==========================================
# RESULTS AND DOWNLOADS
# ==========================================

if st.session_state.clips:

    st.divider()

    st.header("🎬 Your AI Generated Shorts")

    for index, clip in enumerate(
        st.session_state.clips,
        start=1
    ):

        with st.container():

            st.subheader(
                f"{index}. {clip['title']}"
            )

            st.caption(
                f"{format_time(clip['start'])} - "
                f"{format_time(clip['end'])}"
            )

            st.video(
                str(clip["path"])
            )

            with open(
                clip["path"],
                "rb"
            ) as file:

                st.download_button(
                    label=f"⬇️ Download Short {index}",
                    data=file.read(),
                    file_name=clip["path"].name,
                    mime="video/mp4",
                    key=f"download_{index}"
                )

            st.divider()

    # ZIP DOWNLOAD

    zip_path = (
        Path(st.session_state.workdir) /
        "Nexvyro_AI_Shorts.zip"
    )

    if zip_path.exists():

        with open(zip_path, "rb") as file:

            st.download_button(
                label="📦 Download ALL Shorts (ZIP)",
                data=file.read(),
                file_name="Nexvyro_AI_Shorts.zip",
                mime="application/zip",
                type="primary",
                use_container_width=True
            )


# ==========================================
# FOOTER
# ==========================================

st.divider()

st.caption(
    "NEXVYRO AI CLIPPER | Powered by Gemini AI"
)
