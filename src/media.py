"""Small FFmpeg / FFprobe helpers shared by the pipeline."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from typing import Optional

# Hide the console window that subprocesses would otherwise flash on Windows.
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def app_dir() -> str:
    """Folder of Clipper.exe when packaged, otherwise the project root."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def tool(name: str) -> str:
    """Path to ffmpeg / ffprobe: an 'ffmpeg' folder next to the app wins, then PATH."""
    exe = name + (".exe" if os.name == "nt" else "")
    for cand in (os.path.join(app_dir(), "ffmpeg", exe), os.path.join(app_dir(), "ffmpeg", "bin", exe),
                 os.path.join(app_dir(), exe)):
        if os.path.isfile(cand):
            return cand
    return shutil.which(name) or name


FFMPEG_HELP = (
    "FFmpeg was not found. Install it by opening PowerShell and running:  winget install Gyan.FFmpeg  "
    "then restart Clipper. (Or put ffmpeg.exe and ffprobe.exe in a folder named 'ffmpeg' next to Clipper.exe.)"
)


def has_tools() -> bool:
    return all(os.path.isfile(tool(t)) or shutil.which(tool(t)) for t in ("ffmpeg", "ffprobe"))


def require_tools() -> None:
    if not has_tools():
        raise RuntimeError(FFMPEG_HELP)


def run(cmd: list[str], cwd: Optional[str] = None) -> subprocess.CompletedProcess:
    """Run a command, raising a readable error with the stderr tail on failure."""
    if cmd and cmd[0] in ("ffmpeg", "ffprobe"):
        cmd = [tool(cmd[0])] + list(cmd[1:])
    proc = subprocess.run(
        cmd,
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        creationflags=_NO_WINDOW,
    )
    if proc.returncode != 0:
        tail = proc.stderr.decode("utf-8", "replace").strip().splitlines()[-15:]
        raise RuntimeError(f"{os.path.basename(cmd[0])} failed:\n" + "\n".join(tail))
    return proc


def probe(path: str) -> dict:
    """Return duration, size, fps and whether the file has audio."""
    out = run([
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration:stream=codec_type,width,height,avg_frame_rate,r_frame_rate",
        "-of", "json", path,
    ]).stdout
    data = json.loads(out or b"{}")
    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video" and s.get("width")), None)
    if video is None:
        raise RuntimeError("This file has no video stream.")

    def _fps(rate: str) -> float:
        try:
            num, den = rate.split("/")
            return float(num) / float(den) if float(den) else 0.0
        except (ValueError, AttributeError):
            return 0.0

    fps = _fps(video.get("avg_frame_rate", "")) or _fps(video.get("r_frame_rate", "")) or 30.0
    duration = float(data.get("format", {}).get("duration") or 0.0)
    return {
        "duration": duration,
        "width": int(video["width"]),
        "height": int(video["height"]),
        "fps": round(fps, 3),
        "has_audio": any(s.get("codec_type") == "audio" for s in streams),
    }


def extract_frame(src: str, at: float, out_path: str, width: int = 960, crop: Optional[dict] = None) -> str:
    vf = f"scale={width}:-2"
    if crop:
        vf = f"crop={crop['w']}:{crop['h']}:{crop['x']}:{crop['y']}," + vf
    run([
        "ffmpeg", "-y", "-loglevel", "error",
        "-ss", f"{max(0.0, at):.3f}", "-i", src,
        "-frames:v", "1", "-vf", vf, "-q:v", "3",
        out_path,
    ])
    return out_path


def extract_audio(src: str, out_wav: str, sample_rate: int = 16000) -> str:
    """Decode the audio track to 16 kHz mono PCM WAV (used by analysis + Whisper)."""
    run([
        "ffmpeg", "-y", "-loglevel", "error",
        "-i", src, "-vn", "-ac", "1", "-ar", str(sample_rate),
        "-c:a", "pcm_s16le", out_wav,
    ])
    return out_wav


def detect_bars(src: str, duration: float, width: int, height: int) -> Optional[dict]:
    """Detect letterbox / pillarbox black bars that are present throughout the video.

    Samples several points and takes the union of the detected picture areas, so a
    crop is only returned when the bars are consistent (dark scenes don't count).
    """
    import re

    boxes = []
    for frac in (0.1, 0.25, 0.4, 0.55, 0.7, 0.85):
        proc = subprocess.run(
            [tool("ffmpeg"), "-hide_banner", "-ss", f"{duration * frac:.2f}", "-t", "1", "-i", src,
             "-an", "-vf", "fps=4,cropdetect=limit=24:round=2:reset=0:skip=0", "-f", "null", "-"],
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, creationflags=_NO_WINDOW,
        )
        found = re.findall(r"crop=(\d+):(\d+):(\d+):(\d+)", proc.stderr.decode("utf-8", "replace"))
        if found:
            boxes.append(tuple(int(v) for v in found[-1]))
    if len(boxes) < 3:
        return None
    x0 = min(b[2] for b in boxes)
    y0 = min(b[3] for b in boxes)
    x1 = max(b[2] + b[0] for b in boxes)
    y1 = max(b[3] + b[1] for b in boxes)
    top, bottom, left, right = y0, height - y1, x0, width - x1
    crop_v = top >= height * 0.03 and bottom >= height * 0.03
    crop_h = left >= width * 0.03 and right >= width * 0.03
    if not (crop_v or crop_h):
        return None
    x, w = (x0, x1 - x0) if crop_h else (0, width)
    y, h = (y0, y1 - y0) if crop_v else (0, height)
    return {"x": x, "y": y, "w": w // 2 * 2, "h": h // 2 * 2}
