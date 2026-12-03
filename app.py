
import os
import sys
import shutil
import subprocess
from pathlib import Path

import streamlit as st

# ---------------- CONFIG ----------------

st.set_page_config(
    page_title="Nexvyro AI Clipper",
    page_icon="🎬",
    layout="wide"
)

BASE_DIR = Path(".")
DOWNLOAD_DIR = BASE_DIR / "downloads"
CLIP_DIR = BASE_DIR / "clips"

DOWNLOAD_DIR.mkdir(exist_ok=True)
CLIP_DIR.mkdir(exist_ok=True)

st.title("🎬 Nexvyro AI Clipper")
st.caption("YouTube videos to vertical Shorts")

# ---------------- HELPERS ----------------

def check_tools():
    missing = [
        tool for tool in ["ffmpeg", "ffprobe"]
        if shutil.which(tool) is None
    ]

    if missing:
        raise RuntimeError(
            "Missing system tools: " + ", ".join(missing)
        )


def clean_old_files():
    for folder in [DOWNLOAD_DIR, CLIP_DIR]:
        for file in folder.iterdir():
            if file.is_file():
                file.unlink()


def download_video(url):
    output = str(DOWNLOAD_DIR / "source.%(ext)s")

    cmd = [
        sys.executable, "-m", "yt_dlp",
        "--no-playlist",
        "--no-part",
        "--force-overwrites",
        "-f", "bv*+ba/b",
        "--merge-output-format", "mp4",
        "-o", output,
        url
    ]

    result = subprocess.run(
        cmd,
        capture_output=True,
        text=True
    )

    if result.returncode != 0:
        raise RuntimeError(
            "YouTube download failed:\n"
            + (result.stderr or result.stdout or "Unknown error")
        )

    files = [
        f for f in DOWNLOAD_DIR.glob("source.*")
        if f.is_file()
        and not f.name.endswith((".part", ".ytdl"))
    ]

    if not files:
        raise RuntimeError("Downloaded video file not found.")

    return str(files[0])


def get_video_duration(video):
    result = subprocess.run(
        [
            "ffprobe",
            "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            video
        ],
        capture_output=True,
        text=True
    )

    if result.returncode != 0:
        raise RuntimeError(
            "FFprobe error:\n" + result.stderr
        )

    try:
        return float(result.stdout.strip())
    except ValueError:
        raise RuntimeError("Could not detect video duration.")


def create_clip(video, start, duration, index):
    output = CLIP_DIR / f"clip_{index}.mp4"

    cmd = [
        "ffmpeg", "-y",
        "-ss", str(start),
        "-i", video,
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
        str(output)
    ]

    result = subprocess.run(
        cmd,
        capture_output=True,
        text=True
    )

    if result.returncode != 0:
        raise RuntimeError(
            f"Clip {index} failed:\n" + result.stderr
        )

    if not output.exists() or output.stat().st_size == 0:
        raise RuntimeError(f"Clip {index} was not created.")

    return output


# ---------------- USER INTERFACE ----------------

url = st.text_input(
    "YouTube Video URL",
    placeholder="https://www.youtube.com/watch?v=..."
)

num_clips = st.slider(
    "Number of clips",
    min_value=1,
    max_value=20,
    value=10
)

clip_duration = st.slider(
    "Clip duration (seconds)",
    min_value=15,
    max_value=90,
    value=45
)

st.info(
    "This version creates evenly spaced clips. "
    "AI highlight detection and automatic captions "
    "are not enabled yet."
)

# ---------------- GENERATE ----------------

if st.button("🚀 Generate Clips", type="primary"):

    if not url.strip():
        st.error("Please enter a YouTube URL.")

    elif not (
        "youtube.com/" in url.lower()
        or "youtu.be/" in url.lower()
    ):
        st.error("Please enter a valid YouTube URL.")

    else:
        try:
            with st.spinner("Checking FFmpeg..."):
                check_tools()

            clean_old_files()

            with st.spinner("Downloading YouTube video..."):
                video = download_video(url)

            st.success("Video downloaded successfully!")

            total_duration = get_video_duration(video)

            if total_duration < clip_duration:
                raise RuntimeError(
                    "Video is shorter than selected clip duration."
                )

            max_clips = min(
                num_clips,
                max(1, int(total_duration // clip_duration))
            )

            if max_clips < num_clips:
                st.warning(
                    f"Only {max_clips} clips can fit "
                    "at the selected duration."
                )

            starts = [
                int(
                    i * (total_duration - clip_duration)
                    / max(1, max_clips - 1)
                )
                for i in range(max_clips)
            ]

            progress = st.progress(0)
            st.subheader("Your Clips")

            for i, start in enumerate(starts, 1):

                with st.spinner(
                    f"Creating clip {i}/{max_clips}..."
                ):
                    output = create_clip(
                        video,
                        start,
                        clip_duration,
                        i
                    )

                st.markdown(f"**Clip {i}**")
                st.video(str(output))

                with open(output, "rb") as file:
                    st.download_button(
                        f"⬇️ Download Clip {i}",
                        data=file.read(),
                        file_name=f"Nexvyro_Clip_{i}.mp4",
                        mime="video/mp4",
                        key=f"download_{i}"
                    )

                progress.progress(i / max_clips)

            st.success(
                f"Successfully created {max_clips} clips!"
            )

        except Exception as e:
            st.error("Processing failed!")
            st.code(str(e))
  
