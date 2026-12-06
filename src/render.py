"""Clip rendering with FFmpeg: layouts (original / vertical crop / blur fit / split screen) + captions."""
from __future__ import annotations

import os
from typing import Optional

from src.media import run

PORTRAIT = (1080, 1920)


def _even(v: float) -> int:
    return max(2, int(round(v / 2.0)) * 2)


def output_size(layout: str, src_w: int, src_h: int) -> tuple[int, int]:
    if layout == "original":
        if src_h > 1080:
            return _even(src_w * 1080 / src_h), 1080
        return _even(src_w), _even(src_h)
    return PORTRAIT


def split_heights(split_ratio: float) -> tuple[int, int]:
    top = _even(PORTRAIT[1] * min(0.6, max(0.25, split_ratio)))
    return top, PORTRAIT[1] - top


def _fit_box(box: dict, src_w: int, src_h: int, aspect: float) -> tuple[int, int, int, int]:
    """Grow/shrink a normalized box so it has ``aspect`` (w/h), stays centred and inside the frame."""
    cx = (box.get("x", 0) + box.get("w", 0.3) / 2) * src_w
    cy = (box.get("y", 0) + box.get("h", 0.3) / 2) * src_h
    w = max(16.0, box.get("w", 0.3) * src_w)
    h = max(16.0, box.get("h", 0.3) * src_h)
    # Cover the selected area: expand the short side to reach the target aspect.
    if w / h > aspect:
        h = w / aspect
    else:
        w = h * aspect
    if w > src_w:
        w, h = src_w, src_w / aspect
    if h > src_h:
        h, w = src_h, src_h * aspect
    wi = min(int(w) // 2 * 2, src_w // 2 * 2)
    hi = min(int(h) // 2 * 2, src_h // 2 * 2)
    x = int(min(max(0.0, cx - wi / 2), src_w - wi))
    y = int(min(max(0.0, cy - hi / 2), src_h - hi))
    return wi, hi, x, y


def _crop_column(src_w: int, src_h: int, aspect: float, focus_x: float) -> str:
    """Full-height crop of the given aspect, horizontally positioned by focus_x (0..1)."""
    cw = min(src_w, src_h * aspect)
    ch = cw / aspect
    x = (src_w - cw) * min(1.0, max(0.0, focus_x))
    y = (src_h - ch) / 2
    return f"crop={int(cw) // 2 * 2}:{int(ch) // 2 * 2}:{int(x)}:{int(y)}"


def build_filter(layout: str, src_w: int, src_h: int, opts: dict) -> tuple[str, int, int, Optional[int]]:
    """Return (filter_complex ending in [v], out_w, out_h, caption_anchor_y)."""
    out_w, out_h = output_size(layout, src_w, src_h)
    focus = float(opts.get("focus_x", 0.5))
    anchor = None

    if layout == "original":
        f = f"[0:v]scale={out_w}:{out_h}:flags=lanczos,setsar=1[v]"
    elif layout == "crop":
        f = f"[0:v]{_crop_column(src_w, src_h, out_w / out_h, focus)},scale={out_w}:{out_h}:flags=lanczos,setsar=1[v]"
    elif layout == "blur":
        f = (
            f"[0:v]split=2[bgsrc][fgsrc];"
            f"[bgsrc]scale=270:480:force_original_aspect_ratio=increase,crop=270:480,boxblur=12:2,"
            f"scale={out_w}:{out_h},eq=brightness=-0.08[bg];"
            f"[fgsrc]scale={out_w}:-2:flags=lanczos[fg];"
            f"[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1[v]"
        )
    elif layout == "split":
        top_h, bot_h = split_heights(float(opts.get("split_ratio", 0.4)))
        cam = opts.get("cam_box") or {"x": 0.0, "y": 0.0, "w": 0.3, "h": 0.3}
        cw, ch, cx, cy = _fit_box(cam, src_w, src_h, out_w / top_h)
        cam_first = opts.get("cam_position", "top") != "bottom"
        f = (
            f"[0:v]split=2[camsrc][gamesrc];"
            f"[camsrc]crop={cw}:{ch}:{cx}:{cy},scale={out_w}:{top_h}:flags=lanczos,setsar=1[cam];"
            f"[gamesrc]{_crop_column(src_w, src_h, out_w / bot_h, focus)},"
            f"scale={out_w}:{bot_h}:flags=lanczos,setsar=1[game];"
            + ("[cam][game]vstack=inputs=2[v]" if cam_first else "[game][cam]vstack=inputs=2[v]")
        )
        anchor = top_h if cam_first else bot_h
    else:
        raise ValueError(f"Unknown layout: {layout}")
    return f, out_w, out_h, anchor


def render_clip(
    src: str,
    start: float,
    end: float,
    out_path: str,
    layout: str,
    src_w: int,
    src_h: int,
    opts: dict,
    ass_path: Optional[str] = None,
    has_audio: bool = True,
    crop: Optional[dict] = None,
    fonts_dir: Optional[str] = None,
) -> str:
    out_dir = os.path.dirname(os.path.abspath(out_path))
    os.makedirs(out_dir, exist_ok=True)
    graph, _, _, _ = build_filter(layout, src_w, src_h, opts)
    if crop:  # remove black bars first; src_w/src_h are already the cropped size
        graph = graph.replace("[0:v]", f"[0:v]crop={crop['w']}:{crop['h']}:{crop['x']}:{crop['y']},", 1)
    if ass_path:
        # Run FFmpeg inside the clip folder and reference the .ass by bare name:
        # avoids escaping Windows drive letters ("C:") inside the filter string.
        ass_name = os.path.basename(ass_path)
        ass_opt = f"ass={ass_name}"
        if fonts_dir and os.path.isdir(fonts_dir):
            try:  # relative path, again to keep "C:" out of the filter string
                ass_opt += ":fontsdir=" + os.path.relpath(fonts_dir, out_dir).replace("\\", "/")
            except ValueError:  # different drive
                pass
        graph = graph[: -len("[v]")] + f",{ass_opt}[v]"

    cmd = [
        "ffmpeg", "-y", "-loglevel", "error",
        "-ss", f"{start:.3f}", "-t", f"{end - start:.3f}", "-i", os.path.abspath(src),
        "-filter_complex", graph, "-map", "[v]",
    ]
    if has_audio:
        cmd += ["-map", "0:a:0", "-c:a", "aac", "-b:a", "160k", "-ar", "48000"]
    cmd += [
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
        "-fpsmax", "60", "-movflags", "+faststart",
        os.path.basename(out_path),
    ]
    run(cmd, cwd=out_dir)
    return os.path.abspath(out_path)
