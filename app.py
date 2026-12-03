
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


# ==========================================
# NEXVYRO AI CLIPPER
# ==========================================

st.set_page_config(
    page_title="Nexvyro AI Clipper",
    page_icon="🎬",
    layout="wide"
)

BASE_DIR = Path(__file__).resolve().parent
DOWNLOAD_DIR = BASE_DIR / "downloads"
CLIP_DIR = BASE_DIR / "clips"
OUTPUT_DIR = BASE_DIR / "output"

for folder in [DOWNLOAD_DIR, CLIP_DIR, OUTPUT_DIR]:
    folder.mkdir(parents=True, exist_ok=True)

MODEL_NAME = "gemini-3.5-flash-lite"

MAX_UPLOAD_MB = 500
MAX_VIDEO_SECONDS = 3600

st.markdown("""
<style>
.main {
    background-color: #080b14;
}
h1 {
    color: #8b9cff;
}
.stButton>button {
    border-radius: 12px;
    font-weight: bold;
    min-height: 45px;
}
.stDownloadButton>button {
    border-radius: 12px;
    font-weight: bold;
    min-height: 45px;
}
</style>
""", unsafe_allow_html=True)


# ==========================================
# HELPER FUNCTIONS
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
            result.stderr[-3000:] or "Processing failed."
        )

    return result.stdout


def get_duration(video_path):
    result = run_command([
        "ffprobe",
        "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        str(video_path)
    ])

    return float(result.strip())


def validate_video(video_path):
    if not video_path.exists():
        raise RuntimeError("Video file not found.")

    duration = get_duration(video_path)

    if duration <= 0:
        raise RuntimeError("Invalid video duration.")

    if duration > MAX_VIDEO_SECONDS:
        raise RuntimeError(
            "Maximum video duration is 1 hour."
        )

    return duration


def clear_folder(folder):
    for item in folder.iterdir():
        if item.is_file() or item.is_symlink():
            item.unlink()
        elif item.is_dir():
            shutil.rmtree(item)


# ==========================================
# YOUTUBE DOWNLOAD
# ==========================================

def download_youtube(url):

    clear_folder(DOWNLOAD_DIR)

    options = {
        "format": "bv*+ba/b",
        "merge_output_format": "mp4",
        "outtmpl": str(
            DOWNLOAD_DIR / "nexvyro_video.%(ext)s"
        ),
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "retries": 10,
        "fragment_retries": 10,
        "file_access_retries": 5,
        "force_ipv4": True,
        "socket_timeout": 60,
        "continuedl": True,
        "remote_components": ["ejs:github"],
        "js_runtimes": {"node": {}},
    }

    with yt_dlp.YoutubeDL(options) as ydl:
        ydl.download([url])

    videos = list(
        DOWNLOAD_DIR.glob("nexvyro_video.*")
    )

    if not videos:
        raise RuntimeError(
            "YouTube download failed. Try another video."
        )

    video_path = max(
        videos,
        key=lambda p: p.stat().st_size
    )

    if video_path.suffix.lower() != ".mp4":

        converted_path = (
            DOWNLOAD_DIR / "nexvyro_video.mp4"
        )

        run_command([
            "ffmpeg", "-y",
            "-i", str(video_path),
            "-c:v", "libx264",
            "-c:a", "aac",
            "-movflags", "+faststart",
            str(converted_path)
        ])

        video_path = converted_path

    validate_video(video_path)

    return video_path


# ==========================================
# UPLOAD VIDEO
# ==========================================

def save_uploaded_video(uploaded_file):

    if uploaded_file.size > MAX_UPLOAD_MB * 1024 * 1024:
        raise RuntimeError(
            "Maximum upload size is 500 MB."
        )

    clear_folder(DOWNLOAD_DIR)

    video_path = (
        DOWNLOAD_DIR / "nexvyro_video.mp4"
    )

    with open(video_path, "wb") as f:
        f.write(uploaded_file.getbuffer())

    validate_video(video_path)

    return video_path


# ==========================================
# JSON EXTRACTION
# ==========================================

def extract_json(text):

    text = text.strip()

    text = re.sub(
        r"^```(?:json)?\s*|\s*```$",
        "",
        text,
        flags=re.IGNORECASE
    ).strip()

    match = re.search(
        r"\{.*\}",
        text,
        re.DOTALL
    )

    if not match:
        raise RuntimeError(
            "Gemini did not return valid JSON."
        )

    return json.loads(match.group(0))


# ==========================================
# GEMINI AI VIDEO ANALYSIS
# ==========================================

def analyze_video(
    video_path,
    api_key,
    clip_minutes,
    clip_count
):

    client = genai.Client(
        api_key=api_key
    )

    st.info("Uploading video to Gemini AI...")

    uploaded = client.files.upload(
        file=str(video_path)
    )

    progress = st.progress(0)
    status = st.empty()

    for attempt in range(180):

        uploaded = client.files.get(
            name=uploaded.name
        )

        state = str(uploaded.state).upper()

        if "ACTIVE" in state:
            break

        if "FAILED" in state:
            raise RuntimeError(
                "Gemini could not process this video."
            )

        status.info(
            f"Gemini processing video... "
            f"{attempt + 1}/180"
        )

        progress.progress(
            min((attempt + 1) / 180, 0.95)
        )

        time.sleep(5)

    else:
        raise RuntimeError(
            "Gemini processing timed out."
        )

    status.info(
        "AI is finding the best moments..."
    )

    clip_seconds = clip_minutes * 60

    prompt = f"""
You are an expert viral video editor.

Analyze the uploaded video.

Find up to {clip_count} interesting,
engaging and shareable moments.

Each clip MUST be approximately
{clip_seconds} seconds long.

Rules:
1. Use original video timestamps.
2. Never invent timestamps.
3. Do not exceed video duration.
4. Choose non-overlapping moments.
5. Prioritize interesting conversations,
   reactions, funny moments and strong hooks.
6. Return ONLY valid JSON.

Format:

{{
  "clips": [
    {{
      "start": 120,
      "end": 240,
      "title": "Interesting moment",
      "reason": "Why this moment is engaging"
    }}
  ]
}}

Return no more than {clip_count} clips.
"""

    interaction = client.interactions.create(
        model=MODEL_NAME,
        input=[
            {
                "type": "text",
                "text": prompt
            },
            {
                "type": "video",
                "uri": uploaded.uri,
                "mime_type": "video/mp4"
            }
        ]
    )

    progress.progress(1.0)
    status.success("AI analysis completed!")

    response_text = interaction.output_text

    if not response_text:
        raise RuntimeError(
            "Gemini returned an empty response."
        )

    result = extract_json(response_text)

    return result.get("clips", [])


# ==========================================
# CREATE VIDEO CLIPS
# ==========================================

def create_clip(
    video_path,
    start,
    end,
    index
):

    output_path = (
        CLIP_DIR /
        f"nexvyro_clip_{index:02d}.mp4"
    )

    duration = end - start

    if duration <= 0:
        raise RuntimeError(
            "Invalid clip timestamps."
        )

    command = [
        "ffmpeg", "-y",
        "-ss", str(start),
        "-i", str(video_path),
        "-t", str(duration),
        "-map", "0:v:0",
        "-map", "0:a?",
        "-vf",
        "scale=1080:1920:force_original_aspect_ratio=increase,"
        "crop=1080:1920",
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "23",
        "-c:a", "aac",
        "-b:a", "128k",
        "-movflags", "+faststart",
        "-avoid_negative_ts", "make_zero",
        str(output_path)
    ]

    run_command(command)

    if not output_path.exists():
        raise RuntimeError(
            "Clip generation failed."
        )

    if output_path.stat().st_size == 0:
        raise RuntimeError(
            "Generated clip is empty."
        )

    return output_path


# ==========================================
# CREATE ZIP
# ==========================================

def create_zip(files):

    zip_path = (
        OUTPUT_DIR / "Nexvyro_AI_Clips.zip"
    )

    with zipfile.ZipFile(
        zip_path,
        "w",
        compression=zipfile.ZIP_STORED
    ) as zip_file:

        for file in files:
            zip_file.write(
                file,
                arcname=file.name
            )

    return zip_path


# ==========================================
# DOWNLOAD BUTTON HELPER
# ==========================================

def download_button_for_file(
    file_path,
    label,
    filename,
    mime,
    key,
    primary=False
):

    with open(file_path, "rb") as file:
        file_data = file.read()

    st.download_button(
        label=label,
        data=file_data,
        file_name=filename,
        mime=mime,
        key=key,
        on_click="ignore",
        type="primary" if primary else "secondary",
        use_container_width=True
    )


# ==========================================
# MAIN USER INTERFACE
# ==========================================

st.title("🎬 Nexvyro AI Clipper")

st.caption(
    "Turn long videos into engaging vertical clips using AI."
)

st.markdown("---")

col1, col2 = st.columns(2)

with col1:

    st.markdown("### 🔗 YouTube Video")

    youtube_url = st.text_input(
        "Paste YouTube video link",
        placeholder="https://www.youtube.com/watch?v=..."
    )

with col2:

    st.markdown("### 📁 Upload Video")

    uploaded_video = st.file_uploader(
        "Choose a video",
        type=["mp4", "mov", "mkv", "webm"],
        help="Maximum upload size: 500 MB"
    )

st.markdown("---")

st.markdown("### ⚙️ Clip Settings")

col3, col4 = st.columns(2)

with col3:

    clip_minutes = st.selectbox(
        "Clip Duration",
        [2, 3, 4, 5],
        index=0,
        format_func=lambda x: f"{x} Minutes"
    )

with col4:

    clip_count = st.slider(
        "Maximum Number of Clips",
        min_value=1,
        max_value=10,
        value=5
    )

st.markdown("---")

st.markdown("### 🔑 Gemini AI API")

api_key = st.text_input(
    "Enter Gemini API Key",
    type="password",
    placeholder="Paste your Gemini API key"
)

st.caption(
    f"AI Model: {MODEL_NAME}"
)

st.markdown("---")


# ==========================================
# GENERATE BUTTON
# ==========================================

if st.button(
    "🚀 Generate AI Clips",
    type="primary",
    use_container_width=True
):

    try:

        if not api_key.strip():
            st.error(
                "Please enter your Gemini API key."
            )
            st.stop()

        if bool(youtube_url.strip()) == bool(uploaded_video):
            st.error(
                "Please provide either a YouTube link "
                "OR upload a video, not both."
            )
            st.stop()

        # Remove previous results.
        for folder in [CLIP_DIR, OUTPUT_DIR]:
            clear_folder(folder)

        st.session_state.pop(
            "nexvyro_files", None
        )

        st.session_state.pop(
            "nexvyro_details", None
        )

        with st.spinner(
            "Preparing your video..."
        ):

            if youtube_url.strip():

                if not re.match(
                    r"^https?://",
                    youtube_url.strip(),
                    re.IGNORECASE
                ):
                    raise RuntimeError(
                        "Please enter a valid video URL."
                    )

                video_path = download_youtube(
                    youtube_url.strip()
                )

            else:

                video_path = save_uploaded_video(
                    uploaded_video
                )

        duration = validate_video(video_path)

        st.success(
            f"Video ready! Duration: "
            f"{duration / 60:.1f} minutes"
        )

        with st.spinner(
            "Gemini AI is analyzing your video..."
        ):

            ai_clips = analyze_video(
                video_path,
                api_key.strip(),
                clip_minutes,
                clip_count
            )

        if not ai_clips:
            raise RuntimeError(
                "No suitable highlights found."
            )

        valid_clips = []

        for clip in ai_clips:

            try:

                start = float(clip["start"])
                end = float(clip["end"])

                clip_duration = end - start

                if start < 0 or end > duration:
                    continue

                if not (
                    clip_minutes * 60 - 15
                    <= clip_duration
                    <= clip_minutes * 60 + 15
                ):
                    continue

                valid_clips.append({
                    "start": start,
                    "end": end,
                    "title": str(
                        clip.get(
                            "title",
                            "AI Highlight"
                        )
                    ),
                    "reason": str(
                        clip.get("reason", "")
                    )
                })

            except (
                KeyError,
                TypeError,
                ValueError
            ):
                continue

        if not valid_clips:
            raise RuntimeError(
                "AI did not return valid timestamps."
            )

        st.markdown(
            "## ✂️ Creating Your Clips"
        )

        progress_bar = st.progress(0)
        status_text = st.empty()

        generated_files = []

        for index, clip in enumerate(
            valid_clips,
            start=1
        ):

            status_text.info(
                f"Creating clip {index}/"
                f"{len(valid_clips)}..."
            )

            output = create_clip(
                video_path,
                clip["start"],
                clip["end"],
                index
            )

            generated_files.append(output)

            progress_bar.progress(
                index / len(valid_clips)
            )

        status_text.success(
            "All clips generated successfully!"
        )

        st.session_state["nexvyro_files"] = [
            str(file)
            for file in generated_files
        ]

        st.session_state["nexvyro_details"] = (
            valid_clips
        )

    except Exception as error:

        st.error(
            f"Processing failed: {str(error)}"
        )

        with st.expander(
            "Technical error details"
        ):
            st.code(str(error))


# ==========================================
# DOWNLOAD SECTION
# ==========================================

if st.session_state.get("nexvyro_files"):

    st.markdown("---")

    st.markdown(
        "## 🎉 Your AI Clips Are Ready!"
    )

    files = [
        Path(file)
        for file in st.session_state["nexvyro_files"]
        if Path(file).is_file()
    ]

    details = st.session_state.get(
        "nexvyro_details",
        []
    )

    if not files:

        st.warning(
            "Clip files are no longer available. "
            "Please generate again."
        )

    else:

        for index, file in enumerate(files):

            st.markdown(
                f"### 🎬 Clip {index + 1}"
            )

            if index < len(details):

                st.write(
                    details[index].get(
                        "title",
                        "AI Highlight"
                    )
                )

                st.caption(
                    details[index].get(
                        "reason",
                        ""
                    )
                )

            st.video(str(file))

            st.caption(
                f"File size: "
                f"{file.stat().st_size / (1024 * 1024):.1f} MB"
            )

            download_button_for_file(
                file_path=file,
                label=f"⬇️ Download Clip {index + 1}",
                filename=f"Nexvyro_Clip_{index + 1}.mp4",
                mime="video/mp4",
                key=f"download_clip_{index}"
            )

        # ZIP DOWNLOAD

        st.markdown("---")

        st.markdown(
            "### 📦 Download All Clips"
        )

        zip_path = create_zip(files)

        st.caption(
            f"ZIP size: "
            f"{zip_path.stat().st_size / (1024 * 1024):.1f} MB"
        )

        download_button_for_file(
            file_path=zip_path,
            label="📥 Download All Clips ZIP",
            filename="Nexvyro_AI_Clips.zip",
            mime="application/zip",
            key="download_all_clips",
            primary=True
        )


# ==========================================
# FOOTER
# ==========================================

st.markdown("---")

st.caption(
    "© Nexvyro AI Clipper | Powered by Gemini AI and FFmpeg"
  )
  
