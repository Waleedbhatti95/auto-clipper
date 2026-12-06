CLIPPER - viral clips with captions, on your PC
================================================

1. Install FFmpeg once (if you don't have it). Open PowerShell and run:

       winget install Gyan.FFmpeg

   (Or put ffmpeg.exe and ffprobe.exe in a folder named "ffmpeg" next to Clipper.exe.)

2. Double-click Clipper.exe. A small window opens and the app opens in your browser.
   Keep that window open while you work; close it to quit.

3. Paste a video link or drop a video file, choose a layout and caption style,
   and click "Generate clips".

The first run downloads the speech model (about 480 MB) - this happens once.
Your projects, clips and models are saved in the "data" folder next to Clipper.exe
(or in %LOCALAPPDATA%\Clipper if this folder is read-only).

Windows SmartScreen may warn because the app is not code-signed:
click "More info" -> "Run anyway".
