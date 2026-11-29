"""Helpers for Review screen: reframe.plan, clips.remove/restore, and non-black thumbs."""
from __future__ import annotations

import dataclasses
import hashlib
import math
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from vvc.media.preview import grab_frame
from vvc.media.reframe import build_reframe, compute_crop_path, final_size
from vvc.models import ScoredClip, VVCError


def is_usable_thumbnail(png_bytes: bytes) -> tuple[bool, float]:
    """Return (usable, score) by checking luminance and variance of a PNG frame."""
    if not png_bytes:
        return False, -1.0
    arr = np.frombuffer(png_bytes, dtype=np.uint8)
    gray = cv2.imdecode(arr, cv2.IMREAD_GRAYSCALE)
    if gray is None or gray.size == 0:
        return False, -1.0
    mean_luma = float(gray.mean())
    std_luma = float(gray.std())
    usable = mean_luma >= 14.0 and std_luma >= 6.0
    return usable, mean_luma + std_luma * 2.0


def pick_non_black_thumb(
    ffmpeg_path: Path,
    video_path: Path,
    t0: float,
    t1: float,
    thumbs_dir: Path,
    max_width: int,
) -> tuple[float, Path] | None:
    """Sample 25%, 50%, 75% of [t0, t1] and return the first non-black/non-flat frame."""
    dur = max(0.2, t1 - t0)
    candidates = [max(0.0, t0 + dur * frac) for frac in (0.25, 0.5, 0.75)]
    best_score = -1.0
    best_result: tuple[float, Path] | None = None

    for t in candidates:
        key = hashlib.md5(f"{video_path}_{t:.2f}_{max_width}_nb".encode()).hexdigest()[:14]
        out_file = thumbs_dir / f"thumb_{key}.png"
        if out_file.is_file():
            raw_bytes = out_file.read_bytes()
        else:
            raw_bytes = grab_frame(ffmpeg_path, video_path, t, max_width=max_width)
            if raw_bytes:
                out_file.write_bytes(raw_bytes)
        if not raw_bytes:
            continue
        usable, score = is_usable_thumbnail(raw_bytes)
        if usable:
            return t, out_file
        if score > best_score:
            best_score = score
            best_result = (t, out_file)

    return best_result


def build_reframe_plan_payload(
    *,
    video_w: int,
    video_h: int,
    video_info: Any,
    visual: Any,
    t0: float,
    t1: float,
    aspect: str,
    fit: str,
    face_aware: bool,
    output_height: int,
) -> dict[str, Any]:
    """Compute output dimensions, fit mode, crop keyframes, and fallback reason."""
    if video_w <= 0 or video_h <= 0:
        raise VVCError("Invalid video dimensions.")

    out_w, out_h = final_size(aspect, fit, video_w, video_h, output_height)
    plan = build_reframe(
        aspect=aspect,
        fit=fit,
        info=video_info,
        visual=visual,
        t0=t0,
        t1=t1,
        face_aware=face_aware,
    )

    if aspect == "Original":
        mode = "original"
    elif fit == "Blur background":
        mode = "blur"
    elif fit == "Fit with bars":
        mode = "bars"
    else:
        mode = "crop"

    face_pct: int | None = None
    if visual is not None and visual.face_cx.size > 0 and visual.step_s > 0:
        i0 = max(0, int(math.floor(t0 / visual.step_s)))
        i1 = min(visual.face_cx.size, max(i0 + 1, int(math.ceil(t1 / visual.step_s))))
        win = visual.face_cx[i0:i1]
        if win.size > 0:
            face_pct = int(round(100.0 * float(np.sum(~np.isnan(win))) / float(win.size)))

    fallback_reason: str | None = None
    for note in plan.notes:
        low = note.lower()
        if "falling back" in low or "stationary" in low or "below 15%" in low or "exceeded" in low:
            fallback_reason = note
            break

    keyframes: list[list[float]] = []
    if mode == "crop" and out_w > 0 and out_h > 0:
        tgt_r = out_w / out_h
        src_r = video_w / video_h
        if src_r > tgt_r:
            crop_h = video_h - (video_h % 2)
            crop_w = max(2, int(crop_h * tgt_r) // 2 * 2)
        else:
            crop_w = video_w - (video_w % 2)
            crop_h = max(2, int(crop_w / tgt_r) // 2 * 2)
        crop_w = min(crop_w, video_w)
        crop_h = min(crop_h, video_h)

        if plan.dynamic and visual is not None:
            pts = compute_crop_path(visual, t0, t1, video_w, video_h, crop_w, crop_h)
            keyframes = [[float(t_rel), float(x), float(y), float(crop_w), float(crop_h)] for t_rel, x, y in pts]
        else:
            cx = float(max(0, ((video_w - crop_w) // 2) // 2 * 2))
            cy = float(max(0, ((video_h - crop_h) // 2) // 2 * 2))
            keyframes = [[0.0, cx, cy, float(crop_w), float(crop_h)]]

    return {
        "out_w": int(out_w),
        "out_h": int(out_h),
        "aspect": aspect,
        "fit": fit,
        "mode": mode,
        "dynamic": bool(plan.dynamic),
        "keyframes": keyframes,
        "face_presence_pct": face_pct,
        "fallback_reason": fallback_reason,
    }


def renumber_clips(clips: list[ScoredClip]) -> list[ScoredClip]:
    """Return clips with contiguous 1-based rank."""
    return [dataclasses.replace(c, rank=i + 1) for i, c in enumerate(clips)]
