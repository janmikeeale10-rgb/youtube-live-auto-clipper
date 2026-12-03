
import os
import re
import json
import subprocess
from pathlib import Path

import streamlit as st
import yt_dlp
import google.generativeai as genai

# ---------------- CONFIG ----------------

st.set_page_config(
    page_title="Nexvyro AI Clipper",
    page_icon="🎬",
    layout="wide"
)

DOWNLOAD_DIR = Path("downloads")
CLIP_DIR = Path("clips")

DOWNLOAD_DIR.mkdir(exist_ok=True)
CLIP_DIR.mkdir(exist_ok=True)

st.title("🎬 Nexvyro AI Clipper")
st.caption("AI Powered YouTube Shorts Generator")

# ---------------- SIDEBAR ----------------

st.sidebar.title("⚙️ Settings")

api_key = st.sidebar.text_input(
    "Gemini API Key",
    type="password"
)

model_name = st.sidebar.selectbox(
    "AI Model",
    ["gemini-2.5-flash", "gemini-2.0-flash"]
)

num_clips = st.sidebar.slider(
    "Number of Clips",
    1, 20, 5
)

clip_duration = st.sidebar.slider(
    "Clip Duration",
    15, 90, 45
)

# ---------------- DOWNLOAD VIDEO ----------------

def download_video(url):

    output = str(DOWNLOAD_DIR / "video.%(ext)s")

    options = {
        "format": "bv*+ba/b",
        "outtmpl": output,
        "merge_output_format": "mp4",
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "socket_timeout": 60,
        "retries": 5,
        "fragment_retries": 5,
        "js_runtimes": {"node": {}},
        "remote_components": ["ejs:github"],
        "force_ipv4": True,
    }

    with yt_dlp.YoutubeDL(options) as ydl:
        info = ydl.extract_info(url, download=True)

    files = [
        f for f in DOWNLOAD_DIR.glob("video.*")
        if f.suffix.lower() in [".mp4", ".mkv", ".webm"]
    ]

    if not files:
        raise Exception("Downloaded video not found.")

    return files[0], info


# ---------------- GEMINI AI ----------------

def get_ai_timestamps(video_path, number, duration):

    genai.configure(api_key=api_key)

    model = genai.GenerativeModel(model_name)

    uploaded = genai.upload_file(str(video_path))

    prompt = f"""
    Analyze this video and select {number}
    interesting moments for YouTube Shorts.

    Each clip should be around {duration} seconds.

    Return ONLY valid JSON:

    {{
      "clips": [
        {{
          "start": 30,
          "end": 75,
          "title": "Interesting title"
        }}
      ]
    }}

    Rules:
    - Use seconds for start and end.
    - Do not exceed video duration.
    - Avoid duplicate moments.
    - Select engaging moments.
    - Minimum 15 seconds per clip.
    - Maximum {duration} seconds per clip.
    """

    response = model.generate_content(
        [uploaded, prompt]
    )

    text = response.text.strip()
    text = re.sub(r"```json|```", "", text).strip()

    data = json.loads(text)

    return data["clips"]


# ---------------- CREATE CLIPS ----------------

def create_clip(video, start, end, index):

    output = CLIP_DIR / f"nexvyro_clip_{index}.mp4"

    command = [
        "ffmpeg",
        "-y",
        "-ss", str(start),
        "-i", str(video),
        "-t", str(end - start),
        "-vf",
        "scale=1080:1920:force_original_aspect_ratio=increase,"
        "crop=1080:1920",
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "23",
        "-c:a", "aac",
        "-b:a", "128k",
        "-movflags", "+faststart",
        str(output)
    ]

    subprocess.run(
        command,
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE
    )

    return output


# ---------------- MAIN APP ----------------

st.subheader("📥 YouTube Video")

video_url = st.text_input(
    "Paste YouTube Video URL",
    placeholder="https://www.youtube.com/watch?v=..."
)

if st.button("🚀 Generate AI Clips", type="primary"):

    if not video_url:
        st.error("Please enter YouTube URL.")

    elif not api_key:
        st.error("Please enter Gemini API Key.")

    else:

        try:

            with st.spinner("Downloading video..."):

                video, info = download_video(video_url)

            video_duration = info.get("duration", 0)

            if video_duration > 3600:
                raise Exception(
                    "Maximum video duration is 1 hour."
                )

            if not video_duration:
                raise Exception(
                    "Could not detect video duration."
                )

            st.success("Video downloaded successfully!")

            st.write(
                "Video:",
                info.get("title", "Unknown")
            )

            st.write(
                "Duration:",
                round(video_duration / 60, 2),
                "minutes"
            )

            with st.spinner("Gemini AI analyzing video..."):

                clips = get_ai_timestamps(
                    video,
                    num_clips,
                    clip_duration
                )

            if not clips:
                raise Exception("AI could not find clips.")

            progress = st.progress(0)

            valid_clips = []

            for clip in clips:

                start = float(clip["start"])
                end = float(clip["end"])

                if (
                    start >= 0
                    and end > start
                    and end <= video_duration
                    and 15 <= end - start <= clip_duration
                ):
                    valid_clips.append(clip)

            if not valid_clips:
                raise Exception("No valid clips were generated.")

            for index, clip in enumerate(valid_clips, start=1):

                start = float(clip["start"])
                end = float(clip["end"])

                title = clip.get(
                    "title",
                    f"Nexvyro Clip {index}"
                )

                with st.spinner(f"Creating clip {index}..."):

                    output = create_clip(
                        video,
                        start,
                        end,
                        index
                    )

                st.subheader(f"🎬 {title}")

                st.video(str(output))

                with open(output, "rb") as file:

                    st.download_button(
                        label=f"⬇️ Download Clip {index}",
                        data=file.read(),
                        file_name=output.name,
                        mime="video/mp4",
                        key=f"download_{index}"
                    )

                progress.progress(
                    index / len(valid_clips)
                )

            st.balloons()

            st.success(
                "Nexvyro AI Clipping Completed!"
            )

        except Exception as e:

            st.error(
                f"Processing failed: {str(e)}"
            )


# ---------------- FOOTER ----------------

st.divider()

st.caption(
    "Nexvyro AI Clipper | Powered by Gemini AI"
  )
