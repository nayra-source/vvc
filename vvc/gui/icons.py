"""Pillow-drawn high-DPI vector icon set and brand emblem asset loaders."""
from __future__ import annotations

import math
import sys
from typing import Any

import customtkinter as ctk
from PIL import Image, ImageDraw, ImageTk

from vvc.gui.theme import T
from vvc.platform_utils import asset_path

_PIL_CACHE: dict[tuple[str, int, str], Image.Image] = {}
_BRAND_CACHE: dict[int, Image.Image] = {}


def clear_icon_cache() -> None:
    """Clear cached PIL icon and brand logo surfaces."""
    _PIL_CACHE.clear()
    _BRAND_CACHE.clear()


def _hex_to_rgba(hex_color: str, alpha: int = 255) -> tuple[int, int, int, int]:
    clean = hex_color.lstrip("#")
    if len(clean) == 3:
        clean = "".join(c * 2 for c in clean)
    r = int(clean[0:2], 16)
    g = int(clean[2:4], 16)
    b = int(clean[4:6], 16)
    return (r, g, b, alpha)


def _draw_icon(draw: ImageDraw.ImageDraw, name: str, s: float, col: tuple[int, int, int, int]) -> None:
    stroke_sm = max(1, int(round(s * 0.07)))
    stroke_md = max(1, int(round(s * 0.09)))
    stroke_lg = max(1, int(round(s * 0.12)))
    pad = s * 0.12

    if name == "folder":
        tab_w = s * 0.45
        tab_h = s * 0.28
        draw.rounded_rectangle([pad, pad * 1.5, pad + tab_w, pad * 1.5 + tab_h], radius=int(s * 0.05), fill=col)
        draw.rounded_rectangle([pad, pad * 2.2, s - pad, s - pad * 1.2], radius=int(s * 0.08), outline=col, width=stroke_md)

    elif name == "video":
        body_r = s * 0.65
        body_h = s * 0.50
        top_y = (s - body_h) / 2
        draw.rounded_rectangle([pad, top_y, pad + body_r, top_y + body_h], radius=int(s * 0.08), outline=col, width=stroke_md)
        lens_x0 = pad + body_r
        lens_y0 = top_y + body_h * 0.22
        lens_x1 = s - pad * 0.8
        lens_y1 = top_y + body_h * 0.78
        draw.polygon([(lens_x0, top_y + body_h * 0.35), (lens_x1, lens_y0), (lens_x1, lens_y1), (lens_x0, top_y + body_h * 0.65)], fill=col)

    elif name == "play":
        cx, cy = s * 0.53, s * 0.5
        r = s * 0.35
        p1 = (cx + r * math.cos(0), cy + r * math.sin(0))
        p2 = (cx + r * math.cos(2.094), cy + r * math.sin(2.094))
        p3 = (cx + r * math.cos(4.188), cy + r * math.sin(4.188))
        draw.polygon([p1, p2, p3], fill=col)

    elif name == "pause":
        bar_w = s * 0.16
        bar_h = s * 0.56
        y0 = (s - bar_h) / 2
        y1 = y0 + bar_h
        draw.rounded_rectangle([s * 0.28, y0, s * 0.28 + bar_w, y1], radius=int(s * 0.04), fill=col)
        draw.rounded_rectangle([s * 0.72 - bar_w, y0, s * 0.72, y1], radius=int(s * 0.04), fill=col)

    elif name == "step_back":
        bar_w = s * 0.10
        draw.rounded_rectangle([pad, s * 0.24, pad + bar_w, s * 0.76], radius=int(s * 0.03), fill=col)
        draw.polygon([(pad + bar_w + s * 0.04, s * 0.5), (s - pad, s * 0.24), (s - pad, s * 0.76)], fill=col)

    elif name == "step_fwd":
        bar_w = s * 0.10
        draw.polygon([(pad, s * 0.24), (s - pad - bar_w - s * 0.04, s * 0.5), (pad, s * 0.76)], fill=col)
        draw.rounded_rectangle([s - pad - bar_w, s * 0.24, s - pad, s * 0.76], radius=int(s * 0.03), fill=col)

    elif name == "scissors":
        r_loop = s * 0.14
        draw.ellipse([s * 0.2 - r_loop, s * 0.7 - r_loop, s * 0.2 + r_loop, s * 0.7 + r_loop], outline=col, width=stroke_sm)
        draw.ellipse([s * 0.2 - r_loop, s * 0.3 - r_loop, s * 0.2 + r_loop, s * 0.3 + r_loop], outline=col, width=stroke_sm)
        draw.line([(s * 0.3, s * 0.65), (s * 0.82, s * 0.22)], fill=col, width=stroke_md)
        draw.line([(s * 0.3, s * 0.35), (s * 0.82, s * 0.78)], fill=col, width=stroke_md)

    elif name == "wand":
        draw.line([(s * 0.22, s * 0.78), (s * 0.68, s * 0.32)], fill=col, width=stroke_lg)
        for sx, sy in [(s * 0.78, s * 0.24), (s * 0.52, s * 0.18), (s * 0.82, s * 0.45)]:
            draw.line([(sx - s * 0.08, sy), (sx + s * 0.08, sy)], fill=col, width=stroke_sm)
            draw.line([(sx, sy - s * 0.08), (sx, sy + s * 0.08)], fill=col, width=stroke_sm)

    elif name == "export":
        draw.rounded_rectangle([pad, s * 0.44, s - pad, s - pad], radius=int(s * 0.06), outline=col, width=stroke_md)
        draw.line([(s * 0.5, s * 0.62), (s * 0.5, s * 0.16)], fill=col, width=stroke_md)
        draw.line([(s * 0.5, s * 0.16), (s * 0.30, s * 0.34)], fill=col, width=stroke_md)
        draw.line([(s * 0.5, s * 0.16), (s * 0.70, s * 0.34)], fill=col, width=stroke_md)

    elif name == "download":
        draw.rounded_rectangle([pad, s * 0.54, s - pad, s - pad], radius=int(s * 0.06), outline=col, width=stroke_md)
        draw.line([(s * 0.5, s * 0.16), (s * 0.5, s * 0.62)], fill=col, width=stroke_md)
        draw.line([(s * 0.5, s * 0.62), (s * 0.30, s * 0.44)], fill=col, width=stroke_md)
        draw.line([(s * 0.5, s * 0.62), (s * 0.70, s * 0.44)], fill=col, width=stroke_md)

    elif name == "minus":
        draw.line([(s * 0.24, s * 0.50), (s * 0.76, s * 0.50)], fill=col, width=stroke_lg, joint="curve")

    elif name == "plus":
        draw.line([(s * 0.24, s * 0.50), (s * 0.76, s * 0.50)], fill=col, width=stroke_lg)
        draw.line([(s * 0.50, s * 0.24), (s * 0.50, s * 0.76)], fill=col, width=stroke_lg)

    elif name == "check":
        pts = [(s * 0.20, s * 0.52), (s * 0.42, s * 0.74), (s * 0.82, s * 0.28)]
        draw.line(pts, fill=col, width=stroke_lg, joint="curve")

    elif name == "cross":
        draw.line([(s * 0.25, s * 0.25), (s * 0.75, s * 0.75)], fill=col, width=stroke_lg)
        draw.line([(s * 0.75, s * 0.25), (s * 0.25, s * 0.75)], fill=col, width=stroke_lg)

    elif name == "warning":
        draw.polygon([(s * 0.5, pad), (s - pad, s - pad), (pad, s - pad)], outline=col, fill=None)
        draw.line([(s * 0.5, pad), (s - pad, s - pad)], fill=col, width=stroke_md)
        draw.line([(s - pad, s - pad), (pad, s - pad)], fill=col, width=stroke_md)
        draw.line([(pad, s - pad), (s * 0.5, pad)], fill=col, width=stroke_md)
        draw.line([(s * 0.5, s * 0.42), (s * 0.5, s * 0.66)], fill=col, width=stroke_md)
        draw.ellipse([s * 0.46, s * 0.74, s * 0.54, s * 0.82], fill=col)

    elif name == "info":
        draw.ellipse([pad, pad, s - pad, s - pad], outline=col, width=stroke_md)
        draw.ellipse([s * 0.46, s * 0.28, s * 0.54, s * 0.36], fill=col)
        draw.line([(s * 0.5, s * 0.44), (s * 0.5, s * 0.72)], fill=col, width=stroke_md)

    elif name == "gear":
        cx, cy = s * 0.5, s * 0.5
        r_out = s * 0.38
        r_in = s * 0.28
        n_teeth = 6
        teeth_pts: list[tuple[float, float]] = []
        for i in range(n_teeth * 2):
            ang = i * (math.pi / n_teeth)
            r = r_out if i % 2 == 0 else r_in
            teeth_pts.append((cx + r * math.cos(ang), cy + r * math.sin(ang)))
        draw.polygon(teeth_pts, fill=col)
        draw.ellipse([cx - s * 0.14, cy - s * 0.14, cx + s * 0.14, cy + s * 0.14], fill=(0, 0, 0, 0))

    elif name == "crop":
        draw.line([(pad, s * 0.32), (s - pad * 1.5, s * 0.32)], fill=col, width=stroke_md)
        draw.line([(s * 0.32, pad), (s * 0.32, s - pad * 1.5)], fill=col, width=stroke_md)
        draw.line([(s * 0.68, pad * 1.5), (s * 0.68, s - pad)], fill=col, width=stroke_md)
        draw.line([(pad * 1.5, s * 0.68), (s - pad, s * 0.68)], fill=col, width=stroke_md)

    elif name == "captions":
        draw.rounded_rectangle([pad, s * 0.22, s - pad, s * 0.78], radius=int(s * 0.06), outline=col, width=stroke_md)
        draw.line([(s * 0.26, s * 0.42), (s * 0.74, s * 0.42)], fill=col, width=stroke_sm)
        draw.line([(s * 0.26, s * 0.58), (s * 0.58, s * 0.58)], fill=col, width=stroke_sm)

    elif name == "bolt":
        pts = [
            (s * 0.56, pad),
            (s * 0.28, s * 0.54),
            (s * 0.48, s * 0.54),
            (s * 0.42, s - pad),
            (s * 0.74, s * 0.44),
            (s * 0.54, s * 0.44),
        ]
        draw.polygon(pts, fill=col)

    elif name == "cpu":
        core = s * 0.54
        c0 = (s - core) / 2
        c1 = c0 + core
        draw.rectangle([c0, c0, c1, c1], outline=col, width=stroke_md)
        for offset in [s * 0.34, s * 0.50, s * 0.66]:
            draw.line([(offset, pad * 0.5), (offset, c0)], fill=col, width=stroke_sm)
            draw.line([(offset, c1), (offset, s - pad * 0.5)], fill=col, width=stroke_sm)
            draw.line([(pad * 0.5, offset), (c0, offset)], fill=col, width=stroke_sm)
            draw.line([(c1, offset), (s - pad * 0.5, offset)], fill=col, width=stroke_sm)

    elif name == "gpu":
        draw.rounded_rectangle([pad, s * 0.28, s - pad, s * 0.72], radius=int(s * 0.05), outline=col, width=stroke_md)
        draw.ellipse([s * 0.36, s * 0.36, s * 0.64, s * 0.64], outline=col, width=stroke_sm)
        draw.line([(pad, s * 0.20), (pad, s * 0.80)], fill=col, width=stroke_md)

    elif name == "refresh":
        bbox = [pad, pad, s - pad, s - pad]
        draw.arc(bbox, start=30, end=300, fill=col, width=stroke_md)
        ax, ay = s * 0.75, s * 0.30
        draw.polygon([(ax - s * 0.08, ay - s * 0.12), (ax + s * 0.12, ay), (ax - s * 0.12, ay + s * 0.08)], fill=col)

    elif name == "trash":
        draw.line([(pad * 0.8, s * 0.28), (s - pad * 0.8, s * 0.28)], fill=col, width=stroke_md)
        draw.line([(s * 0.40, s * 0.18), (s * 0.60, s * 0.18)], fill=col, width=stroke_md)
        draw.polygon([(s * 0.24, s * 0.32), (s * 0.76, s * 0.32), (s * 0.70, s - pad), (s * 0.30, s - pad)], outline=col, width=stroke_md)
        draw.line([(s * 0.42, s * 0.44), (s * 0.42, s * 0.76)], fill=col, width=stroke_sm)
        draw.line([(s * 0.58, s * 0.44), (s * 0.58, s * 0.76)], fill=col, width=stroke_sm)

    elif name == "expand":
        m = s * 0.18
        draw.line([(pad, pad + m), (pad, pad), (pad + m, pad)], fill=col, width=stroke_md)
        draw.line([(s - pad - m, pad), (s - pad, pad), (s - pad, pad + m)], fill=col, width=stroke_md)
        draw.line([(pad, s - pad - m), (pad, s - pad), (pad + m, s - pad)], fill=col, width=stroke_md)
        draw.line([(s - pad - m, s - pad), (s - pad, s - pad), (s - pad, s - pad - m)], fill=col, width=stroke_md)

    elif name == "chevron_left":
        pts = [(s * 0.65, s * 0.25), (s * 0.35, s * 0.50), (s * 0.65, s * 0.75)]
        draw.line(pts, fill=col, width=stroke_lg, joint="curve")

    elif name == "chevron_right":
        pts = [(s * 0.35, s * 0.25), (s * 0.65, s * 0.50), (s * 0.35, s * 0.75)]
        draw.line(pts, fill=col, width=stroke_lg, joint="curve")

    elif name == "chevron_down":
        pts = [(s * 0.25, s * 0.35), (s * 0.50, s * 0.65), (s * 0.75, s * 0.35)]
        draw.line(pts, fill=col, width=stroke_lg, joint="curve")

    else:
        draw.ellipse([pad, pad, s - pad, s - pad], fill=col)


def icon(name: str, size: int = 18, color: str = T.TEXT) -> ctk.CTkImage:
    """Generate high-DPI anti-aliased CTkImage drawn with Pillow.

    Caches the PIL raster image to avoid redrawing overhead, while returning
    a fresh CTkImage instance so photo images remain bound to the active Tk window.
    """
    key = (name, size, color)
    if key not in _PIL_CACHE:
        scale = 4
        canvas_size = size * scale
        img = Image.new("RGBA", (canvas_size, canvas_size), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)

        rgba = _hex_to_rgba(color)
        _draw_icon(draw, name, float(canvas_size), rgba)

        smooth = img.resize((size, size), Image.Resampling.LANCZOS)
        _PIL_CACHE[key] = smooth

    smooth = _PIL_CACHE[key]
    return ctk.CTkImage(light_image=smooth, dark_image=smooth, size=(size, size))


def _fallback_brand_pil(size: int) -> Image.Image:
    """Draw a clean fallback geometric V emblem if PNG assets are unavailable."""
    scale = 4
    cs = size * scale
    img = Image.new("RGBA", (cs, cs), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.polygon([(cs * 0.14, cs * 0.16), (cs * 0.34, cs * 0.16), (cs * 0.50, cs * 0.86), (cs * 0.38, cs * 0.52)], fill=(168, 85, 247, 255))
    d.polygon([(cs * 0.86, cs * 0.16), (cs * 0.66, cs * 0.16), (cs * 0.50, cs * 0.86), (cs * 0.62, cs * 0.52)], fill=(109, 40, 217, 255))
    return img.resize((size, size), Image.Resampling.LANCZOS)


def load_brand_pil(size: int = 64) -> Image.Image:
    """Load the VVC brand emblem as a crisp RGBA PIL image at ``size``x``size``."""
    if size in _BRAND_CACHE:
        return _BRAND_CACHE[size]

    candidates = ["vvc-emblem.png", "vvc-emblem-256.png", "vvc-emblem-64.png"]
    if size <= 64:
        candidates = ["vvc-emblem-64.png", "vvc-emblem-256.png", "vvc-emblem.png"]
    elif size <= 256:
        candidates = ["vvc-emblem-256.png", "vvc-emblem.png", "vvc-emblem-64.png"]

    loaded: Image.Image | None = None
    for name in candidates:
        p = asset_path(name)
        if p is not None:
            try:
                with Image.open(p) as raw:
                    loaded = raw.convert("RGBA")
                break
            except Exception:
                loaded = None

    if loaded is None:
        loaded = _fallback_brand_pil(size)
    elif loaded.size != (size, size):
        loaded = loaded.resize((size, size), Image.Resampling.LANCZOS)

    _BRAND_CACHE[size] = loaded
    return loaded


def brand_logo(size: int = 28) -> ctk.CTkImage:
    """Return a crisp CTkImage of the VVC brand emblem for headers, about modals, and welcome screens."""
    img = load_brand_pil(size)
    return ctk.CTkImage(light_image=img, dark_image=img, size=(size, size))


def apply_window_icon(window: Any) -> None:
    """Apply the VVC emblem as the window titlebar/dock icon across Windows, macOS, and Linux."""
    try:
        if sys.platform.startswith("win"):
            ico_path = asset_path("vvc-emblem.ico")
            if ico_path is not None:
                try:
                    window.iconbitmap(str(ico_path))
                except Exception:
                    pass
        pil_img = load_brand_pil(128)
        photo = ImageTk.PhotoImage(pil_img, master=window)
        window._vvc_icon_photo = photo
        window.iconphoto(True, photo)
    except Exception:
        pass
