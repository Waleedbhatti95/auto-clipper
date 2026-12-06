# Clipper

Turn long videos and streams into short, captioned, vertical clips — locally on your PC.

Paste a link (YouTube, Twitch, Kick, TikTok, X…) or drop a video file, and Clipper will:

1. **Find the viral moments.** Every second is scored on loudness, sudden loud reactions, hype words in the transcript ("no way", "let's go", "bhai"…), how dense the talking is, and on-screen action. Clips start and end on full sentences.
2. **Add animated captions.** Word-by-word captions from Whisper, in 6 styles: Bold Pop, Karaoke, One Word, Boxed, Neon, Minimal. You can set the position, size, words on screen, highlight colour and ALL CAPS.
   - **Urdu / Hindi**: choose **Roman** captions ("yaar ye to kamaal ho gaya") or the **native script**. Urdu script uses the bundled Noto Nastaliq Urdu font. For Roman captions, the speech is transcribed in Devanagari (which writes every vowel) and then converted to casual Roman Urdu.
3. **Reframe the video.**
   - **Vertical**: a 9:16 crop; drag the window to choose what stays in frame.
   - **Split**: the streamer's facecam on top (or bottom) and the gameplay below. Drag a box over the camera.
   - **Fit**: the whole video over a blurred background.
   - **Original**: keeps the source aspect ratio.

Black bars (letterbox/pillarbox) are detected and removed automatically. The analysis and transcript are cached, so changing the style and clicking **Regenerate** only re-renders.

## Download (Windows)

Get **Clipper-windows.zip** from the [Releases page](https://github.com/Waleedbhatti95/auto-clipper/releases/latest), unzip it, install FFmpeg once (`winget install Gyan.FFmpeg`), and double-click **Clipper.exe**. No Python needed.

## Run from source

Requirements: Python 3.10+, and FFmpeg on your PATH (`winget install Gyan.FFmpeg`).

```powershell
python -m venv venv
venv\Scripts\pip install -r requirements.txt
```

Then double-click `start.bat` (or run `venv\Scripts\python server.py`). The app opens at http://127.0.0.1:8000.

The first run downloads the Whisper speech model (`small` is about 480 MB) into `models/`. A model already saved at `models/faster-whisper-<size>` is used directly.

## Command line

```powershell
venv\Scripts\python main.py input\gameplay.mp4 -n 3 -l 30 --layout split --style karaoke
venv\Scripts\python main.py "https://www.youtube.com/watch?v=..." --layout crop --language ur
```

## Where things go

Each video gets a folder `output/<project-id>/` containing the source, the cached analysis and transcript, and `clips/clip_01.mp4…`. Delete projects from the **Recent** list on the home page.

## Speed (CPU only, 12 threads)

For a 10-minute 4K, 60 fps video: about 30 s of analysis, about 1.5 min of transcription (`small` model), and about 40 s to render each 30-second clip. An NVIDIA GPU is used automatically for transcription if CUDA is available. Pick **Accuracy → Fast** for quicker transcription.

**Urdu tips:** Urdu-script captions are the most accurate. Roman captions are good for casual talk, but can misspell formal Persian/Arabic vocabulary (news, speeches). **Accuracy → Best** (the `medium` model, a 1.5 GB download, about 2.5× slower) should improve them, since `small` is the weak point here. Urdu/Hindi transcription runs at about real-time speed on CPU.

## Build the exe yourself

```powershell
powershell -ExecutionPolicy Bypass -File packaging\build.ps1
```

This creates `dist\Clipper\Clipper.exe` and `dist\Clipper-windows.zip`. Pushing a tag such as `v1.0.1` makes GitHub Actions build the exe and publish it as a Release automatically.

## Tests

```powershell
venv\Scripts\python -m unittest discover -s tests -v
```

## Code map

| File | Purpose |
| --- | --- |
| `server.py` | FastAPI app + JSON API, serves `web/` |
| `web/` | Frontend (plain HTML/CSS/JS, no build step) |
| `src/pipeline.py` | Jobs, background worker, caching |
| `src/ingest.py` | yt-dlp download |
| `src/analyze.py` | Per-second loudness + key-frame motion |
| `src/transcribe.py` | faster-whisper with word timestamps |
| `src/highlights.py` | Viral-moment scoring and clip selection |
| `src/captions.py` | Caption styles → ASS subtitles |
| `src/roman.py` | Devanagari → Roman Urdu converter |
| `src/render.py` | FFmpeg layouts (crop / split / blur / original) |
