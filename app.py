import streamlit as st
import yt_dlp
import os
import json
import re
import zipfile
import subprocess
from faster_whisper import WhisperModel
from google import genai

st.set_page_config(
    page_title="Nexvyro",
    page_icon="🎬",
    layout="wide"
)

st.title("🎬 Nexvyro")
st.write("Turn YouTube videos into 10 Shorts automatically")

url = st.text_input("Paste YouTube Video URL")

api_key = st.text_input(
    "Gemini API Key",
    type="password"
)

duration = st.slider(
    "Clip duration",
    20, 60, 45
)

if st.button("🚀 Start Clipping"):

    if not url or not api_key:
        st.error("Enter YouTube URL and API Key")

    else:
        try:
            os.makedirs("clips", exist_ok=True)

            st.write("Downloading video...")

            options = {
                "format": "best[ext=mp4]/best",
                "outtmpl": "source.%(ext)s",
                "noplaylist": True
            }

            with yt_dlp.YoutubeDL(options) as ydl:
                info = ydl.extract_info(url, download=True)
                video = ydl.prepare_filename(info)

            st.success("Video downloaded!")

            st.write("AI analyzing video...")

            model = WhisperModel(
                "base",
                device="cpu",
                compute_type="int8"
            )

            segments, _ = model.transcribe(video)
            segments = list(segments)

            transcript = "\n".join(
                f"{s.start:.1f} - {s.end:.1f}: {s.text}"
                for s in segments
            )

            if not transcript.strip():
                raise Exception("No speech detected")

            st.write("Selecting 10 highlights...")

            client = genai.Client(api_key=api_key)

            prompt = f"""
            Select exactly 10 interesting moments
            for YouTube Shorts.

            Each clip should be around {duration} seconds.
            Do not overlap clips.
            Use valid timestamps.

            Return only JSON:
            {{
              "clips": [
                {{"start": 10, "end": 55, "title": "Highlight"}}
              ]
            }}

            Transcript:
            {transcript[:30000]}
            """

            response = client.models.generate_content(
                model="gemini-2.5-flash",
                contents=prompt
            )

            match = re.search(
                r"\{.*\}",
                response.text,
                re.DOTALL
            )

            if not match:
                raise Exception("Invalid AI response")

            selected = json.loads(
                match.group()
            )["clips"][:10]

            zip_name = "Nexvyro_10_Shorts.zip"

            with zipfile.ZipFile(zip_name, "w") as archive:

                for i, clip in enumerate(selected):

                    start = max(0, float(clip["start"]))
                    end = min(
                        float(clip["end"]),
                        float(info.get("duration", 999999))
                    )

                    if end <= start:
                        continue

                    output = f"clips/short_{i+1}.mp4"
                    subtitle = f"clips/sub_{i+1}.srt"

                    lines = []
                    n = 1

                    for seg in segments:
                        a = max(seg.start, start)
                        b = min(seg.end, end)

                        if b <= a:
                            continue

                        def stamp(t):
                            ms = int(max(0, t-start) * 1000)
                            h, ms = divmod(ms, 3600000)
                            m, ms = divmod(ms, 60000)
                            s, ms = divmod(ms, 1000)
                            return f"{h:02}:{m:02}:{s:02},{ms:03}"

                        lines.extend([
                            str(n),
                            f"{stamp(a)} --> {stamp(b)}",
                            seg.text.strip(),
                            ""
                        ])
                        n += 1

                    with open(subtitle, "w", encoding="utf-8") as f:
                        f.write("\n".join(lines))

                    command = [
                        "ffmpeg", "-y",
                        "-ss", str(start),
                        "-i", video,
                        "-t", str(end-start),
                        "-vf",
                        "scale=1080:1920:force_original_aspect_ratio=increase,"
                        "crop=1080:1920,"
                        f"subtitles={subtitle}:force_style='FontSize=18,"
                        "Outline=2,Alignment=2,MarginV=100'",
                        "-c:v", "libx264",
                        "-preset", "ultrafast",
                        "-c:a", "aac",
                        "-movflags", "+faststart",
                        output
                    ]

                    subprocess.run(
                        command,
                        check=True,
                        capture_output=True
                    )

                    archive.write(output)

                    st.success(
                        f"Clip {i+1}: {clip.get('title', 'Ready')}"
                    )

            with open(zip_name, "rb") as f:
                st.download_button(
                    "⬇️ Download All Clips",
                    f,
                    file_name=zip_name,
                    mime="application/zip"
                )

            st.success("Nexvyro clipping completed!")

        except Exception as e:
            st.error(f"Error: {e}")

st.caption("Nexvyro")
