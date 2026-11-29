#!/usr/bin/env python3
"""Generate crisp PNG, ICO, and ICNS icon assets from root vvc-emblem.svg.

Parses the vector geometry, linear gradients, Gaussian shadow filter, and specular
strokes directly from ``vvc-emblem.svg`` using ``numpy`` and ``Pillow`` so the
build pipeline has zero external SVG runtime dependencies.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

SVG_NS = "{http://www.w3.org/2000/svg}"


def _parse_hex_rgba(hex_str: str, opacity: float = 1.0) -> tuple[int, int, int, int]:
    clean = hex_str.strip().lstrip("#")
    if len(clean) == 3:
        clean = "".join(c * 2 for c in clean)
    r = int(clean[0:2], 16)
    g = int(clean[2:4], 16)
    b = int(clean[4:6], 16)
    a = int(round(max(0.0, min(1.0, opacity)) * 255))
    return (r, g, b, a)


def _parse_points(points_str: str) -> list[tuple[float, float]]:
    pts: list[tuple[float, float]] = []
    for token in points_str.strip().split():
        parts = token.split(",")
        if len(parts) == 2:
            pts.append((float(parts[0]), float(parts[1])))
    return pts


def _alpha_composite_over(dst: np.ndarray, src: np.ndarray) -> np.ndarray:
    """Alpha composite straight-RGBA float32 arrays (H, W, 4) in [0, 1]."""
    sa = src[..., 3:4]
    da = dst[..., 3:4]
    out_a = sa + da * (1.0 - sa)
    safe_a = np.where(out_a > 1e-6, out_a, 1.0)
    out_rgb = (src[..., :3] * sa + dst[..., :3] * da * (1.0 - sa)) / safe_a
    return np.concatenate([out_rgb, out_a], axis=-1)


def rasterize_svg(svg_path: Path, size: int = 1024, supersample: int = 2) -> Image.Image:
    """Rasterize ``vvc-emblem.svg`` to a crisp square RGBA Pillow image."""
    tree = ET.parse(svg_path)
    root = tree.getroot()

    # Parse viewBox and compute centered square coordinate frame
    vb = [float(x) for x in root.attrib.get("viewBox", "72 96 368 352").split()]
    vx, vy, vw, vh = vb
    side = max(vw, vh)
    cx = vx + vw / 2.0
    cy = vy + vh / 2.0
    x0_vb = cx - side / 2.0
    y0_vb = cy - side / 2.0

    render_size = size * supersample
    scale = render_size / side

    def map_pt(pt: tuple[float, float]) -> tuple[float, float]:
        return ((pt[0] - x0_vb) * scale, (pt[1] - y0_vb) * scale)

    # Parse linear gradients and blur filter
    gradients: dict[str, tuple[float, float, float, float, list[tuple[float, np.ndarray]]]] = {}
    blur_std = 14.0

    defs = root.find(f"{SVG_NS}defs")
    if defs is not None:
        for lg in defs.findall(f"{SVG_NS}linearGradient"):
            gid = lg.attrib["id"]
            gx1 = float(lg.attrib.get("x1", "0"))
            gy1 = float(lg.attrib.get("y1", "0"))
            gx2 = float(lg.attrib.get("x2", "1"))
            gy2 = float(lg.attrib.get("y2", "0"))
            stops: list[tuple[float, np.ndarray]] = []
            for stop in lg.findall(f"{SVG_NS}stop"):
                off = float(stop.attrib.get("offset", "0"))
                rgba = _parse_hex_rgba(
                    stop.attrib.get("stop-color", "#FFFFFF"),
                    float(stop.attrib.get("stop-opacity", "1.0")),
                )
                stops.append((off, np.array(rgba, dtype=np.float32) / 255.0))
            gradients[gid] = (gx1, gy1, gx2, gy2, stops)

        flt = defs.find(f"{SVG_NS}filter")
        if flt is not None:
            gb = flt.find(f"{SVG_NS}feGaussianBlur")
            if gb is not None:
                blur_std = float(gb.attrib.get("stdDeviation", "14"))

    canvas = np.zeros((render_size, render_size, 4), dtype=np.float32)

    # Process top-level <g> elements
    for g in root.findall(f"{SVG_NS}g"):
        # 1. Polygons (shadow + gradient facets)
        for poly in g.findall(f"{SVG_NS}polygon"):
            pts_raw = _parse_points(poly.attrib["points"])
            pts = [map_pt(p) for p in pts_raw]
            fill_attr = poly.attrib.get("fill", "#000000")
            opacity = float(poly.attrib.get("opacity", "1.0"))
            has_blur = "filter" in poly.attrib

            if fill_attr.startswith("url(#"):
                gid = fill_attr[5:-1]
                gx1, gy1, gx2, gy2, stops = gradients[gid]

                # Mask at render_size
                mask_img = Image.new("L", (render_size, render_size), 0)
                mask_draw = ImageDraw.Draw(mask_img)
                mask_draw.polygon(pts, fill=255)
                mask = np.asarray(mask_img, dtype=np.float32) / 255.0

                # Bounding box for SVG gradientUnits="objectBoundingBox"
                xs = [p[0] for p in pts]
                ys = [p[1] for p in pts]
                bx0, bx1 = min(xs), max(xs)
                by0, by1 = min(ys), max(ys)
                bw = max(1e-6, bx1 - bx0)
                bh = max(1e-6, by1 - by0)

                # Vector coordinates in pixel space
                p1x = bx0 + gx1 * bw
                p1y = by0 + gy1 * bh
                p2x = bx0 + gx2 * bw
                p2y = by0 + gy2 * bh
                dx = p2x - p1x
                dy = p2y - p1y
                denom = max(1e-6, dx * dx + dy * dy)

                yy, xx = np.mgrid[0:render_size, 0:render_size]
                t = ((xx - p1x) * dx + (yy - p1y) * dy) / denom
                t = np.clip(t, 0.0, 1.0)[..., None]

                c0 = stops[0][1]
                c1 = stops[-1][1]
                grad_rgba = c0 * (1.0 - t) + c1 * t
                grad_rgba[..., 3] *= mask * opacity
                canvas = _alpha_composite_over(canvas, grad_rgba)
            else:
                rgba = _parse_hex_rgba(fill_attr, opacity)
                layer_img = Image.new("RGBA", (render_size, render_size), (0, 0, 0, 0))
                layer_draw = ImageDraw.Draw(layer_img)
                layer_draw.polygon(pts, fill=rgba)
                if has_blur:
                    layer_img = layer_img.filter(ImageFilter.GaussianBlur(radius=blur_std * scale))
                layer_arr = np.asarray(layer_img, dtype=np.float32) / 255.0
                canvas = _alpha_composite_over(canvas, layer_arr)

            # Optional polygon stroke
            stroke_attr = poly.attrib.get("stroke")
            if stroke_attr:
                s_op = float(poly.attrib.get("stroke-opacity", "1.0"))
                s_w = max(1, int(round(float(poly.attrib.get("stroke-width", "1")) * scale)))
                s_rgba = _parse_hex_rgba(stroke_attr, s_op)
                s_img = Image.new("RGBA", (render_size, render_size), (0, 0, 0, 0))
                s_draw = ImageDraw.Draw(s_img)
                s_draw.line(pts + [pts[0]], fill=s_rgba, width=s_w, joint="curve")
                s_arr = np.asarray(s_img, dtype=np.float32) / 255.0
                canvas = _alpha_composite_over(canvas, s_arr)

        # 2. Specular edge <g> groups
        for sub_g in g.findall(f"{SVG_NS}g"):
            for elem in list(sub_g):
                tag = elem.tag.replace(SVG_NS, "")
                s_attr = elem.attrib.get("stroke", "#FFFFFF")
                s_op = float(elem.attrib.get("stroke-opacity", "1.0"))
                s_w = max(1, int(round(float(elem.attrib.get("stroke-width", "1")) * scale)))
                s_rgba = _parse_hex_rgba(s_attr, s_op)
                s_img = Image.new("RGBA", (render_size, render_size), (0, 0, 0, 0))
                s_draw = ImageDraw.Draw(s_img)
                if tag == "polyline":
                    pts = [map_pt(p) for p in _parse_points(elem.attrib["points"])]
                    s_draw.line(pts, fill=s_rgba, width=s_w, joint="curve")
                elif tag == "line":
                    p1 = map_pt((float(elem.attrib["x1"]), float(elem.attrib["y1"])))
                    p2 = map_pt((float(elem.attrib["x2"]), float(elem.attrib["y2"])))
                    s_draw.line([p1, p2], fill=s_rgba, width=s_w)
                s_arr = np.asarray(s_img, dtype=np.float32) / 255.0
                canvas = _alpha_composite_over(canvas, s_arr)

    out_u8 = np.clip(np.round(canvas * 255.0), 0, 255).astype(np.uint8)
    full_img = Image.fromarray(out_u8, mode="RGBA")
    if supersample > 1:
        full_img = full_img.resize((size, size), Image.Resampling.LANCZOS)
    return full_img


def build_all_assets(root: Path) -> None:
    svg_path = root / "vvc-emblem.svg"
    if not svg_path.is_file():
        raise FileNotFoundError(f"Missing SVG source: {svg_path}")

    assets_dir = root / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)

    # Copy canonical SVG into assets/ as well so frozen builds carry everything in assets/
    shutil.copy2(svg_path, assets_dir / "vvc-emblem.svg")

    # Rasterize crisp 1024x1024 master
    master = rasterize_svg(svg_path, size=1024, supersample=2)

    # Save PNG sizes
    master.resize((512, 512), Image.Resampling.LANCZOS).save(assets_dir / "vvc-emblem.png", format="PNG")
    master.resize((256, 256), Image.Resampling.LANCZOS).save(assets_dir / "vvc-emblem-256.png", format="PNG")
    master.resize((64, 64), Image.Resampling.LANCZOS).save(assets_dir / "vvc-emblem-64.png", format="PNG")

    # Save multi-resolution Windows .ico
    ico_sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    master.save(assets_dir / "vvc-emblem.ico", format="ICO", sizes=ico_sizes)

    # Save macOS .icns (use native iconutil when available, else Pillow ICNS)
    icns_path = assets_dir / "vvc-emblem.icns"
    iconutil_bin = shutil.which("iconutil")
    if sys.platform == "darwin" and iconutil_bin:
        with tempfile.TemporaryDirectory() as td:
            iconset = Path(td) / "vvc-emblem.iconset"
            iconset.mkdir(parents=True, exist_ok=True)
            specs = [
                ("icon_16x16.png", 16),
                ("icon_16x16@2x.png", 32),
                ("icon_32x32.png", 32),
                ("icon_32x32@2x.png", 64),
                ("icon_128x128.png", 128),
                ("icon_128x128@2x.png", 256),
                ("icon_256x256.png", 256),
                ("icon_256x256@2x.png", 512),
                ("icon_512x512.png", 512),
                ("icon_512x512@2x.png", 1024),
            ]
            for name, px in specs:
                resized = master if px == 1024 else master.resize((px, px), Image.Resampling.LANCZOS)
                resized.save(iconset / name, format="PNG")
            res = subprocess.run([iconutil_bin, "-c", "icns", str(iconset), "-o", str(icns_path)], capture_output=True)
            if res.returncode != 0:
                master.save(icns_path, format="ICNS")
    else:
        master.save(icns_path, format="ICNS")

    print(f"Generated branding assets in {assets_dir}:")
    for p in sorted(assets_dir.glob("vvc-emblem.*")):
        print(f"  - {p.name} ({p.stat().st_size:,} bytes)")


if __name__ == "__main__":
    project_root = Path(__file__).resolve().parent.parent
    build_all_assets(project_root)
