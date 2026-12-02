from __future__ import annotations

import numpy as np
from scipy.ndimage import gaussian_filter1d


def _fill_gaps(a: np.ndarray) -> np.ndarray:
    """Linear-interpolate NaNs, holding the nearest valid values at both ends."""
    a = a.astype(np.float64, copy=True)
    idx = np.arange(len(a))
    ok = ~np.isnan(a)
    if not ok.any():
        return np.zeros_like(a)
    a[~ok] = np.interp(idx[~ok], idx[ok], a[ok])
    return a


def _deadzone(a: np.ndarray, dz: np.ndarray | float) -> np.ndarray:
    """Hold camera still until the target leaves the dead zone, then follow smoothly."""
    dz_arr = np.broadcast_to(np.asarray(dz, dtype=np.float64), a.shape)
    out = np.empty_like(a, dtype=np.float64)
    if len(a) == 0:
        return out
    cur = float(a[0])
    for i, t in enumerate(a):
        d = float(dz_arr[i])
        if t > cur + d:
            cur = float(t) - d
        elif t < cur - d:
            cur = float(t) + d
        out[i] = cur
    return out


def _smooth(a: np.ndarray, dz: np.ndarray | float, sigma_frames: float) -> np.ndarray:
    filled = _fill_gaps(a)
    dz_out = _deadzone(filled, dz)
    if sigma_frames <= 0.1 or len(dz_out) < 3:
        return dz_out
    return gaussian_filter1d(dz_out, sigma=sigma_frames, mode="nearest")


def plan_path(
    subj: np.ndarray,
    cuts: list[int],
    fps: float,
    src_w: int,
    src_h: int,
    aspect: float = 9.0 / 16.0,
    target_fill: float = 0.50,
    z_max: float = 1.6,
    dz_frac: float = 0.06,
    sigma_s: float = 0.45,
) -> np.ndarray:
    """Plan a smooth, dead-zoned, cut-aware camera path per frame.

    Args:
        subj: (N, 3) array [subject_center_x, subject_center_y, subject_box_height] in source px,
              with NaN where no subject was detected.
        cuts: Frame indices where a new shot or joined segment starts (smoothing resets here).
        fps: Video frame rate.
        src_w: Source width in pixels.
        src_h: Source height in pixels.
        aspect: Target output aspect ratio (width / height), default 9/16.
        target_fill: Desired fraction of crop height filled by the subject box (~0.50).
        z_max: Maximum zoom-in factor to avoid degrading resolution.
        dz_frac: Dead-zone radius as fraction of crop width/height.
        sigma_s: Zero-lag Gaussian smoothing sigma in seconds.

    Returns:
        (N, 4) float64 array of [crop_center_x, crop_center_y, crop_w, crop_h] in source pixels.
    """
    n = len(subj)
    if n == 0 or src_w <= 0 or src_h <= 0:
        return np.zeros((n, 4), dtype=np.float64)

    eff_fps = fps if fps > 0 else 30.0
    src_aspect = src_w / src_h

    # Portrait or narrower-than-target source: fit width cleanly without invalid crop
    if src_aspect <= aspect * 1.02:
        cw = float(src_w)
        ch = min(float(src_h), cw / aspect)
        out = np.empty((n, 4), dtype=np.float64)
        out[:, 0] = src_w / 2.0
        out[:, 1] = src_h / 2.0
        out[:, 2] = cw
        out[:, 3] = ch
        return out

    # Cap z_max on low-resolution sources so we do not over-zoom
    eff_z_max = min(z_max, max(1.0, src_h / 480.0)) if src_h < 720 else z_max

    bounds = [0, *sorted({int(c) for c in cuts if 0 < int(c) < n}), n]
    out = np.zeros((n, 4), dtype=np.float64)

    for s, e in zip(bounds[:-1], bounds[1:], strict=True):
        m = e - s
        if m <= 0:
            continue

        cx = subj[s:e, 0].astype(np.float64, copy=True)
        cy = subj[s:e, 1].astype(np.float64, copy=True)
        bh = subj[s:e, 2].astype(np.float64, copy=True)

        if np.isnan(cx).all():
            # Nobody found in this shot: calm center crop
            base_ch = float(src_h)
            base_cw = min(float(src_w), base_ch * aspect)
            out[s:e, 0] = src_w / 2.0
            out[s:e, 1] = src_h / 2.0
            out[s:e, 2] = base_cw
            out[s:e, 3] = base_ch
            continue

        # Zoom so subject fills ~target_fill of crop height, clamped to [1.0, eff_z_max].
        # Zoom moves slower (2x sigma) than panning.
        raw_z = np.where(np.isnan(bh), 1.0, (target_fill * src_h) / np.maximum(bh, 1.0))
        z = _smooth(np.clip(raw_z, 1.0, eff_z_max), dz=0.04, sigma_frames=sigma_s * eff_fps * 2.0)
        z = np.clip(z, 1.0, eff_z_max)

        ch = src_h / z
        cw = np.minimum(float(src_w), ch * aspect)

        sig = sigma_s * eff_fps
        # Natural headroom: place face/head center slightly above vertical center (upper third)
        cy_aim = cy + 0.10 * ch

        cx_s = _smooth(cx, dz=dz_frac * float(np.mean(cw)), sigma_frames=sig)
        cy_s = _smooth(cy_aim, dz=dz_frac * float(np.mean(ch)), sigma_frames=sig)

        # Keep the crop window strictly inside the source frame
        cx_s = np.clip(cx_s, cw / 2.0, src_w - cw / 2.0)
        cy_s = np.clip(cy_s, ch / 2.0, src_h - ch / 2.0)

        out[s:e] = np.stack([cx_s, cy_s, cw, ch], axis=1)

    return out
