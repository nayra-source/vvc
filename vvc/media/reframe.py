from __future__ import annotations

import logging
import math
from dataclasses import dataclass

import numpy as np

from vvc.config import ASPECTS, FIT_BARS, FIT_BLUR, FIT_CROP, FIT_MAX_SIDE
from vvc.media.camera_path import plan_path
from vvc.models import VideoInfo, VisualFeatures, VVCError

logger = logging.getLogger("vvc.media.reframe")


@dataclass(frozen=True)
class ReframePlan:
    """Reframing specification containing ffmpeg filter list, dimensions, and flags."""
    vf: list[str]
    out_w: int
    out_h: int
    dynamic: bool
    notes: list[str]
    filter_complex: str = ""


def static_reframe(
    aspect: str,
    fit: str,
    width: int,
    height: int,
    pad_color: str = "black",
) -> tuple[list[str], int, int]:
    """Calculate static crop/pad filters to reframe width x height video to selected aspect ratio.

    Returns: (vf_list, target_w, target_h)
    """
    if aspect and aspect not in ASPECTS:
        raise VVCError(f"Unknown aspect ratio '{aspect}'")

    ratio = ASPECTS.get(aspect)
    if not ratio or width <= 0 or height <= 0:
        return [], width, height

    r = ratio[0] / ratio[1]
    if abs(width / height - r) / r < 0.005:
        return [], width, height

    def even(v: float) -> int:
        return max(2, int(v) // 2 * 2)

    def center(outer: int, inner: int) -> int:
        return ((outer - inner) // 2) // 2 * 2

    # Canvas dimensions
    if fit in (FIT_BARS, FIT_BLUR):
        cw0, ch0 = (width, width / r) if width / height > r else (height * r, height)
        k = min(1.0, FIT_MAX_SIDE / min(cw0, ch0))
        cw, ch = even(cw0 * k), even(ch0 * k)
        sw, sh = min(even(width * k), cw), min(even(height * k), ch)

        filters = [f"scale={sw}:{sh}"] if (sw, sh) != (width, height) else []
        filters.append(f"pad={cw}:{ch}:{center(cw, sw)}:{center(ch, sh)}:color={pad_color}")
        return filters, cw, ch

    # fit == FIT_CROP
    if width / height > r:
        cw, ch = even(height * r), even(height)
    else:
        cw, ch = even(width), even(width / r)

    cw, ch = min(cw, width), min(ch, height)
    return [f"crop={cw}:{ch}:{center(width, cw)}:{center(height, ch)}"], cw, ch


def blur_reframe_filter(
    aspect: str,
    width: int,
    height: int,
) -> tuple[str, int, int]:
    """Build filter_complex string and output dimensions for FIT_BLUR."""
    ratio = ASPECTS.get(aspect)
    if not ratio or width <= 0 or height <= 0:
        return "", width, height

    r = ratio[0] / ratio[1]
    def even(v: float) -> int:
        return max(2, int(v) // 2 * 2)

    cw0, ch0 = (width, width / r) if width / height > r else (height * r, height)
    k = min(1.0, FIT_MAX_SIDE / min(cw0, ch0))
    cw, ch = even(cw0 * k), even(ch0 * k)

    fc = (
        f"[0:v]split=2[bg_in][fg_in];"
        f"[bg_in]scale={cw}:{ch}:force_original_aspect_ratio=increase,"
        f"crop={cw}:{ch},boxblur=20:2,eq=brightness=-0.06[bg];"
        f"[fg_in]scale={cw}:{ch}:force_original_aspect_ratio=decrease[fg];"
        f"[bg][fg]overlay=(W-w)/2:(H-h)/2[vout]"
    )
    return fc, cw, ch


def _rdp_1d(pts: list[tuple[float, float]], epsilon: float) -> list[tuple[float, float]]:
    """Ramer-Douglas-Peucker simplification on a 1D time-series [(t, val)]."""
    if len(pts) <= 2:
        return pts

    t0, v0 = pts[0]
    t1, v1 = pts[-1]
    dt = t1 - t0

    max_dist = -1.0
    max_idx = -1

    for i in range(1, len(pts) - 1):
        t, v = pts[i]
        interp_v = v0 + (v1 - v0) * ((t - t0) / dt) if dt > 1e-6 else v0
        dist = abs(v - interp_v)
        if dist > max_dist:
            max_dist = dist
            max_idx = i

    if max_dist > epsilon:
        left = _rdp_1d(pts[: max_idx + 1], epsilon)
        right = _rdp_1d(pts[max_idx:], epsilon)
        return left[:-1] + right
    return [pts[0], pts[-1]]


def piecewise_linear_expr(points: list[tuple[float, float]]) -> str:
    """Format a piecewise-linear FFmpeg eval expression in `t` with commas escaped as \\,."""
    if not points:
        return "0"
    if len(points) == 1:
        return str(int(round(points[0][1])))

    # Build nested if-expressions from the end backwards
    last_v = round(points[-1][1], 1)
    expr = f"{last_v}"

    for k in range(len(points) - 2, -1, -1):
        t_a, v_a = points[k]
        t_b, v_b = points[k + 1]
        dt = max(1e-4, t_b - t_a)
        slope = (v_b - v_a) / dt
        t_a_r = round(t_a, 2)
        t_b_r = round(t_b, 2)
        v_a_r = round(v_a, 1)
        slope_r = round(slope, 3)

        seg_expr = f"{v_a_r}+{slope_r}*(t-{t_a_r})"
        expr = f"if(lte(t\\,{t_b_r})\\,{seg_expr}\\,{expr})"

    return expr


def compute_crop_path(
    visual: VisualFeatures,
    t0: float,
    t1: float,
    src_w: int,
    src_h: int,
    crop_w: int,
    crop_h: int,
) -> list[tuple[float, int, int]]:
    """Compute smoothed, face-centered crop window path [(t_rel, x, y)]."""
    dur = max(t1 - t0, 1e-3)
    step_s = visual.step_s if visual.step_s > 0 else 0.25

    i0 = max(0, int(math.floor(t0 / step_s)))
    i1 = min(visual.face_cx.size, max(i0 + 1, int(math.ceil(t1 / step_s))))

    sub_cx = visual.face_cx[i0:i1].copy()
    sub_cy = visual.face_cy[i0:i1].copy()
    n_samples = sub_cx.size

    if n_samples == 0:
        center_x = max(0, ((src_w - crop_w) // 2) // 2 * 2)
        center_y = max(0, ((src_h - crop_h) // 2) // 2 * 2)
        return [(0.0, center_x, center_y), (round(dur, 2), center_x, center_y)]

    # 1. Fill missing face detections with linear interpolation + center drift
    sample_times = np.linspace(0.0, dur, n_samples)
    valid_mask = ~np.isnan(sub_cx)

    if not np.any(valid_mask):
        sub_cx.fill(0.5)
        sub_cy.fill(0.5)
    else:
        valid_indices = np.where(valid_mask)[0]
        # Interpolate inside
        sub_cx = np.interp(np.arange(n_samples), valid_indices, sub_cx[valid_indices])
        sub_cy = np.interp(np.arange(n_samples), valid_indices, sub_cy[valid_indices])

        # Slowly drift missing stretches > 2s towards 0.5 center
        gap = 0
        for i in range(n_samples):
            if not valid_mask[i]:
                gap += 1
                if gap > int(2.0 / step_s):
                    alpha = min(1.0, (gap - int(2.0 / step_s)) * 0.05)
                    sub_cx[i] = (1.0 - alpha) * sub_cx[i] + alpha * 0.5
                    sub_cy[i] = (1.0 - alpha) * sub_cy[i] + alpha * 0.5
            else:
                gap = 0

    # 2. Smooth: median filter (~1s) + moving average (~1.5s)
    med_k = min(n_samples, max(3, int(round(1.0 / step_s)) | 1))
    sub_cx_smooth = np.convolve(sub_cx, np.ones(med_k) / med_k, mode="same")
    sub_cy_smooth = np.convolve(sub_cy, np.ones(med_k) / med_k, mode="same")

    # 3. Dead zone and max pan speed
    pan_x = np.zeros(n_samples, dtype=float)
    pan_y = np.zeros(n_samples, dtype=float)

    max_x = src_w - crop_w
    max_y = src_h - crop_h
    max_speed_x = 0.25 * crop_w  # max pixels per second
    max_speed_y = 0.25 * crop_h

    # Initial anchor
    cur_x = np.clip(sub_cx_smooth[0] * src_w - crop_w * 0.5, 0, max_x)
    cur_y = np.clip(sub_cy_smooth[0] * src_h - crop_h * 0.5, 0, max_y)
    pan_x[0] = cur_x
    pan_y[0] = cur_y

    for k in range(1, n_samples):
        dt = sample_times[k] - sample_times[k - 1]
        target_x = np.clip(sub_cx_smooth[k] * src_w - crop_w * 0.5, 0, max_x)
        target_y = np.clip(sub_cy_smooth[k] * src_h - crop_h * 0.5, 0, max_y)

        # Dead zone: only move when face drifts past central 20% band
        c_crop_x = cur_x + crop_w * 0.5
        face_px_x = sub_cx_smooth[k] * src_w
        if abs(face_px_x - c_crop_x) > 0.20 * crop_w:
            max_step = max_speed_x * dt
            step_diff = target_x - cur_x
            cur_x += np.clip(step_diff, -max_step, max_step)

        c_crop_y = cur_y + crop_h * 0.5
        face_px_y = sub_cy_smooth[k] * src_h
        if abs(face_px_y - c_crop_y) > 0.20 * crop_h:
            max_step = max_speed_y * dt
            step_diff = target_y - cur_y
            cur_y += np.clip(step_diff, -max_step, max_step)

        pan_x[k] = cur_x
        pan_y[k] = cur_y

    # Ensure even coordinates
    pan_x = ((np.round(pan_x).astype(int) // 2) * 2).astype(float)
    pan_y = ((np.round(pan_y).astype(int) // 2) * 2).astype(float)

    # 4. Simplify points with RDP to <= 24 keypoints
    pts_x: list[tuple[float, float]] = [(float(t), float(x)) for t, x in zip(sample_times, pan_x, strict=False)]

    eps = 6.0
    reduced_x = _rdp_1d(pts_x, eps)
    while len(reduced_x) > 24:
        eps *= 1.5
        reduced_x = _rdp_1d(pts_x, eps)

    # Interp y at the x keypoints
    t_keys = [p[0] for p in reduced_x]
    y_keys = np.interp(t_keys, sample_times, pan_y)

    keypoints: list[tuple[float, int, int]] = []
    for t_val, x_val, y_val in zip(t_keys, [p[1] for p in reduced_x], y_keys, strict=False):
        even_x = int(round(x_val) // 2 * 2)
        even_y = int(round(y_val) // 2 * 2)
        keypoints.append((round(float(t_val), 2), max(0, min(max_x, even_x)), max(0, min(max_y, even_y))))

    return keypoints


def build_reframe(
    aspect: str,
    fit: str,
    info: VideoInfo,
    visual: VisualFeatures | None,
    t0: float,
    t1: float,
    face_aware: bool,
) -> ReframePlan:
    """Build reframe plan with static crop/pad/blur or dynamic face-tracking crop expressions."""
    notes: list[str] = []
    if aspect and aspect not in ASPECTS:
        raise VVCError(f"Unknown aspect ratio '{aspect}'")

    ratio = ASPECTS.get(aspect)
    if not ratio or info.width <= 0 or info.height <= 0:
        return ReframePlan(vf=[], out_w=info.width, out_h=info.height, dynamic=False, notes=notes)

    if fit == FIT_BLUR:
        static_fc, static_w, static_h = blur_reframe_filter(aspect, info.width, info.height)
        if not static_fc:
            return ReframePlan(vf=[], out_w=static_w, out_h=static_h, dynamic=False, notes=notes)
        notes.append(f"Aspect ratio {aspect} ({fit}): {info.width}x{info.height} -> {static_w}x{static_h}")
        return ReframePlan(vf=[], out_w=static_w, out_h=static_h, dynamic=False, notes=notes, filter_complex=static_fc)

    # Static fallback calculation
    static_filters, static_w, static_h = static_reframe(aspect, fit, info.width, info.height)
    if not static_filters:
        return ReframePlan(vf=[], out_w=static_w, out_h=static_h, dynamic=False, notes=notes)

    # Evaluate face-aware eligibility
    is_vertical_or_square = aspect in {"4:5 Vertical", "9:16 Vertical", "1:1 Square"}
    can_use_face = (
        fit == FIT_CROP
        and is_vertical_or_square
        and face_aware
        and visual is not None
        and visual.face_backend != "none"
        and visual.face_cx.size > 0
    )

    if not can_use_face or visual is None:
        notes.append(f"Aspect ratio {aspect} ({fit}): {info.width}x{info.height} -> {static_w}x{static_h}")
        return ReframePlan(vf=static_filters, out_w=static_w, out_h=static_h, dynamic=False, notes=notes)

    # Check that at least 15% of samples in window have face detections
    step_s = visual.step_s if visual.step_s > 0 else 0.25
    i0 = max(0, int(math.floor(t0 / step_s)))
    i1 = min(visual.face_cx.size, max(i0 + 1, int(math.ceil(t1 / step_s))))
    window_faces = visual.face_cx[i0:i1]

    face_ratio = float(np.sum(~np.isnan(window_faces)) / window_faces.size) if window_faces.size > 0 else 0.0
    if face_ratio < 0.15:
        notes.append(f"Face presence ({face_ratio:.0%}) below 15% threshold; falling back to centered crop.")
        notes.append(f"Aspect ratio {aspect} ({fit}): {info.width}x{info.height} -> {static_w}x{static_h}")
        return ReframePlan(vf=static_filters, out_w=static_w, out_h=static_h, dynamic=False, notes=notes)

    # Compute crop dimensions
    r = ratio[0] / ratio[1]
    def even(v: float) -> int:
        return max(2, int(v) // 2 * 2)

    if info.width / info.height > r:
        crop_w = even(info.height * r)
        crop_h = even(info.height)
        pan_axis = "x"
    else:
        crop_w = even(info.width)
        crop_h = even(info.width / r)
        pan_axis = "y"

    crop_w = min(crop_w, info.width)
    crop_h = min(crop_h, info.height)

    # Compute dynamic crop path
    keypoints = compute_crop_path(visual, t0, t1, info.width, info.height, crop_w, crop_h)

    # Check if movement is negligible (< 12 px variation)
    if pan_axis == "x":
        x_vals = [p[1] for p in keypoints]
        if max(x_vals) - min(x_vals) < 12:
            notes.append("Face movement is stationary; using centered crop.")
            notes.append(f"Aspect ratio {aspect} ({fit}): {info.width}x{info.height} -> {static_w}x{static_h}")
            return ReframePlan(vf=static_filters, out_w=static_w, out_h=static_h, dynamic=False, notes=notes)

        expr_x = piecewise_linear_expr([(p[0], float(p[1])) for p in keypoints])
        y_center = ((info.height - crop_h) // 2) // 2 * 2
        crop_filter = f"crop={crop_w}:{crop_h}:x='{expr_x}':y={y_center}"
    else:
        y_vals = [p[2] for p in keypoints]
        if max(y_vals) - min(y_vals) < 12:
            notes.append("Face movement is stationary; using centered crop.")
            notes.append(f"Aspect ratio {aspect} ({fit}): {info.width}x{info.height} -> {static_w}x{static_h}")
            return ReframePlan(vf=static_filters, out_w=static_w, out_h=static_h, dynamic=False, notes=notes)

        expr_y = piecewise_linear_expr([(p[0], float(p[2])) for p in keypoints])
        x_center = ((info.width - crop_w) // 2) // 2 * 2
        crop_filter = f"crop={crop_w}:{crop_h}:x={x_center}:y='{expr_y}'"

    # Enforce safe filter string length (< 6,000 characters)
    if len(crop_filter) > 5500:
        notes.append("Dynamic crop expression exceeded character threshold; using centered crop.")
        notes.append(f"Aspect ratio {aspect} ({fit}): {info.width}x{info.height} -> {static_w}x{static_h}")
        return ReframePlan(vf=static_filters, out_w=static_w, out_h=static_h, dynamic=False, notes=notes)

    notes.append(f"Face-aware tracking enabled for {aspect} ({len(keypoints)} keypoints).")
    notes.append(f"Aspect ratio {aspect} ({fit}): {info.width}x{info.height} -> {crop_w}x{crop_h}")
    return ReframePlan(vf=[crop_filter], out_w=crop_w, out_h=crop_h, dynamic=True, notes=notes)


def preview_filter(
    aspect: str,
    fit: str,
    info: VideoInfo,
    visual: VisualFeatures | None,
    t0: float,
    t1: float,
    face_aware: bool,
    t_preview: float | None = None,
) -> tuple[str, int, int]:
    """Return a single -vf filter string (and target w, h) for previewing a frame or short snippet.

    For FIT_BLUR or dynamic crops, if used with single-frame grab_frame, returns a static crop/pad
    or evaluated frame crop string so preview works via standard -vf.
    """
    plan = build_reframe(aspect, fit, info, visual, t0, t1, face_aware)
    if face_aware and fit == FIT_CROP and visual is not None and info.width > 0 and info.height > 0:
        fps = info.fps if info.fps > 0 else 30.0
        path = build_frame_camera_path(info, visual, t0, t1, aspect, fps=fps)
        if len(path) > 0:
            rel_t = (t_preview - t0) if t_preview is not None else (t1 - t0) * 0.5
            idx = max(0, min(len(path) - 1, int(round(rel_t * fps))))
            cx, cy, cw, ch = path[idx]
            icw = max(2, int(round(cw)) // 2 * 2)
            ich = max(2, int(round(ch)) // 2 * 2)
            ix = max(0, min(info.width - icw, int(round(cx - icw / 2.0)) // 2 * 2))
            iy = max(0, min(info.height - ich, int(round(cy - ich / 2.0)) // 2 * 2))
            return f"crop={icw}:{ich}:{ix}:{iy}", plan.out_w, plan.out_h
    if plan.vf:
        return ",".join(plan.vf), plan.out_w, plan.out_h
    if plan.filter_complex:
        # Fallback to static FIT_BARS for simple preview vf if filter_complex cannot be in -vf
        sf, sw, sh = static_reframe(aspect, FIT_BARS, info.width, info.height)
        return ",".join(sf), sw, sh
    return "", info.width, info.height


def final_size(
    aspect: str,
    fit: str,
    src_w: int,
    src_h: int,
    output_height: int = 0,
) -> tuple[int, int]:
    """Calculate expected final (width, height) after reframe and optional resolution scaling."""
    if not aspect or aspect not in ASPECTS or src_w <= 0 or src_h <= 0:
        w, h = src_w, src_h
    else:
        ratio = ASPECTS.get(aspect)
        if not ratio:
            w, h = src_w, src_h
        elif fit == FIT_BLUR:
            _, w, h = blur_reframe_filter(aspect, src_w, src_h)
        else:
            _, w, h = static_reframe(aspect, fit, src_w, src_h)

    if output_height > 0 and h > 0 and w > 0:
        target_h = max(2, output_height // 2 * 2)
        target_ratio = ASPECTS.get(aspect) if (aspect and aspect in ASPECTS) else None
        if target_ratio:
            target_w = max(2, int(round(target_h * (target_ratio[0] / target_ratio[1]))) // 2 * 2)
        else:
            target_w = max(2, int(round(w * (target_h / h))) // 2 * 2)
        return target_w, target_h

    return max(2, (w // 2) * 2), max(2, (h // 2) * 2)


def build_frame_camera_path(
    info: VideoInfo,
    visual: VisualFeatures | None,
    t0: float,
    t1: float,
    aspect: str,
    fps: float = 30.0,
    extra_cut_times: list[float] | None = None,
) -> np.ndarray:
    """Build a per-frame (N, 4) [cx, cy, cw, ch] camera path for [t0, t1] using cached tracks."""
    dur = max(0.05, t1 - t0)
    eff_fps = fps if fps > 0 else (info.fps if info.fps > 0 else 30.0)
    n_frames = max(1, int(round(dur * eff_fps)))
    ratio = ASPECTS.get(aspect) or (9, 16)
    aspect_f = ratio[0] / ratio[1]

    subj = np.full((n_frames, 3), np.nan, dtype=np.float64)
    cuts_frames: list[int] = []

    if visual is not None and visual.face_cx.size > 0 and visual.step_s > 0:
        times = t0 + np.arange(n_frames, dtype=np.float64) / eff_fps
        sample_idx = np.clip(np.round(times / visual.step_s).astype(int), 0, visual.face_cx.size - 1)

        # Convert normalized [0..1] tracks to source pixels
        subj[:, 0] = visual.face_cx[sample_idx] * info.width
        subj[:, 1] = visual.face_cy[sample_idx] * info.height
        # Subject box height: YuNet face height * ~3.2 approximates upper-body/headroom framing height
        subj[:, 2] = visual.face_h[sample_idx] * info.height * 3.2

        for ct in visual.cuts:
            if t0 < ct < t1:
                cuts_frames.append(int(round((ct - t0) * eff_fps)))

    if extra_cut_times:
        for ct in extra_cut_times:
            if t0 < ct < t1:
                cuts_frames.append(int(round((ct - t0) * eff_fps)))

    return plan_path(
        subj=subj,
        cuts=cuts_frames,
        fps=eff_fps,
        src_w=info.width,
        src_h=info.height,
        aspect=aspect_f,
    )
