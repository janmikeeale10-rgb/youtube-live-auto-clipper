
import os
import re
import json
import time
import subprocess
from pathlib import Path

import streamlit as st
from google import genai

# =====================================
# NEXVYRO AI CLIPPER
# =====================================

st.set_page_config(
    page_title="Nexvyro AI Clipper",
    page_icon="🎬",
    layout="wide"
)

BASE_DIR = Path("workspace")
UPLOAD_DIR = BASE_DIR / "uploads"
CLIP_DIR = BASE_DIR / "clips"

UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
CLIP_DIR.mkdir(parents=True, exist_ok=True)

MAX_UPLOAD_MB = 300
MAX_VIDEO_SECONDS = 3600

st.title("🎬 Nexvyro AI Clipper")
st.caption("AI Powered Video Clipping Studio")

# =====================================
# SIDEBAR
# =====================================

st.sidebar.title("⚙️ Clip Settings")

api_key = st.sidebar.text_input(
    "Gemini API Key",
    type="password"
)

model_name = st.sidebar.selectbox(
    "Gemini AI Model",
    ["gemini-2.5-flash"]
)

num_clips = st.sidebar.slider(
    "Number of Clips",
    min_value=1,
    max_value=20,
    value=5
)

clip_duration = st.sidebar.slider(
    "Clip Duration (Seconds)",
    min_value=15,
    max_value=90,
    value=45
)

# =====================================
# VIDEO INFORMATION
# =====================================

def get_video_duration(video_path):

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
        check=True,
        timeout=60
    )

    return float(result.stdout.strip())


# =====================================
# GEMINI VIDEO ANALYSIS
# =====================================

def analyze_video(video_path):

    client = genai.Client(api_key=api_key)

    uploaded_file = client.files.upload(
        file=str(video_path)
    )

    progress = st.progress(0)
    status = st.empty()

    # Wait for Gemini video processing
    for attempt in range(120):

        current_file = client.files.get(
            name=uploaded_file.name
        )

        state = str(current_file.state).upper()

        if "ACTIVE" in state:
            break

        if "FAILED" in state:
            raise Exception(
                "Gemini could not process this video."
            )

        status.info(
            "Gemini is preparing your video..."
        )

        progress.progress(
            min((attempt + 1) / 120, 0.95)
        )

        time.sleep(5)

    else:
        raise Exception(
            "Gemini video processing timed out."
        )

    prompt = f"""
Analyze the uploaded video carefully.

Find {num_clips} interesting moments
for engaging YouTube Shorts.

Each clip must be between 15 and
{clip_duration} seconds.

Return ONLY valid JSON in this format:

{{
  "clips": [
    {{
      "start": 30,
      "end": 75,
      "title": "Interesting moment"
    }}
  ]
}}

IMPORTANT:
- Use timestamps in seconds.
- Do not exceed actual video duration.
- Avoid duplicate moments.
- Choose meaningful and engaging moments.
- Do not invent events.
- Return no Markdown.
"""

    response = client.models.generate_content(
        model=model_name,
        contents=[current_file, prompt]
    )

    progress.progress(1.0)
    status.success("AI analysis completed!")

    text = response.text.strip()

    text = re.sub(
        r"^```(?:json)?\s*|\s*```$",
        "",
        text
    ).strip()

    data = json.loads(text)

    return data.get("clips", [])


# =====================================
# CREATE VERTICAL CLIPS
# =====================================

def create_clip(
    video_path,
    start,
    end,
    index
):

    output = CLIP_DIR / f"nexvyro_clip_{index}.mp4"

    duration = end - start

    command = [
        "ffmpeg",
        "-y",
        "-ss", str(start),
        "-i", str(video_path),
        "-t", str(duration),
        "-map", "0:v:0",
        "-map", "0:a?",
        "-vf",
        "scale=1080:1920:force_original_aspect_ratio=increase,"
        "crop=1080:1920",
        "-c:v", "libx264",
        "-preset", "ultrafast",
        "-crf", "25",
        "-c:a", "aac",
        "-b:a", "128k",
        "-movflags", "+faststart",
        str(output)
    ]

    subprocess.run(
        command,
        capture_output=True,
        text=True,
        check=True,
        timeout=900
    )

    return output


# =====================================
# VIDEO UPLOAD
# =====================================

st.subheader("📤 Upload Your Video")

st.write(
    "Upload an MP4, MOV, MKV or WebM video."
)

uploaded_video = st.file_uploader(
    "Choose Video",
    type=["mp4", "mov", "mkv", "webm"],
    accept_multiple_files=False
)

if uploaded_video:

    file_size_mb = (
        uploaded_video.size / (1024 * 1024)
    )

    st.write(
        f"File size: {file_size_mb:.2f} MB"
    )

    if file_size_mb > MAX_UPLOAD_MB:

        st.error(
            "Maximum upload size is 300 MB."
        )

    else:

        st.success("Video ready for processing!")

        if st.button(
            "🚀 Generate AI Clips",
            type="primary",
            use_container_width=True
        ):

            if not api_key:

                st.error(
                    "Please enter your Gemini API Key."
                )

            else:

                try:

                    # Clean old files
                    for old_file in UPLOAD_DIR.iterdir():
                        if old_file.is_file():
                            old_file.unlink()

                    for old_file in CLIP_DIR.iterdir():
                        if old_file.is_file():
                            old_file.unlink()

                    safe_name = (
                        Path(uploaded_video.name).name
                    )

                    video_path = (
                        UPLOAD_DIR / safe_name
                    )

                    with st.spinner(
                        "Saving uploaded video..."
                    ):

                        with open(video_path, "wb") as f:
                            f.write(uploaded_video.getbuffer())

                    # Check duration
                    with st.spinner(
                        "Checking video duration..."
                    ):

                        video_duration = get_video_duration(
                            video_path
                        )

                    if video_duration > MAX_VIDEO_SECONDS:

                        raise Exception(
                            "Maximum supported video duration is 1 hour."
                        )

                    if video_duration <= 15:

                        raise Exception(
                            "Video must be longer than 15 seconds."
                        )

                    st.success(
                        f"Video ready: {video_duration / 60:.1f} minutes"
                    )

                    # AI analysis
                    with st.spinner(
                        "Gemini AI is finding interesting moments..."
                    ):

                        clips = analyze_video(video_path)

                    valid_clips = []

                    for clip in clips:

                        try:

                            start = float(clip["start"])
                            end = float(clip["end"])

                            if (
                                start >= 0
                                and end > start
                                and end <= video_duration
                                and 15 <= end - start <= clip_duration
                            ):

                                valid_clips.append(clip)

                        except (KeyError, TypeError, ValueError):
                            continue

                    if not valid_clips:

                        raise Exception(
                            "No valid clips found. Try another video."
                        )

                    st.subheader("🎬 Your Generated Clips")

                    progress = st.progress(0)

                    for index, clip in enumerate(
                        valid_clips,
                        start=1
                    ):

                        start = float(clip["start"])
                        end = float(clip["end"])

                        title = clip.get(
                            "title",
                            f"Nexvyro Clip {index}"
                        )

                        with st.spinner(
                            f"Creating clip {index}..."
                        ):

                            output = create_clip(
                                video_path,
                                start,
                                end,
                                index
                            )

                        st.markdown(
                            f"### {index}. {title}"
                        )

                        st.video(str(output))

                        with open(output, "rb") as f:

                            st.download_button(
                                label=f"⬇️ Download Clip {index}",
                                data=f.read(),
                                file_name=output.name,
                                mime="video/mp4",
                                key=f"download_{index}",
                                use_container_width=True
                            )

                        progress.progress(
                            index / len(valid_clips)
                        )

                    st.balloons()

                    st.success(
                        "Nexvyro AI Clipping Completed!"
                    )

                except Exception as error:

                    st.error(
                        f"Processing failed: {error}"
                    )


# =====================================
# FOOTER
# =====================================

st.divider()

st.caption(
    "Nexvyro AI Clipper | Powered by Gemini AI"
)
