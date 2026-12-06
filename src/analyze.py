"""Signal analysis: per-second audio loudness and visual change.

Both are designed to stay fast on long / 4K streams:
* loudness reads the 16 kHz mono WAV that Whisper uses anyway;
* visual change decodes key-frames only (``-skip_frame nokey``) at 64x36,
  which avoids decoding every frame of a high-resolution video.
"""
from __future__ import annotations

import math
import os
import re
import subprocess
import tempfile
import wave

import numpy as np

from src.media import _NO_WINDOW, tool


def loudness_per_second(wav_path: str, duration: float) -> np.ndarray:
    """RMS loudness in dBFS for every second of the WAV file."""
    n_secs = max(1, math.ceil(duration))
    out = np.full(n_secs, -90.0, dtype=np.float32)
    with wave.open(wav_path, "rb") as wf:
        sr = wf.getframerate()
        sec = 0
        while sec < n_secs:
            raw = wf.readframes(sr)
            if not raw:
                break
            x = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
            # Use the louder half of 0.25 s sub-windows so short shouts register.
            q = max(1, len(x) // 4)
            parts = [x[i:i + q] for i in range(0, len(x), q) if len(x[i:i + q])]
            rms = max(float(np.sqrt(np.mean(p * p))) for p in parts)
            out[sec] = 20.0 * math.log10(rms + 1e-6)
            sec += 1
    return out


def motion_per_second(video_path: str, duration: float) -> np.ndarray:
    """Visual change score per second from consecutive key-frames (0 when unknown)."""
    n_secs = max(1, math.ceil(duration))
    w, h = 64, 36
    with tempfile.TemporaryFile() as err:
        proc = subprocess.run(
            [
                tool("ffmpeg"), "-hide_banner", "-nostats", "-loglevel", "info",
                "-skip_frame", "nokey", "-i", video_path, "-an",
                "-vf", f"scale={w}:{h},format=gray,showinfo",
                "-fps_mode", "passthrough", "-f", "rawvideo", "pipe:1",
            ],
            stdout=subprocess.PIPE,
            stderr=err,
            creationflags=_NO_WINDOW,
        )
        err.seek(0)
        log = err.read().decode("utf-8", "replace")
    data = proc.stdout
    frames = np.frombuffer(data[: (len(data) // (w * h)) * w * h], dtype=np.uint8).reshape(-1, h, w)
    times = [float(t) for t in re.findall(r"pts_time:\s*([0-9.]+)", log)]
    count = min(len(frames), len(times))
    scores = np.zeros(n_secs, dtype=np.float32)
    if count < 2:
        return scores

    frames = frames[:count].astype(np.float32)
    diffs = np.abs(np.diff(frames, axis=0)).mean(axis=(1, 2))  # 0..255
    for i, d in enumerate(diffs):
        a = int(times[i])
        b = max(a + 1, int(math.ceil(times[i + 1])))
        scores[a:min(b, n_secs)] = np.maximum(scores[a:min(b, n_secs)], d)
    return scores


def save_signals(path: str, loudness: np.ndarray, motion: np.ndarray) -> None:
    np.savez_compressed(path, loudness=loudness, motion=motion)


def load_signals(path: str) -> tuple[np.ndarray, np.ndarray] | None:
    if not os.path.isfile(path):
        return None
    d = np.load(path)
    return d["loudness"], d["motion"]
