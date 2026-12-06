"""Job orchestration: load a source, analyse it once, render clips as often as you like.

Layout of a job folder (``output/<job_id>/``)::

    source.mp4              downloaded / uploaded video
    preview.jpg             frame used by the UI to place the facecam box
    signals.npz             per-second loudness + motion (cached)
    transcript_<model>_<lang>.json   word-level transcript (cached)
    clips/clip_01.mp4 ...   rendered clips (replaced on every Generate)
    job.json                job state
"""
from __future__ import annotations

import json
import os
import queue
import re
import shutil
import threading
import time
import traceback
import uuid
from typing import Any, Callable, Optional

from src import analyze, captions, highlights, media, render, roman, transcribe
from src.ingest import download_video

ACTIVE = ("loading", "queued", "processing")
FONTS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web", "fonts")
URDU_FONT = "Noto Nastaliq Urdu"

DEFAULT_OPTIONS: dict[str, Any] = {
    "num_clips": 3,
    "clip_length": 30,
    "layout": "crop",            # original | crop | blur | split
    "cam_box": {"x": 0.02, "y": 0.04, "w": 0.26, "h": 0.30},
    "cam_position": "top",
    "split_ratio": 0.4,
    "focus_x": 0.5,
    "language": "",              # "" = auto-detect
    "model": "small",
    "captions": {
        "enabled": True, "style": "bold", "position": "auto", "words": None,
        "uppercase": None, "highlight": None, "size": "m",
        "script": "roman",       # Urdu/Hindi captions: "roman" (yaar kya hai) or "native"
    },
}

MODELS = ("tiny", "base", "small", "medium", "large-v3")


def _clamp(v: Any, lo: float, hi: float, default: float) -> float:
    try:
        return min(hi, max(lo, float(v)))
    except (TypeError, ValueError):
        return default


def sanitize_options(raw: dict | None) -> dict:
    raw = raw or {}
    o = json.loads(json.dumps(DEFAULT_OPTIONS))
    o["num_clips"] = int(_clamp(raw.get("num_clips"), 1, 20, 3))
    o["clip_length"] = _clamp(raw.get("clip_length"), 8, 180, 30)
    if raw.get("layout") in ("original", "crop", "blur", "split"):
        o["layout"] = raw["layout"]
    box = raw.get("cam_box") or {}
    if isinstance(box, dict):
        b = {k: _clamp(box.get(k), 0, 1, o["cam_box"][k]) for k in ("x", "y", "w", "h")}
        b["w"], b["h"] = max(0.03, min(b["w"], 1 - b["x"])), max(0.03, min(b["h"], 1 - b["y"]))
        o["cam_box"] = b
    o["cam_position"] = "bottom" if raw.get("cam_position") == "bottom" else "top"
    o["split_ratio"] = _clamp(raw.get("split_ratio"), 0.25, 0.6, 0.4)
    o["focus_x"] = _clamp(raw.get("focus_x"), 0, 1, 0.5)
    lang = str(raw.get("language") or "").strip().lower()
    o["language"] = lang if re.fullmatch(r"[a-z]{2,3}", lang) else ""
    if raw.get("model") in MODELS:
        o["model"] = raw["model"]
    c = raw.get("captions") or {}
    oc = o["captions"]
    oc["enabled"] = bool(c.get("enabled", True))
    if c.get("style") in captions.STYLES:
        oc["style"] = c["style"]
    if c.get("position") in ("auto", "top", "middle", "bottom"):
        oc["position"] = c["position"]
    if c.get("words"):
        oc["words"] = int(_clamp(c["words"], 1, 8, 3))
    if isinstance(c.get("uppercase"), bool):
        oc["uppercase"] = c["uppercase"]
    if isinstance(c.get("highlight"), str) and re.fullmatch(r"#[0-9a-fA-F]{6}", c["highlight"]):
        oc["highlight"] = c["highlight"]
    if c.get("size") in ("s", "m", "l"):
        oc["size"] = c["size"]
    if c.get("script") in ("roman", "native"):
        oc["script"] = c["script"]
    return o


class JobStore:
    """In-memory job registry persisted to ``<root>/<id>/job.json`` plus a single worker thread."""

    def __init__(self, root: str, models_dir: str):
        self.root = os.path.abspath(root)
        self.models_dir = os.path.abspath(models_dir)
        os.makedirs(self.root, exist_ok=True)
        self.jobs: dict[str, dict] = {}
        self.lock = threading.RLock()
        self.tasks: "queue.Queue[tuple[Callable, tuple]]" = queue.Queue()
        self._load_existing()
        threading.Thread(target=self._worker, daemon=True, name="clip-worker").start()

    # ----------------------------------------------------------------- state
    def _load_existing(self) -> None:
        for name in os.listdir(self.root):
            path = os.path.join(self.root, name, "job.json")
            if not os.path.isfile(path):
                continue
            try:
                with open(path, encoding="utf-8") as f:
                    job = json.load(f)
            except (OSError, ValueError):
                continue
            if job.get("status") in ACTIVE:
                has_source = bool(job.get("source_path")) and os.path.isfile(job["source_path"])
                job["status"] = "ready" if has_source and job.get("info") else "error"
                job["error"] = None if job["status"] == "ready" else "Interrupted (server restarted)."
                job["message"] = "Interrupted - press Generate to run again." if job["status"] == "ready" else ""
            self.jobs[job["id"]] = job

    def dir(self, job_id: str) -> str:
        return os.path.join(self.root, job_id)

    def get(self, job_id: str) -> Optional[dict]:
        with self.lock:
            job = self.jobs.get(job_id)
            return json.loads(json.dumps(job)) if job else None

    def list(self) -> list[dict]:
        with self.lock:
            jobs = sorted(self.jobs.values(), key=lambda j: j.get("created", 0), reverse=True)
            return [
                {k: j.get(k) for k in ("id", "title", "status", "created", "preview", "info")}
                | {"clip_count": len(j.get("clips") or [])}
                for j in jobs
            ]

    def update(self, job_id: str, persist: bool = False, **fields: Any) -> None:
        with self.lock:
            job = self.jobs[job_id]
            job.update(fields)
            job["updated"] = time.time()
            if persist:
                tmp = os.path.join(self.dir(job_id), "job.json.tmp")
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(job, f, ensure_ascii=False, indent=1)
                os.replace(tmp, os.path.join(self.dir(job_id), "job.json"))

    def delete(self, job_id: str) -> bool:
        with self.lock:
            job = self.jobs.get(job_id)
            if not job or job.get("status") in ("loading", "processing"):
                return False
            self.jobs.pop(job_id)
        shutil.rmtree(self.dir(job_id), ignore_errors=True)
        return True

    # ------------------------------------------------------------ public API
    def create(self, title: str, source_type: str, url: str = "") -> str:
        job_id = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
        os.makedirs(self.dir(job_id), exist_ok=True)
        with self.lock:
            self.jobs[job_id] = {
                "id": job_id, "created": time.time(), "title": title, "source_type": source_type,
                "source_url": url, "source_path": None, "status": "loading", "stage": "source",
                "progress": 0.0, "message": "Starting…", "error": None, "info": None, "preview": None,
                "options": DEFAULT_OPTIONS, "clips": [], "version": 0,
            }
        self.update(job_id, persist=True)
        return job_id

    def submit_url(self, job_id: str, url: str) -> None:
        self.tasks.put((self._ingest, (job_id, url, None)))

    def submit_file(self, job_id: str, path: str) -> None:
        self.tasks.put((self._ingest, (job_id, None, path)))

    def submit_generate(self, job_id: str, options: dict) -> None:
        self.update(job_id, persist=True, status="queued", stage="queued", progress=0.0,
                    message="Waiting in queue…", error=None, options=options)
        self.tasks.put((self._generate, (job_id, options)))

    # ---------------------------------------------------------------- worker
    def _worker(self) -> None:
        while True:
            fn, args = self.tasks.get()
            job_id = args[0]
            try:
                fn(*args)
            except Exception as exc:  # report every failure to the UI
                traceback.print_exc()
                with self.lock:
                    prev = self.jobs.get(job_id, {})
                    ready = prev.get("info") is not None and prev.get("source_path")
                if job_id in self.jobs:
                    self.update(job_id, persist=True, status="error" if not ready else "failed",
                                error=str(exc) or exc.__class__.__name__, message="")
            finally:
                self.tasks.task_done()

    def _progress(self, job_id: str, lo: float, hi: float) -> Callable[[float, str], None]:
        def cb(frac: float, msg: str) -> None:
            self.update(job_id, progress=round(lo + (hi - lo) * max(0.0, min(1.0, frac)), 4), message=msg)
        return cb

    def _ingest(self, job_id: str, url: Optional[str], path: Optional[str]) -> None:
        media.require_tools()
        jdir = self.dir(job_id)
        if url:
            self.update(job_id, stage="download", message="Fetching video info…")
            got = download_video(url, jdir, progress=self._progress(job_id, 0.0, 0.95))
            src, title = got["path"], got["title"]
        else:
            src, title = path, self.get(job_id)["title"]
        self.update(job_id, message="Reading video…", progress=0.96)
        info = media.probe(src)
        if info["duration"] <= 0:
            raise RuntimeError("Could not read the video duration - the file may be corrupt.")
        self.update(job_id, message="Checking for black bars…", progress=0.97)
        info["crop"] = media.detect_bars(src, info["duration"], info["width"], info["height"])
        media.extract_frame(src, min(info["duration"] * 0.3, max(0.0, info["duration"] - 1)),
                            os.path.join(jdir, "preview.jpg"), crop=info["crop"])
        self.update(job_id, persist=True, status="ready", stage="ready", progress=1.0,
                    message="Ready", title=title, source_path=src, info=info,
                    preview=f"/files/{job_id}/preview.jpg?t={int(time.time())}")

    @staticmethod
    def _wants_roman(opts: dict) -> bool:
        return opts["captions"]["enabled"] and opts["captions"].get("script", "roman") == "roman"

    def _transcript_cache(self, job_id: str, opts: dict) -> str:
        lang = opts["language"] or "auto"
        roman_mode = self._wants_roman(opts) and lang in ("ur", "hi", "auto")
        suffix = "_roman" if roman_mode else ""
        return os.path.join(self.dir(job_id), f"transcript_{opts['model']}_{lang}{suffix}.json")

    def _analyse(self, job_id: str, src: str, info: dict, opts: dict):
        """Return (loudness, motion, transcript), computing only what is not cached yet."""
        import numpy as np

        sig_path = os.path.join(self.dir(job_id), "signals.npz")
        tr_path = self._transcript_cache(job_id, opts)
        signals = analyze.load_signals(sig_path)
        transcript = None
        if os.path.isfile(tr_path):
            with open(tr_path, encoding="utf-8") as f:
                transcript = json.load(f)
        if not info.get("has_audio"):
            transcript = transcript or {"language": "", "words": [], "segments": []}

        wav = os.path.join(self.dir(job_id), "audio.wav")
        try:
            if info.get("has_audio") and (signals is None or transcript is None):
                self.update(job_id, stage="analyze", progress=0.01, message="Extracting audio…")
                media.extract_audio(src, wav)
            if signals is None:
                loud = (analyze.loudness_per_second(wav, info["duration"]) if info.get("has_audio")
                        else np.zeros(1, dtype=np.float32))
                self.update(job_id, stage="analyze", progress=0.04, message="Scanning video for action…")
                motion = analyze.motion_per_second(src, info["duration"])
                analyze.save_signals(sig_path, loud, motion)
                signals = (loud, motion)
            if transcript is None:
                self.update(job_id, stage="transcribe", progress=0.1)
                transcript = transcribe.transcribe(wav, opts["model"], opts["language"] or None,
                                                   self.models_dir, info["duration"],
                                                   self._progress(job_id, 0.1, 0.6),
                                                   devanagari_for_urdu=self._wants_roman(opts))
                with open(tr_path, "w", encoding="utf-8") as f:
                    json.dump(transcript, f, ensure_ascii=False)
        finally:
            if os.path.exists(wav):
                os.remove(wav)
        return signals[0], signals[1], transcript

    def _generate(self, job_id: str, opts: dict) -> None:
        media.require_tools()
        job = self.get(job_id)
        src, info = job["source_path"], job["info"]
        if not src or not os.path.isfile(src):
            raise RuntimeError("Source video is missing - load it again.")
        jdir = self.dir(job_id)
        self.update(job_id, status="processing", stage="analyze", progress=0.0, message="Analysing…")

        loud, motion, tr = self._analyse(job_id, src, info, opts)
        words = tr.get("words", [])
        caption_font = None
        if self._wants_roman(opts) and roman.has_devanagari(words):
            words = roman.romanize_words(words)  # Roman Urdu for captions, titles and scoring
        elif roman.has_arabic_script(words):
            caption_font = URDU_FONT

        self.update(job_id, stage="detect", progress=0.6, message="Finding viral moments…")
        moments = highlights.find_highlights(info["duration"], loud, motion, words,
                                             opts["num_clips"], opts["clip_length"])
        if not moments:
            raise RuntimeError("No usable moments found in this video.")

        clips_dir = os.path.join(jdir, "clips")
        self.update(job_id, clips=[])
        shutil.rmtree(clips_dir, ignore_errors=True)
        os.makedirs(clips_dir, exist_ok=True)
        version = int(job.get("version", 0)) + 1
        cap = opts["captions"]
        crop = info.get("crop")
        src_w, src_h = (crop["w"], crop["h"]) if crop else (info["width"], info["height"])
        _, out_w, out_h, anchor = render.build_filter(opts["layout"], src_w, src_h, opts)

        clips = []
        span = 0.4 / len(moments)
        for i, m in enumerate(moments, 1):
            base = 0.6 + span * (i - 1)
            self.update(job_id, stage="render", progress=round(base, 4),
                        message=f"Rendering clip {i} of {len(moments)}…")
            name = f"clip_{i:02d}"
            ass_path = None
            if cap["enabled"] and words:
                ass_path = os.path.join(clips_dir, f"{name}.ass")
                with open(ass_path, "w", encoding="utf-8") as f:
                    f.write(captions.build_ass(
                        words, m["start"], m["end"], out_w, out_h, cap["style"], cap["position"],
                        cap["words"], cap["uppercase"], cap["highlight"], cap["size"],
                        anchor_y=anchor if opts["layout"] == "split" else None, font=caption_font,
                    ))
            out = os.path.join(clips_dir, f"{name}.mp4")
            render.render_clip(src, m["start"], m["end"], out, opts["layout"], src_w, src_h,
                               opts, ass_path, info.get("has_audio", True), crop, FONTS_DIR)
            media.extract_frame(out, min(1.0, (m["end"] - m["start"]) / 2), os.path.join(clips_dir, f"{name}.jpg"), 360)
            q = f"?v={version}"
            clips.append({
                **m,
                "title": _title(m["text"], i),
                "duration": round(m["end"] - m["start"], 2),
                "url": f"/files/{job_id}/clips/{name}.mp4{q}",
                "thumb": f"/files/{job_id}/clips/{name}.jpg{q}",
                "width": out_w, "height": out_h,
            })
            self.update(job_id, clips=clips)

        self.update(job_id, persist=True, status="done", stage="done", progress=1.0,
                    message=f"{len(clips)} clip{'s' if len(clips) != 1 else ''} ready",
                    clips=clips, version=version, language=tr.get("language", ""))


def _title(text: str, idx: int) -> str:
    text = (text or "").strip()
    if not text:
        return f"Moment {idx}"
    first = re.split(r"(?<=[.!?؟।])\s", text, maxsplit=1)[0]
    return first if len(first) <= 70 else first[:67].rsplit(" ", 1)[0] + "…"
