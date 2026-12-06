"""Speech-to-text with word timestamps via faster-whisper (runs locally on CPU or GPU)."""
from __future__ import annotations

import os
import threading
from typing import Callable, Optional

os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

_models: dict = {}
_lock = threading.Lock()


def _resolve_model(size: str, models_dir: str) -> str:
    """Prefer a model already on disk (models/faster-whisper-<size>) over downloading."""
    local = os.path.join(models_dir, f"faster-whisper-{size}")
    if os.path.isfile(os.path.join(local, "model.bin")):
        return local
    return size


def _load(size: str, models_dir: str):
    from faster_whisper import WhisperModel

    key = (size, models_dir)
    with _lock:
        if key not in _models:
            device, compute = "cpu", "int8"
            try:
                import ctranslate2
                if ctranslate2.get_cuda_device_count() > 0:
                    device, compute = "cuda", "float16"
            except Exception:
                pass
            _models[key] = WhisperModel(
                _resolve_model(size, models_dir),
                device=device,
                compute_type=compute,
                download_root=models_dir,
                cpu_threads=max(1, (os.cpu_count() or 4)),
            )
        return _models[key]


def _read_wav(path: str):
    """Load a 16 kHz mono 16-bit WAV as float32 (avoids faster-whisper's PyAV decoder,
    which breaks with some PyAV versions)."""
    import wave

    import numpy as np

    with wave.open(path, "rb") as wf:
        if wf.getframerate() != 16000 or wf.getnchannels() != 1 or wf.getsampwidth() != 2:
            raise ValueError("Expected 16 kHz mono 16-bit WAV")
        pcm = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16)
    return pcm.astype(np.float32) / 32768.0


def transcribe(
    audio_path: str,
    model_size: str = "small",
    language: Optional[str] = None,
    models_dir: str = "models",
    duration: float = 0.0,
    progress: Optional[Callable[[float, str], None]] = None,
) -> dict:
    """Transcribe ``audio_path``.

    Returns ``{"language": str, "words": [{start, end, word}], "segments": [{start, end, text}]}``.
    """
    if progress:
        progress(0.0, f"Loading speech model ({model_size})…")
    model = _load(model_size, models_dir)

    segments_iter, info = model.transcribe(
        _read_wav(audio_path),
        language=language or None,
        word_timestamps=True,
        vad_filter=True,
        vad_parameters={"min_silence_duration_ms": 500},
        beam_size=1,
        condition_on_previous_text=False,
    )
    total = duration or getattr(info, "duration", 0.0) or 1.0

    words: list[dict] = []
    segments: list[dict] = []
    for seg in segments_iter:
        text = (seg.text or "").strip()
        if text:
            segments.append({"start": round(seg.start, 3), "end": round(seg.end, 3), "text": text})
        for w in seg.words or []:
            token = (w.word or "").strip()
            if token:
                words.append({"start": round(w.start, 3), "end": round(w.end, 3), "word": token})
        if progress:
            progress(min(seg.end / total, 0.999), f"Transcribing… {seg.end / 60:.1f} / {total / 60:.1f} min")

    return {"language": info.language, "words": words, "segments": segments}
