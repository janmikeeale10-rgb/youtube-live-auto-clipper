
import os
import re
import subprocess
import streamlit as st
import google.generativeai as genai

from pathlib import Path

st.set_page_config(
    page_title="Nexvyro AI Clipper",
    page_icon="🎬",
    layout="wide"
)

st.title("🎬 Nexvyro AI Clipper")
st.caption("AI-powered YouTube to Shorts clipping")

os.makedirs("downloads", exist_ok=True)
os.makedirs("clips", exist_ok=True)


def download_video(url):
    output = "downloads/source.%(ext)s"

    cmd = [
        "yt-dlp",
        "--no-playlist",
        "-f", "best[ext=mp4]/best",
        "--merge-output-format", "mp4",
        "--force-overwrites",
        "-o", output,
        url
    ]

    subprocess.run(cmd, check=True)

    files = list(Path("downloads").glob("source.*"))
    if not files:
        raise Exception("Video download failed")

    return str(files[0])


def get_video_duration(video):
    result = subprocess.run(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            video
        ],
        capture_output=True,
        text=True,
        check=True
    )

    return float(result.stdout.strip())


def create_clip(video, start, duration, index):
    output = f"clips/clip_{index}.mp4"

    subprocess.run([
        "ffmpeg", "-y",
        "-ss", str(start),
        "-i", video,
        "-t", str(duration),
        "-vf",
        "scale=1080:1920:force_original_aspect_ratio=increase,"
        "crop=1080:1920",
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "23",
        "-c:a", "aac",
        "-movflags", "+faststart",
        output
    ], check=True)

    return output


url = st.text_input("YouTube Video URL")

api_key = st.text_input(
    "Gemini API Key",
    type="password"
)

num_clips = st.slider(
    "Number of clips", 1, 20, 10
)

clip_duration = st.slider(
    "Clip duration (seconds)", 15, 90, 45
)

model_name = st.selectbox(
    "AI Caption Model",
    ["gemini-2.5-flash", "gemini-2.0-flash"]
)

if st.button("🚀 Generate Clips", type="primary"):

    if not url or not api_key:
        st.error("Enter YouTube URL and Gemini API Key")

    else:
        try:
            genai.configure(api_key=api_key)
            model = genai.GenerativeModel(model_name)

            with st.spinner("Downloading YouTube video..."):
                video = download_video(url)

            total_duration = get_video_duration(video)

            if total_duration < clip_duration:
                raise Exception("Video is shorter than selected clip duration")

            st.success("Video downloaded successfully!")

            # Divide video into evenly spaced clips
            max_clips = min(
                num_clips,
                int(total_duration // clip_duration)
            )

            starts = [
                int(i * (total_duration - clip_duration) /
                    max(1, max_clips - 1))
                for i in range(max_clips)
            ]

            for i, start in enumerate(starts, 1):

                with st.spinner(f"Creating clip {i}/{max_clips}..."):
                    output = create_clip(
                        video,
                        start,
                        clip_duration,
                        i
                    )

                st.video(output)

                st.download_button(
                    f"Download Clip {i}",
                    data=open(output, "rb").read(),
                    file_name=f"nexvyro_clip_{i}.mp4",
                    mime="video/mp4",
                    key=f"download_{i}"
                )

            st.success(f"Created {max_clips} clips!")

        except subprocess.CalledProcessError as e:
            st.error(
                "Video processing/download failed. "
                "Check YouTube availability and FFmpeg."
            )
            st.code(str(e))

        except Exception as e:
            st.error(f"Error: {str(e)}")
