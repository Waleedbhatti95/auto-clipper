"""Animated caption generation (ASS subtitles rendered by FFmpeg/libass).

Styles are defined for a 1080x1920 canvas and scaled to the real output size.
Every style supports an "active word" highlight that follows the speaker.
"""
from __future__ import annotations

from typing import Any, Optional

# animation: "pop" (active word pops + colour), "karaoke" (smooth fill),
#            "word" (one word at a time), "fade" (whole phrase fades in), "highlight" (colour only)
STYLES: dict[str, dict[str, Any]] = {
    "bold": {
        "label": "Bold Pop", "font": "Arial Black", "size": 92, "color": "#FFFFFF",
        "highlight": "#FFE500", "outline": "#000000", "outline_w": 7, "shadow": 3,
        "box": False, "upper": True, "words": 3, "animation": "pop",
    },
    "karaoke": {
        "label": "Karaoke", "font": "Arial Black", "size": 88, "color": "#FFFFFF",
        "highlight": "#2BFF6E", "outline": "#000000", "outline_w": 6, "shadow": 2,
        "box": False, "upper": True, "words": 4, "animation": "karaoke",
    },
    "impact": {
        "label": "One Word", "font": "Impact", "size": 130, "color": "#FFFFFF",
        "highlight": "#FFE500", "outline": "#000000", "outline_w": 8, "shadow": 0,
        "box": False, "upper": True, "words": 1, "animation": "word",
    },
    "boxed": {
        "label": "Boxed", "font": "Arial", "size": 74, "color": "#FFFFFF",
        "highlight": "#FFD400", "outline": "#000000", "outline_w": 14, "shadow": 0,
        "box": True, "upper": False, "words": 4, "animation": "highlight",
    },
    "neon": {
        "label": "Neon", "font": "Arial Black", "size": 86, "color": "#7DF9FF",
        "highlight": "#FF4FD8", "outline": "#00B3FF", "outline_w": 4, "shadow": 0,
        "box": False, "upper": True, "words": 3, "animation": "pop", "glow": True,
    },
    "minimal": {
        "label": "Minimal", "font": "Segoe UI Semibold", "size": 70, "color": "#FFFFFF",
        "highlight": "#FFFFFF", "outline": "#000000", "outline_w": 2, "shadow": 4,
        "box": False, "upper": False, "words": 5, "animation": "fade",
    },
}

SIZE_SCALE = {"s": 0.8, "m": 1.0, "l": 1.22}


def ass_color(hex_color: str, alpha: int = 0) -> str:
    """'#RRGGBB' -> '&HAABBGGRR' (alpha 0 = opaque)."""
    h = (hex_color or "#FFFFFF").lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    h = (h + "FFFFFF")[:6]
    r, g, b = h[0:2], h[2:4], h[4:6]
    return f"&H{alpha:02X}{b}{g}{r}".upper()


def _ts(t: float) -> str:
    t = max(0.0, t)
    cs = int(round(t * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _clean(text: str) -> str:
    return text.replace("\\", "").replace("{", "(").replace("}", ")").replace("\n", " ").strip()


def chunk_words(words: list[dict], per_chunk: int, max_gap: float = 0.7) -> list[list[dict]]:
    """Split words into on-screen phrases, breaking on pauses and sentence ends."""
    chunks: list[list[dict]] = []
    cur: list[dict] = []
    for i, w in enumerate(words):
        if cur and (len(cur) >= per_chunk or w["start"] - cur[-1]["end"] > max_gap):
            chunks.append(cur)
            cur = []
        cur.append(w)
        if w["word"].rstrip().endswith((".", "?", "!", "؟", "।")) and per_chunk > 1:
            chunks.append(cur)
            cur = []
    if cur:
        chunks.append(cur)
    return chunks


def build_ass(
    words: list[dict],
    clip_start: float,
    clip_end: float,
    width: int,
    height: int,
    style_key: str = "bold",
    position: str = "auto",
    words_per_line: Optional[int] = None,
    uppercase: Optional[bool] = None,
    highlight: Optional[str] = None,
    size: str = "m",
    anchor_y: Optional[int] = None,
    font: Optional[str] = None,
) -> str:
    """Return the full text of an .ass file for the words inside [clip_start, clip_end]."""
    st = dict(STYLES.get(style_key, STYLES["bold"]))
    if highlight:
        st["highlight"] = highlight
    if font:
        # ASS sizes text by the font's line height. Nastaliq's line is ~3.3 em (Latin
        # fonts ~1.4 em), so it needs ~2.2x the size to look as big on screen.
        st["font"], st["size"] = font, int(st["size"] * 2.2)
    upper = st["upper"] if uppercase is None else uppercase
    per = int(words_per_line or st["words"])
    if st["animation"] == "word":
        per = 1

    # Scale relative to a 1080x1920 portrait canvas; landscape gets a slight boost.
    scale = (height / 1920.0) * (1.25 if width > height else 1.0) * SIZE_SCALE.get(size, 1.0)
    fs = max(18, int(st["size"] * scale))
    outline_w = max(1, round(st["outline_w"] * scale, 1))
    shadow = round(st["shadow"] * scale, 1)
    margin_lr = int(width * 0.07)

    if position == "auto":
        position = "anchor" if anchor_y is not None else "bottom"
    if position == "top":
        align, margin_v = 8, int(height * 0.12)
    elif position == "middle":
        align, margin_v = 5, 0
    elif position == "anchor":
        align, margin_v = 5, 0
    else:  # bottom: lifted above the TikTok / Shorts UI in portrait
        align, margin_v = 2, int(height * (0.22 if height > width else 0.08))
    pos_tag = f"\\pos({width // 2},{anchor_y})" if position == "anchor" and anchor_y is not None else ""

    primary = ass_color(st["color"])
    hl = ass_color(st["highlight"])
    outline = ass_color(st["outline"])  # box style: outline colour = box colour (opaque, so word boxes merge cleanly)
    border_style = 3 if st["box"] else 1
    back = ass_color("#000000", 0x60) if st["box"] else ass_color("#000000", 0x80)
    secondary = primary
    if st["animation"] == "karaoke":
        primary, secondary = hl, ass_color(st["color"])  # \kf fills from secondary to primary

    header = (
        "[Script Info]\nScriptType: v4.00+\n"
        f"PlayResX: {width}\nPlayResY: {height}\nWrapStyle: 0\nScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, "
        "Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Cap,{st['font']},{fs},{primary},{secondary},{outline},{back},-1,0,0,0,100,100,0,0,"
        f"{border_style},{outline_w},{shadow},{align},{margin_lr},{margin_lr},{margin_v},1\n\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )

    clip_words = [
        {"start": max(0.0, w["start"] - clip_start), "end": min(clip_end, w["end"]) - clip_start,
         "word": _clean(w["word"].upper() if upper else w["word"])}
        for w in words
        if w["end"] > clip_start and w["start"] < clip_end and _clean(w["word"])
    ]
    clip_len = clip_end - clip_start
    chunks = chunk_words(clip_words, per)
    glow = "\\blur3" if st.get("glow") else ""
    lines: list[str] = []

    for ci, chunk in enumerate(chunks):
        c_start = chunk[0]["start"]
        nxt = chunks[ci + 1][0]["start"] if ci + 1 < len(chunks) else clip_len
        # Hold the phrase until the next one if the pause is short (avoids flicker).
        c_end = nxt if nxt - chunk[-1]["end"] < 0.6 else chunk[-1]["end"] + 0.25
        c_end = min(c_end, clip_len)
        if c_end <= c_start:
            continue
        base = "{" + pos_tag + glow + "}"
        anim = st["animation"]

        if anim == "karaoke":
            parts = []
            for wi, w in enumerate(chunk):
                w_end = chunk[wi + 1]["start"] if wi + 1 < len(chunk) else w["end"]
                dur_cs = max(1, int(round((w_end - w["start"]) * 100)))
                if wi == 0 and w["start"] > c_start:
                    parts.append(f"{{\\k{int(round((w['start'] - c_start) * 100))}}}")
                parts.append(f"{{\\kf{dur_cs}}}{w['word']} ")
            lines.append(f"Dialogue: 0,{_ts(c_start)},{_ts(c_end)},Cap,,0,0,0,,{base}{''.join(parts).strip()}")
            continue

        if anim == "fade":
            text = " ".join(w["word"] for w in chunk)
            lines.append(f"Dialogue: 0,{_ts(c_start)},{_ts(c_end)},Cap,,0,0,0,,{{{pos_tag}{glow}\\fad(120,80)}}{text}")
            continue

        if anim == "word":
            w = chunk[0]
            pop = "\\fscx70\\fscy70\\t(0,90,\\fscx108\\fscy108)\\t(90,160,\\fscx100\\fscy100)"
            lines.append(f"Dialogue: 0,{_ts(c_start)},{_ts(c_end)},Cap,,0,0,0,,"
                         f"{{{pos_tag}{glow}{pop}\\c{hl}}}{w['word']}")
            continue

        # "pop" and "highlight": one event per word, the active word coloured.
        for wi, w in enumerate(chunk):
            w_start = c_start if wi == 0 else w["start"]
            w_end = chunk[wi + 1]["start"] if wi + 1 < len(chunk) else c_end
            if w_end <= w_start:
                continue
            words_txt = []
            for wj, other in enumerate(chunk):
                if wj == wi:
                    if anim == "pop":
                        words_txt.append(
                            f"{{\\c{hl}\\fscx112\\fscy112}}{other['word']}{{\\c{primary}\\fscx100\\fscy100}}")
                    else:
                        words_txt.append(f"{{\\c{hl}}}{other['word']}{{\\c{primary}}}")
                else:
                    words_txt.append(other["word"])
            intro = ""
            if wi == 0 and anim == "pop":
                intro = "\\fscx85\\fscy85\\t(0,100,\\fscx100\\fscy100)"
            lines.append(f"Dialogue: 0,{_ts(w_start)},{_ts(w_end)},Cap,,0,0,0,,"
                         f"{{{pos_tag}{glow}{intro}}}{' '.join(words_txt)}")

    return header + "\n".join(lines) + "\n"


def style_catalog() -> list[dict]:
    return [{"key": k, "glow": False, **v} for k, v in STYLES.items()]
