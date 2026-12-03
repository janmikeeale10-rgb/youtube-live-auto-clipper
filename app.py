
import streamlit as st
import os
import re
import json
import time
import zipfile
import shutil
import subprocess
import tempfile
from pathlib import Path
from google import genai
from google.genai import types

# ---------------- CONFIG ----------------

st.set_page_config(
    page_title="Nexvyro AI Clipper",
    page_icon="🎬",
    layout="wide"
)

st.title("🎬 Nexvyro AI Clipper")
st.caption("Turn long videos into engaging short clips with AI")

MAX_SIZE = 300 * 1024 * 1024
MAX_DURATION = 3600

# ---------------- HELPERS ----------------

def run_command(command):
    result = subprocess.run(
        command,
        capture_output=True,
        text=True
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr[-2500:])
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


def clean_json(text):
    text = re.sub(
        r"```(?:json)?",
        "",
        text,
        flags=re.IGNORECASE
    )
    return text.replace("```", "").strip()


def create_clips(client, uploaded_file, duration, count, clip_length):
    prompt = f"""
Analyze this video and find the {count} most interesting,
engaging and valuable moments.

Video duration: {duration} seconds.

Create exactly {count} clips.
Each clip must be between {clip_length} and 300 seconds.
Do not exceed the video duration.

Choose moments with:
- Strong hooks
- Interesting conversations
- Funny or emotional moments
- Valuable information
- High audience engagement potential

Return ONLY valid JSON in this format:

{{
  "clips": [
    {{
      "start": 10,
      "end": 150,
      "title": "Interesting moment",
      "reason": "Why this moment is engaging"
    }}
  ]
}}

All timestamps must be in seconds.
Do not invent timestamps.
"""

    response = client.models.generate_content(
        model="gemini-2.5-flash",
        contents=[uploaded_file, prompt]
    )

    data = json.loads(clean_json(response.text))
    return data.get("clips", [])


def render_clip(video, output, start, length):
    run_command([
        "ffmpeg",
        "-y",
        "-ss", str(start),
        "-i", str(video),
        "-t", str(length),
        "-vf",
        "scale=720:1280:force_original_aspect_ratio=increase,"
        "crop=720:1280,setsar=1",
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "23",
        "-c:a", "aac",
        "-b:a", "128k",
        "-movflags", "+faststart",
        "-pix_fmt", "yuv420p",
        str(output)
    ])


# ---------------- API KEY ----------------

api_key = st.text_input(
    "Gemini API Key",
    type="password",
    help="Enter your Google Gemini API key"
)

# ---------------- VIDEO INPUT ----------------

st.subheader("1. Upload your video")

video = st.file_uploader(
    "Choose a video",
    type=["mp4", "mov", "mkv", "webm"]
)

if video:
    st.success(f"Selected: {video.size / (1024 * 1024):.1f} MB")

    if video.size > MAX_SIZE:
        st.error("Video exceeds the 300 MB upload limit.")
        video = None

st.subheader("2. Clip settings")

col1, col2 = st.columns(2)

with col1:
    clip_count = st.number_input(
        "Number of clips",
        min_value=1,
        max_value=20,
        value=5
    )

with col2:
    clip_minutes = st.selectbox(
        "Clip duration",
        options=[2, 3, 4, 5],
        index=1,
        format_func=lambda x: f"{x} minutes"
    )

st.caption("Maximum source video duration: 1 hour.")
st.caption("Output format: Vertical 9:16 MP4.")

# ---------------- PROCESS ----------------

if st.button("🚀 Generate AI Clips", type="primary",
             use_container_width=True):

    if not api_key:
        st.error("Please enter your Gemini API key.")

    elif not video:
        st.error("Please upload a video first.")

    else:
        try:
            client = genai.Client(api_key=api_key)

            with tempfile.TemporaryDirectory() as temp:
                work = Path(temp)

                # ASCII-only local filename
                video_path = work / "nexvyro_video.mp4"

                with open(video_path, "wb") as f:
                    shutil.copyfileobj(video, f)

                progress = st.progress(0)
                status = st.empty()

                status.info("Checking video duration...")

                duration = get_duration(video_path)

                if duration > MAX_DURATION:
                    raise ValueError(
                        "Video is longer than 1 hour."
                    )

                if duration < clip_minutes * 60:
                    raise ValueError(
                        "Video is shorter than the selected clip duration."
                    )

                progress.progress(10)

                # Upload with ASCII-only display name
                status.info("Uploading video to Gemini...")

                uploaded = client.files.upload(
                    file=str(video_path),
                    config=types.UploadFileConfig(
                        display_name="nexvyro_video.mp4"
                    )
                )

                # Wait until Gemini processes the video
                status.info("Gemini is processing your video...")

                for attempt in range(120):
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

                    time.sleep(5)

                else:
                    raise TimeoutError(
                        "Gemini processing timed out."
                    )

                progress.progress(35)

                # AI moment selection
                status.info("AI is finding the best moments...")

                clips = create_clips(
                    client,
                    uploaded,
                    duration,
                    int(clip_count),
                    int(clip_minutes * 60)
                )

                if not clips:
                    raise RuntimeError(
                        "AI could not find suitable clips."
                    )

                progress.progress(55)

                output_dir = work / "clips"
                output_dir.mkdir()

                # Render clips
                valid_clips = []

                for index, clip in enumerate(clips, start=1):

                    start = float(clip["start"])
                    end = float(clip["end"])

                    if start < 0 or end > duration or end <= start:
                        continue

                    length = end - start

                    if length < clip_minutes * 60 or length > 300:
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
                            "title": str(clip.get("title", f"Clip {index}")),
                            "reason": str(clip.get("reason", ""))
                        })

                    progress.progress(
                        min(55 + int(40 * index / len(clips)), 95)
                    )

                if not valid_clips:
                    raise RuntimeError(
                        "No valid clips were generated."
                    )

                # Create ZIP
                status.info("Preparing your download...")

                zip_path = work / "Nexvyro_Clips.zip"

                with zipfile.ZipFile(
                    zip_path, "w",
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

                st.subheader("3. Your AI clips")

                for item in valid_clips:
                    st.write(f"🎬 **{item['title']}**")
                    st.caption(item["reason"])
                    st.video(str(item["file"]))

                st.download_button(
                    "⬇️ Download All Clips (ZIP)",
                    data=zip_data,
                    file_name="Nexvyro_Clips.zip",
                    mime="application/zip",
                    use_container_width=True
                )

                # Delete Gemini uploaded file
                try:
                    client.files.delete(name=uploaded.name)
                except Exception:
                    pass

        except Exception as e:
            st.error(f"Processing failed: {str(e)}")

st.divider()
st.caption("Nexvyro AI Clipper | Powered by Gemini AI")
