"""Video ingestion: download from a link with yt-dlp, or accept a local file."""
from __future__ import annotations

import glob
import os
from typing import Callable, Optional

ProgressFn = Optional[Callable[[float, str], None]]

VIDEO_EXTS = (".mp4", ".mkv", ".webm", ".mov", ".avi", ".flv", ".m4v", ".ts")


def download_video(url: str, dest_dir: str, progress: ProgressFn = None, max_height: int = 1080) -> dict:
    """Download ``url`` into ``dest_dir/source.<ext>``.

    Returns ``{"path": str, "title": str}``. Works for YouTube, Twitch VODs/clips,
    Kick, TikTok, X and the other sites yt-dlp supports.
    """
    import yt_dlp  # imported lazily so the server starts even if yt-dlp is broken

    os.makedirs(dest_dir, exist_ok=True)

    def hook(d: dict) -> None:
        if progress is None:
            return
        if d.get("status") == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            done = d.get("downloaded_bytes") or 0
            frac = (done / total) if total else 0.0
            speed = d.get("_speed_str", "").strip()
            progress(min(frac, 0.99), f"Downloading… {frac * 100:.0f}% {speed}".strip())
        elif d.get("status") == "finished":
            progress(0.99, "Merging audio and video…")

    opts = {
        "format": (
            f"bv*[height<={max_height}][ext=mp4]+ba[ext=m4a]/"
            f"bv*[height<={max_height}]+ba/"
            f"b[height<={max_height}]/b"
        ),
        "outtmpl": os.path.join(dest_dir, "source.%(ext)s"),
        "merge_output_format": "mp4",
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "progress_hooks": [hook],
        "retries": 3,
        "fragment_retries": 3,
        "concurrent_fragment_downloads": 4,
    }
    from src.media import tool
    ffmpeg = tool("ffmpeg")
    if os.path.isfile(ffmpeg):
        opts["ffmpeg_location"] = os.path.dirname(ffmpeg)

    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
        if info is None:
            raise RuntimeError("Could not read that link.")
        if info.get("_type") == "playlist" and info.get("entries"):
            info = next(e for e in info["entries"] if e)

    candidates = [
        p for p in glob.glob(os.path.join(dest_dir, "source.*"))
        if p.lower().endswith(VIDEO_EXTS) and ".part" not in p
    ]
    if not candidates:
        raise RuntimeError("Download finished but no video file was produced.")
    path = max(candidates, key=os.path.getsize)
    return {"path": os.path.abspath(path), "title": info.get("title") or "Video"}
