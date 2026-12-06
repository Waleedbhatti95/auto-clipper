"""Viral-moment detection.

Each second of the video gets a score from five signals:

* **loudness**   - how loud this second is compared with the rest of the video
* **spike**      - sudden jump above the local (30 s) background level: shouts, laughs, explosions
* **hype**       - reaction words in the transcript ("no way", "let's go", "bhai", ...) and exclamations
* **speech**     - how dense the talking is (silence rarely goes viral)
* **motion**     - visual change between key-frames (fights, cuts, chaos)

Clip windows are then built from sentence boundaries of the transcript so clips
start and end on complete thoughts, scored (average + peak + strong opening hook)
and picked greedily without overlap.
"""
from __future__ import annotations

import math
import re
from typing import Any

import numpy as np

STRONG = {
    "omg", "insane", "crazy", "unbelievable", "wtf", "clutch", "holy", "bruh", "lmao", "lol",
    "haha", "hahaha", "hahahaha", "wow", "damn", "shit", "fuck", "fucking", "scream", "dead",
    "goated", "cooked", "legendary", "impossible", "massive", "huge", "jackpot", "rage",
    "bhai", "yaar", "arey", "arre", "oye", "wah", "kamaal", "zabardast", "mashallah", "uff",
    "یار", "بھائی", "واہ", "اوئے", "यार", "भाई", "वाह", "अरे",
}
MEDIUM = {
    "what", "wait", "no", "yes", "bro", "dude", "why", "how", "kill", "killed", "win", "won",
    "lost", "lose", "run", "help", "stop", "look", "never", "best", "worst", "secret", "money",
    "literally", "actually", "seriously", "really", "kya", "bas", "chalo", "kaise", "kyun",
    "کیا", "کیوں", "क्या", "क्यों",
}
PHRASES = [
    "oh my god", "no way", "let's go", "lets go", "oh no", "what the", "are you kidding",
    "i can't believe", "look at this", "watch this", "did you see", "no no no", "yes yes",
    "what is this", "how did", "oh my", "ya allah", "kya baat", "kya hai",
]

W_LOUD, W_SPIKE, W_HYPE, W_SPEECH, W_MOTION = 0.25, 0.25, 0.20, 0.15, 0.15

_word_re = re.compile(r"[^\w']+", re.UNICODE)


def _norm_token(token: str) -> str:
    return _word_re.sub("", token.lower())


def _rank(x: np.ndarray) -> np.ndarray:
    """Percentile rank in [0, 1] (ties share the same rank); constant arrays map to 0."""
    if x.size == 0 or float(np.ptp(x)) == 0.0:
        return np.zeros(x.shape, dtype=np.float32)
    xs = np.sort(x)
    lo = np.searchsorted(xs, x, side="left")
    hi = np.searchsorted(xs, x, side="right") - 1
    return ((lo + hi) / 2.0 / max(1, x.size - 1)).astype(np.float32)


def _moving(x: np.ndarray, k: int, fn=np.median) -> np.ndarray:
    if x.size == 0:
        return x
    pad = k // 2
    xp = np.pad(x, pad, mode="edge")
    return np.array([fn(xp[i:i + k]) for i in range(x.size)], dtype=np.float32)


def _smooth(x: np.ndarray, k: int = 3) -> np.ndarray:
    if x.size < k:
        return x.astype(np.float32)
    return np.convolve(x, np.ones(k, dtype=np.float32) / k, mode="same")


def per_second_features(n: int, loudness: np.ndarray, motion: np.ndarray, words: list[dict]) -> dict[str, np.ndarray]:
    loud = np.resize(loudness.astype(np.float32), n) if loudness.size else np.zeros(n, np.float32)
    mot = np.resize(motion.astype(np.float32), n) if motion.size else np.zeros(n, np.float32)

    loud_rank = _rank(loud)
    background = _moving(loud, 31)
    spike_raw = np.clip(loud - background, 0, None)
    p95 = float(np.percentile(spike_raw, 95)) if spike_raw.size else 0.0
    spike = np.clip(spike_raw / p95, 0, 1) if p95 > 0 else np.zeros(n, np.float32)

    speech = np.zeros(n, np.float32)
    hype = np.zeros(n, np.float32)
    tokens = [_norm_token(w["word"]) for w in words]
    for i, w in enumerate(words):
        s = int(w["start"])
        if not 0 <= s < n:
            continue
        speech[s] += 1
        t = tokens[i]
        if t in STRONG:
            hype[s] += 1.0
        elif t in MEDIUM:
            hype[s] += 0.4
        if "!" in w["word"]:
            hype[s] += 0.6
        if "?" in w["word"]:
            hype[s] += 0.2
        for phrase in PHRASES:
            parts = phrase.split()
            if tokens[i:i + len(parts)] == [_norm_token(p) for p in parts]:
                hype[s] += 1.2
    hype = np.clip(_smooth(hype, 3) / 1.5, 0, 1)
    speech_rank = _rank(_smooth(speech, 3))
    motion_rank = _rank(mot) if float(np.ptp(mot)) > 0 else np.zeros(n, np.float32)

    return {"loud": loud_rank, "spike": spike, "hype": hype, "speech": speech_rank, "motion": motion_rank}


def combine(features: dict[str, np.ndarray], has_speech: bool, has_motion: bool) -> np.ndarray:
    weights = {"loud": W_LOUD, "spike": W_SPIKE, "hype": W_HYPE, "speech": W_SPEECH, "motion": W_MOTION}
    if not has_speech:
        weights["hype"] = weights["speech"] = 0.0
    if not has_motion:
        weights["motion"] = 0.0
    total = sum(weights.values()) or 1.0
    score = sum(features[k] * (w / total) for k, w in weights.items())
    return np.asarray(score, dtype=np.float32)


def sentence_units(words: list[dict], max_gap: float = 0.9) -> list[tuple[float, float, int, int]]:
    """Group words into sentences/phrases: (start, end, first_word_idx, last_word_idx)."""
    units = []
    if not words:
        return units
    first = 0
    for i, w in enumerate(words):
        last_word = i == len(words) - 1
        ends_sentence = w["word"].rstrip().endswith((".", "?", "!", "。", "؟", "।"))
        gap = (words[i + 1]["start"] - w["end"]) if not last_word else 0
        if last_word or ends_sentence or gap > max_gap or (w["end"] - words[first]["start"]) > 12:
            units.append((words[first]["start"], w["end"], first, i))
            first = i + 1
    return units


def _window_value(score: np.ndarray, a: float, b: float) -> float:
    ia, ib = int(a), max(int(a) + 1, int(math.ceil(b)))
    seg = score[ia:ib]
    if seg.size == 0:
        return 0.0
    peak = float(np.max(_smooth(seg, 3))) if seg.size >= 3 else float(np.max(seg))
    hook = float(np.mean(seg[:3]))
    return 0.5 * float(np.mean(seg)) + 0.3 * peak + 0.2 * hook


def find_highlights(
    duration: float,
    loudness: np.ndarray,
    motion: np.ndarray,
    words: list[dict],
    num_clips: int = 3,
    target_len: float = 30.0,
) -> list[dict[str, Any]]:
    n = max(1, math.ceil(duration))
    target_len = float(min(target_len, duration))
    min_len = max(5.0, target_len * 0.65)
    max_len = target_len * 1.35

    feats = per_second_features(n, loudness, motion, words)
    has_speech = len(words) >= 10
    has_motion = bool(motion.size and float(np.ptp(motion)) > 0)
    score = combine(feats, has_speech, has_motion)

    candidates: list[tuple[float, float, float]] = []  # (value, start, end)
    units = sentence_units(words)
    for i, (u_start, _, _, _) in enumerate(units):
        best = None
        for j in range(i, len(units)):
            length = units[j][1] - u_start
            if length > max_len:
                break
            if length >= min_len and (best is None or abs(length - target_len) < abs(best - target_len)):
                best = length
                end = units[j][1]
        if best is not None:
            a = max(0.0, u_start - 0.25)
            b = min(duration, end + 0.45)
            candidates.append((_window_value(score, a, b) + 0.02, a, b))  # small bonus for clean cuts

    # Fixed-length windows catch action without speech (and videos with no talking at all).
    step = 2.0 if duration < 3600 else 5.0
    t = 0.0
    while t + min_len <= duration:
        a, b = t, min(duration, t + target_len)
        a, b = _snap_to_words(a, b, words, duration)
        candidates.append((_window_value(score, a, b), a, b))
        t += step
    if not candidates:
        candidates.append((_window_value(score, 0, duration), 0.0, duration))

    candidates.sort(key=lambda c: c[0], reverse=True)
    picked: list[tuple[float, float, float]] = []
    for value, a, b in candidates:
        if len(picked) >= num_clips:
            break
        if all(b <= pa - 1.0 or a >= pb + 1.0 for _, pa, pb in picked):
            picked.append((value, a, b))

    values = np.array([c[0] for c in candidates], dtype=np.float32)
    med, top = float(np.median(values)), float(values.max())
    results = []
    for rank, (value, a, b) in enumerate(picked, 1):
        virality = 99 if top <= med else int(round(50 + 49 * (value - med) / (top - med)))
        results.append({
            "rank": rank,
            "start": round(a, 2),
            "end": round(b, 2),
            "score": max(1, min(99, virality)),
            "reasons": _reasons(feats, a, b, has_speech, has_motion),
            "text": _text_between(words, a, b),
        })
    return results


def _snap_to_words(a: float, b: float, words: list[dict], duration: float) -> tuple[float, float]:
    """Move window edges out of the middle of a word (single pass, no chaining)."""
    na, nb = a, b
    for w in words:
        if w["start"] < a < w["end"]:
            na = max(0.0, w["start"] - 0.1)
        if w["start"] < b < w["end"]:
            nb = min(duration, w["end"] + 0.2)
        if w["start"] > b:
            break
    return na, nb


def _text_between(words: list[dict], a: float, b: float) -> str:
    return " ".join(w["word"] for w in words if w["start"] >= a and w["end"] <= b + 0.05).strip()


def _reasons(feats: dict[str, np.ndarray], a: float, b: float, has_speech: bool, has_motion: bool) -> list[str]:
    ia, ib = int(a), max(int(a) + 1, int(math.ceil(b)))
    labels = {
        "spike": "Loud reaction",
        "hype": "Hype words",
        "motion": "Fast action",
        "speech": "Non-stop talk",
        "loud": "High energy",
    }
    lifts = []
    for key, label in labels.items():
        if key in ("hype", "speech") and not has_speech:
            continue
        if key == "motion" and not has_motion:
            continue
        arr = feats[key]
        overall = float(np.mean(arr)) + 1e-6
        inside = float(np.mean(arr[ia:ib])) if ib > ia else 0.0
        lifts.append((inside / overall, label))
    lifts.sort(reverse=True)
    return [label for lift, label in lifts[:2] if lift > 1.15] or ["Steady moment"]
