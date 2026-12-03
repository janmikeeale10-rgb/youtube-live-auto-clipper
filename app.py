import streamlit as st
import yt_dlp
import os

st.set_page_config(
    page_title="AI Auto Clipper",
    page_icon="🎬"
)

st.title("🎬 YouTube Live AI Auto Clipper")
st.write("Automatic video clipping dashboard")

urls = st.text_area(
    "Enter YouTube Live URLs (one per line)"
)

duration = st.number_input(
    "Clip duration (seconds)",
    min_value=15,
    max_value=180,
    value=60
)

if st.button("Start Clipping"):
    links = [x.strip() for x in urls.splitlines() if x.strip()]

    if not links:
        st.error("Enter at least one YouTube URL")
    else:
        for i, url in enumerate(links):
            st.write(f"Processing stream {i+1}")

            try:
                options = {
                    "format": "best",
                    "outtmpl": f"video_{i}.%(ext)s",
                    "download_sections": [
                        f"*0-{duration}"
                    ],
                    "force_keyframes_at_cuts": True
                }

                with yt_dlp.YoutubeDL(options) as ydl:
                    ydl.download([url])

                st.success(f"Stream {i+1} downloaded!")

            except Exception as e:
                st.error(str(e))

st.caption("AI Auto Clipper - Development Version")
