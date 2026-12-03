
import os
import re
import json
import zipfile
import subprocess
import streamlit as st
import yt_dlp

from pathlib import Path
from faster_whisper import WhisperModel
from google import genai

st.set_page_config(
    page_title="Nexvyro AI Clipper",
    page_icon="🎬",
    layout="wide"
)

st.title("🎬 Nexvyro AI Clipper")
st.caption("AI-powered YouTube to Shorts clipping")

WORK = Path("nexvyro_output")
WORK.mkdir(exist_ok=True)

url = st.text_input("YouTube Video URL")

api_key = st.text_input(
    "Gemini API Key",
    type="password"
)

clip_count = st.slider(
    "Number of clips",
    1, 20, 5
)

clip_length = st.slider(
    "Clip duration (seconds)",
    15, 90, 45
)

model_size = st.selectbox(
    "AI Caption Model",
    ["base", "small", "medium"],
    index=1
)


def run_cmd(command):
    result = subprocess.run(
        command,
        capture_output=True,
        text=True
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr[-3000:])
    return result


def download_video(video_url):
    options = {
        "format": "best",
        "outtmpl": str(WORK / "source.%(ext)s"),
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "merge_output_format": "mp4"
    }

    with yt_dlp.YoutubeDL(options) as ydl:
        info = ydl.extract_info(video_url, download=True)

    if info.get("duration", 0) > 3600:
        raise ValueError("Video must be 1 hour or shorter.")

    files = [
        f for f in WORK.glob("source.*")
        if f.suffix.lower() in [".mp4", ".mkv", ".webm", ".mov"]
    ]

    if not files:
        raise RuntimeError("Downloaded video not found.")

    return files[0], info


def transcribe(video):
    model = WhisperModel(
        model_size,
        device="cpu",
        compute_type="int8"
    )

    segments, _ = model.transcribe(
        str(video),
        vad_filter=True,
        word_timestamps=False
    )

    return [
        {
            "start": float(s.start),
            "end": float(s.end),
            "text": s.text.strip()
        }
        for s in segments
    ]


def choose_clips(segments, duration):
    transcript = "\n".join(
        f'{s["start"]:.1f}-{s["end"]:.1f}: {s["text"]}'
        for s in segments
    )

    if api_key:
        try:
            client = genai.Client(api_key=api_key)

            prompt = f"""
Select {clip_count} interesting short-video moments
from this transcript.

Each clip must be approximately {clip_length} seconds.
Video duration: {duration} seconds.

Return ONLY JSON in this format:
[
  {{"start": 10, "end": 55, "title": "Interesting moment"}}
]

Do not select timestamps outside the video.
Do not overlap clips.

TRANSCRIPT:
{transcript[:25000]}
"""
            response = client.models.generate_content(
                model="gemini-2.5-flash",
                contents=prompt
            )

            raw = response.text.strip()
            raw = re.sub(r"^```(?:json)?", "", raw)
            raw = re.sub(r"```$", "", raw).strip()

            data = json.loads(raw)

            valid = []
            for item in data:
                start = max(0, float(item["start"]))
                end = min(duration, float(item["end"]))

                if end > start and end - start >= 10:
                    valid.append({
                        "start": start,
                        "end": end,
                        "title": str(item.get("title", "Nexvyro Clip"))
                    })

            if valid:
                return valid[:clip_count]

        except Exception as e:
            st.warning(f"Gemini selection fallback: {e}")

    # Automatic fallback: choose moments from transcript
    valid_segments = [
        s for s in segments
        if s["end"] - s["start"] >= 2
    ]

    if not valid_segments:
        raise RuntimeError("No speech segments found.")

    clips = []
    step = max(1, len(valid_segments) // clip_count)

    for i in range(0, len(valid_segments), step):
        segment = valid_segments[i]
        start = max(0, segment["start"] - 3)
        end = min(duration, start + clip_length)

        if end - start >= 10:
            clips.append({
                "start": start,
                "end": end,
                "title": f"Nexvyro Clip {len(clips) + 1}"
            })

        if len(clips) >= clip_count:
            break

    return clips


def make_srt(segments, start, end, path):
    def timestamp(seconds):
        milliseconds = int(seconds * 1000)
        hours = milliseconds // 3600000
        minutes = (milliseconds % 3600000) // 60000
        seconds = (milliseconds % 60000) // 1000
        millis = milliseconds % 1000
        return f"{hours:02}:{minutes:02}:{seconds:02},{millis:03}"

    lines = []
    index = 1

    for seg in segments:
        a = max(start, seg["start"])
        b = min(end, seg["end"])

        if b <= a:
            continue

        lines.extend([
            str(index),
            f"{timestamp(a-start)} --> {timestamp(b-start)}",
            seg["text"],
            ""
        ])
        index += 1

    path.write_text("\n".join(lines), encoding="utf-8")


def render_clip(video, segments, clip, number):
    start = clip["start"]
    end = clip["end"]
    duration = end - start

    srt = WORK / f"captions_{number}.srt"
    output = WORK / f"Nexvyro_Clip_{number}.mp4"

    make_srt(segments, start, end, srt)

    subtitle_path = str(srt.resolve()).replace("\\", "/")
    subtitle_path = subtitle_path.replace(":", r"\:")

    video_filter = (
        "scale=1080:1920:force_original_aspect_ratio=increase,"
        "crop=1080:1920,"
        f"subtitles='{subtitle_path}':"
        "force_style='FontName=Arial,FontSize=17,"
        "Bold=1,PrimaryColour=&H00FFFFFF,"
        "OutlineColour=&H00000000,Outline=3,"
        "Alignment=2,MarginV=180'"
    )

    run_cmd([
        "ffmpeg", "-y",
        "-ss", str(start),
        "-i", str(video),
        "-t", str(duration),
        "-vf", video_filter,
        "-c:v", "libx264",
        "-preset", "ultrafast",
        "-crf", "23",
        "-c:a", "aac",
        "-b:a", "128k",
        "-movflags", "+faststart",
        str(output)
    ])

    return output


if st.button("🚀 Generate AI Clips", type="primary"):
    if not url.strip():
        st.error("Enter a YouTube URL first.")
        st.stop()

    try:
        for f in WORK.iterdir():
            if f.is_file():
                f.unlink()

        with st.spinner("Downloading YouTube video..."):
            video, info = download_video(url)

        st.success(f"Downloaded: {info.get('title', 'Video')}")

        with st.spinner("AI is analyzing video audio..."):
            segments = transcribe(video)

        if not segments:
            st.error("No speech detected in this video.")
            st.stop()

        with st.spinner("Selecting interesting moments..."):
            clips = choose_clips(
                segments,
                float(info["duration"])
            )

        if not clips:
            st.error("No suitable clips found.")
            st.stop()

        outputs = []

        progress = st.progress(0)

        for i, clip in enumerate(clips):
            with st.spinner(f"Creating clip {i+1}/{len(clips)}..."):
                output = render_clip(
                    video,
                    segments,
                    clip,
                    i + 1
                )
                outputs.append(output)

            progress.progress((i + 1) / len(clips))

        zip_path = WORK / "Nexvyro_Clips.zip"

        with zipfile.ZipFile(
            zip_path, "w", zipfile.ZIP_DEFLATED
        ) as archive:
            for output in outputs:
                archive.write(output, output.name)

        st.success(f"Successfully created {len(outputs)} clips!")

        for output in outputs:
            st.video(str(output))

            with open(output, "rb") as file:
                st.download_button(
                    f"Download {output.name}",
                    data=file.read(),
                    file_name=output.name,
                    mime="video/mp4",
                    key=output.name
                )

        with open(zip_path, "rb") as file:
            st.download_button(
                "📦 Download All Clips (ZIP)",
                data=file.read(),
                file_name="Nexvyro_Clips.zip",
                mime="application/zip"
            )

    except Exception as error:
        st.error(f"Error: {error}")
        st.info("Check your YouTube URL, Gemini API key and FFmpeg installation.")
  
