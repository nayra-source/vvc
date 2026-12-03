"""Local, offline-first AI Active Speaker Detection & 9:16 Auto-Reframing pipeline.

Uses FFmpeg-synchronized 25 FPS video frames and 16 kHz mono MFCC audio (100 Hz),
fast local face detection (YuNet ONNX with Haar fallback), shot-boundary-aware
per-person face tracking, and Light-ASD (CUDA / Apple Silicon MPS / CPU) to score
active speakers per frame, followed by switch cooldown, deadzone, EMA smoothing,
scene-cut snapping, and center-crop fallback.
"""
from __future__ import annotations

import logging
import math
import os
import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from vvc.analysis.audio import load_wav_mono
from vvc.analysis.visual import ensure_yunet
from vvc.config import ASPECTS
from vvc.core.events import CancelToken
from vvc.media.light_asd import (
    ensure_light_asd_weights,
    extract_mfcc_13,
    load_light_asd_model,
    select_torch_device,
)
from vvc.models import AudioFeatures, VideoInfo
from vvc.platform_utils import assets_dir, popen_kwargs

logger = logging.getLogger("vvc.media.active_speaker")


@dataclass
class FaceDetection:
    """Single detected face bounding box in source pixel coordinates."""

    x: float
    y: float
    w: float
    h: float

    @property
    def cx(self) -> float:
        return self.x + self.w * 0.5

    @property
    def cy(self) -> float:
        return self.y + self.h * 0.5


@dataclass
class FaceTrack:
    """Continuous per-person face track with 112x112 grayscale crops and Light-ASD scores."""

    track_id: int
    frames: list[int] = field(default_factory=list)
    boxes: list[FaceDetection] = field(default_factory=list)
    crops: list[np.ndarray] = field(default_factory=list)
    scores: dict[int, float] = field(default_factory=dict)
    missed: int = 0


def _bbox_iou(a: FaceDetection, b: FaceDetection) -> float:
    ax1, ay1, ax2, ay2 = a.x, a.y, a.x + a.w, a.y + a.h
    bx1, by1, bx2, by2 = b.x, b.y, b.x + b.w, b.y + b.h
    ix1, iy1 = max(ax1, bx1), max(ay1, by1)
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    iw = max(0.0, ix2 - ix1)
    ih = max(0.0, iy2 - iy1)
    inter = iw * ih
    if inter <= 0.0:
        return 0.0
    union = max(1e-6, a.w * a.h + b.w * b.h - inter)
    return float(inter / union)


def _crop_face_112(frame_gray: np.ndarray, det: FaceDetection, scale_w: float, scale_h: float) -> np.ndarray:
    """Extract 112x112 grayscale face crop matching Light-ASD (1.8x box -> 224 -> center 112)."""
    fh, fw = frame_gray.shape[:2]
    cx = det.cx * scale_w
    cy = det.cy * scale_h
    side = max(det.w * scale_w, det.h * scale_h) * 1.80
    half = max(12.0, side * 0.5)

    x1 = max(0, int(round(cx - half)))
    y1 = max(0, int(round(cy - half)))
    x2 = min(fw, int(round(cx + half)))
    y2 = min(fh, int(round(cy + half)))
    if x2 <= x1 or y2 <= y1:
        return np.zeros((112, 112), dtype=np.uint8)

    patch = frame_gray[y1:y2, x1:x2]
    resized = cv2.resize(patch, (224, 224), interpolation=cv2.INTER_AREA)
    return resized[56:168, 56:168].copy()


def _create_face_detector(models_dir: Path) -> tuple[str, Any]:
    """Create YuNet ONNX detector (preferred) or OpenCV Haar cascade fallback."""
    yunet_path = ensure_yunet(models_dir=models_dir, assets=assets_dir())
    if yunet_path is not None and hasattr(cv2, "FaceDetectorYN"):
        try:
            from vvc.media.cv2_utils import create_yunet_detector

            det = create_yunet_detector(yunet_path, (320, 320), 0.55, 0.3, 50)
            return "yunet", det
        except Exception as exc:
            logger.debug("YuNet init failed, falling back to Haar: %s", exc)

    haar_path = Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml"
    cascade = cv2.CascadeClassifier(str(haar_path))
    return "haar", cascade


def _detect_faces_frame(
    backend: str,
    detector: Any,
    frame_bgr: np.ndarray,
    frame_gray: np.ndarray,
    src_w: int,
    src_h: int,
) -> list[FaceDetection]:
    """Detect faces on a downscaled frame and return boxes in source pixel coordinates."""
    fh, fw = frame_bgr.shape[:2]
    sx = src_w / max(1, fw)
    sy = src_h / max(1, fh)
    out: list[FaceDetection] = []

    if backend == "yunet":
        detector.setInputSize((fw, fh))
        _, raw = detector.detect(frame_bgr)
        if raw is not None:
            for row in raw:
                bx, by, bw, bh = float(row[0]), float(row[1]), float(row[2]), float(row[3])
                if bw > 4 and bh > 4:
                    out.append(FaceDetection(x=bx * sx, y=by * sy, w=bw * sx, h=bh * sy))
    else:
        rects = detector.detectMultiScale(frame_gray, scaleFactor=1.15, minNeighbors=4, minSize=(24, 24))
        for bx, by, bw, bh in rects:
            out.append(FaceDetection(x=float(bx) * sx, y=float(by) * sy, w=float(bw) * sx, h=float(bh) * sy))

    return out


def detect_scene_cuts(gray_frames: list[np.ndarray], sample_fps: float = 25.0) -> set[int]:
    """Detect hard shot boundaries via grayscale histogram correlation and MAD."""
    cuts: set[int] = set()
    if len(gray_frames) < 2:
        return cuts

    min_gap = max(2, int(round(0.4 * sample_fps)))
    last_cut = -min_gap
    prev_gray = gray_frames[0]
    prev_hist = cv2.calcHist([prev_gray], [0], None, [32], [0, 256])
    cv2.normalize(prev_hist, prev_hist)

    for idx in range(1, len(gray_frames)):
        cur_gray = gray_frames[idx]
        cur_hist = cv2.calcHist([cur_gray], [0], None, [32], [0, 256])
        cv2.normalize(cur_hist, cur_hist)
        corr = float(cv2.compareHist(prev_hist, cur_hist, cv2.HISTCMP_CORREL))
        mad = float(np.mean(cv2.absdiff(prev_gray, cur_gray)))
        if (idx - last_cut) >= min_gap and (corr < 0.65 or mad > 34.0):
            cuts.add(idx)
            last_cut = idx
        prev_gray = cur_gray
        prev_hist = cur_hist

    return cuts


def _extract_clip_audio_mfcc(
    ffmpeg_path: Path,
    src: Path,
    t0: float,
    dur: float,
    cancel: CancelToken | None = None,
) -> np.ndarray:
    """Extract clip-local [t0, t0+dur] 16 kHz mono WAV via FFmpeg and compute 100 Hz MFCCs."""
    with tempfile.TemporaryDirectory(prefix="vvc_asd_wav_") as td:
        wav_path = Path(td) / "clip.wav"
        cmd = [
            str(ffmpeg_path),
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-ss",
            f"{t0:.3f}",
            "-i",
            str(src),
            "-t",
            f"{dur:.3f}",
            "-vn",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-c:a",
            "pcm_s16le",
            str(wav_path),
        ]
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, **popen_kwargs())
        if cancel is not None:
            cancel.register_process(proc)
        try:
            proc.communicate()
        finally:
            if cancel is not None:
                cancel.unregister_process(proc)
        if cancel is not None:
            cancel.raise_if_cancelled()
        if proc.returncode != 0 or not wav_path.is_file() or wav_path.stat().st_size < 512:
            return np.zeros((0, 13), dtype=np.float32)
        samples, sr = load_wav_mono(wav_path)
        if samples.size == 0:
            return np.zeros((0, 13), dtype=np.float32)
        return extract_mfcc_13(samples, sr=sr)


def _decode_clip_frames_25fps(
    ffmpeg_path: Path,
    src: Path,
    t0: float,
    dur: float,
    src_w: int,
    src_h: int,
    cancel: CancelToken | None = None,
) -> tuple[list[np.ndarray], int, int]:
    """Decode [t0, t0+dur] at exact 25 FPS scaled to max width 640 via FFmpeg rawvideo pipe."""
    if src_w > 640:
        dec_w = 640
        dec_h = max(2, int(round(src_h * (640.0 / src_w))))
    else:
        dec_w = max(2, src_w)
        dec_h = max(2, src_h)
    dec_w -= dec_w % 2
    dec_h -= dec_h % 2

    cmd = [
        str(ffmpeg_path),
        "-hide_banner",
        "-loglevel",
        "error",
        "-ss",
        f"{t0:.3f}",
        "-i",
        str(src),
        "-t",
        f"{dur:.3f}",
        "-vf",
        f"fps=25,scale={dec_w}:{dec_h}",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "bgr24",
        "-",
    ]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **popen_kwargs())
    if cancel is not None:
        cancel.register_process(proc)
    fsize = dec_w * dec_h * 3
    frames: list[np.ndarray] = []
    try:
        assert proc.stdout is not None
        while True:
            if cancel is not None and (len(frames) % 15 == 0):
                cancel.raise_if_cancelled()
            buf = proc.stdout.read(fsize)
            if len(buf) < fsize:
                break
            frames.append(np.frombuffer(buf, np.uint8).reshape(dec_h, dec_w, 3).copy())
    finally:
        if proc.stdout is not None:
            try:
                proc.stdout.close()
            except Exception:
                pass
        proc.wait()
        if cancel is not None:
            cancel.unregister_process(proc)
    return frames, dec_w, dec_h


def link_face_tracks(
    detections_per_frame: list[list[FaceDetection]],
    crops_per_frame: list[list[np.ndarray]],
    sample_fps: float,
    src_w: int,
    cut_frames: set[int] | None = None,
) -> list[FaceTrack]:
    """Link per-frame face detections into continuous tracks, breaking cleanly at scene cuts."""
    active: list[FaceTrack] = []
    finished: list[FaceTrack] = []
    next_id = 1
    max_missed = max(3, int(round(0.4 * sample_fps)))
    max_dist = max(48.0, 0.14 * src_w)
    cuts = cut_frames or set()

    for fidx, (dets, crops) in enumerate(zip(detections_per_frame, crops_per_frame, strict=True)):
        if fidx in cuts and active:
            finished.extend(active)
            active = []

        used: set[int] = set()
        for tr in active:
            last_box = tr.boxes[-1]
            best_j = -1
            best_score = -1.0
            for j, det in enumerate(dets):
                if j in used:
                    continue
                iou = _bbox_iou(last_box, det)
                dist = math.hypot(det.cx - last_box.cx, det.cy - last_box.cy)
                if iou >= 0.15 or dist <= max_dist:
                    score = iou * 2.0 + max(0.0, 1.0 - dist / max_dist)
                    if score > best_score:
                        best_score = score
                        best_j = j
            if best_j >= 0:
                used.add(best_j)
                tr.frames.append(fidx)
                tr.boxes.append(dets[best_j])
                tr.crops.append(crops[best_j])
                tr.missed = 0
            else:
                tr.missed += 1

        still_active: list[FaceTrack] = []
        for tr in active:
            if tr.missed > max_missed:
                finished.append(tr)
            else:
                still_active.append(tr)
        active = still_active

        for j, det in enumerate(dets):
            if j not in used:
                active.append(
                    FaceTrack(
                        track_id=next_id,
                        frames=[fidx],
                        boxes=[det],
                        crops=[crops[j]],
                    )
                )
                next_id += 1

    finished.extend(active)
    return [t for t in finished if len(t.frames) >= 3]


def _score_tracks_with_light_asd(
    tracks: list[FaceTrack],
    audio_mfcc: np.ndarray,
    n_samples: int,
    asd_model: Any,
    device: Any,
    cancel: CancelToken | None = None,
) -> None:
    """Populate track.scores[frame_idx] using Light-ASD on synchronized audio & face crops."""
    if not tracks or audio_mfcc.size == 0:
        return

    for tr in tracks:
        if cancel is not None:
            cancel.raise_if_cancelled()

        f_start = tr.frames[0]
        f_end = tr.frames[-1]
        span = f_end - f_start + 1
        if span < 4:
            continue

        dense_crops = np.empty((span, 112, 112), dtype=np.uint8)
        frame_map = {f: idx for idx, f in enumerate(tr.frames)}
        last_crop = tr.crops[0]
        for offset in range(span):
            f_idx = f_start + offset
            if f_idx in frame_map:
                last_crop = tr.crops[frame_map[f_idx]]
            dense_crops[offset] = last_crop

        a0 = f_start * 4
        a1 = (f_end + 1) * 4
        if a1 > len(audio_mfcc):
            pad_needed = a1 - len(audio_mfcc)
            seg_mfcc = np.pad(audio_mfcc[a0:], ((0, pad_needed), (0, 0)), mode="edge")
        else:
            seg_mfcc = audio_mfcc[a0:a1]

        try:
            logits = asd_model.predict_scores(seg_mfcc, dense_crops, device)
        except Exception as exc:
            if str(device) != "cpu":
                logger.warning("Light-ASD inference on %s failed (%s); falling back to CPU", device, exc)
                import torch

                cpu_dev = torch.device("cpu")
                asd_model.to(cpu_dev)
                logits = asd_model.predict_scores(seg_mfcc, dense_crops, cpu_dev)
            else:
                raise

        for offset, score in enumerate(logits):
            f_idx = f_start + offset
            if f_idx < n_samples:
                tr.scores[f_idx] = float(score)


def select_active_speaker_series(
    tracks: list[FaceTrack],
    n_samples: int,
    sample_fps: float,
    speech_active: np.ndarray | None = None,
    asd_threshold: float = 0.0,
    switch_cooldown_s: float = 0.9,
    cut_frames: set[int] | None = None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, list[int | None]]:
    """Select active speaker per sampled frame with confidence threshold, cooldown, and cut snap.

    Returns (cx, cy, box_h, chosen_track_ids).
    """
    raw_cx = np.full(n_samples, np.nan, dtype=np.float64)
    raw_cy = np.full(n_samples, np.nan, dtype=np.float64)
    raw_bh = np.full(n_samples, np.nan, dtype=np.float64)
    chosen_ids: list[int | None] = [None] * n_samples
    if n_samples == 0 or not tracks:
        return raw_cx, raw_cy, raw_bh, chosen_ids

    per_frame: list[list[tuple[FaceTrack, FaceDetection, float]]] = [[] for _ in range(n_samples)]
    for tr in tracks:
        for f_idx, box in zip(tr.frames, tr.boxes, strict=True):
            if 0 <= f_idx < n_samples:
                win_scores = [tr.scores[k] for k in range(f_idx - 2, f_idx + 3) if k in tr.scores]
                score = float(np.mean(win_scores)) if win_scores else -1.0
                per_frame[f_idx].append((tr, box, score))

    cooldown_frames = max(1, int(round(switch_cooldown_s * sample_fps)))
    cuts = cut_frames or set()
    active_track_id: int | None = None
    candidate_track_id: int | None = None
    candidate_streak = 0

    for i in range(n_samples):
        if i in cuts:
            active_track_id = None
            candidate_track_id = None
            candidate_streak = 0

        entries = per_frame[i]
        if not entries:
            candidate_track_id = None
            candidate_streak = 0
            continue

        is_speech = bool(speech_active[i]) if (speech_active is not None and i < len(speech_active)) else True
        speaking_entries = [e for e in entries if e[2] >= asd_threshold] if is_speech else []

        if speaking_entries:
            best_tr, best_box, best_score = max(speaking_entries, key=lambda e: (e[2], e[1].h))
        else:
            best_tr, best_box, best_score = max(entries, key=lambda e: (e[2], e[1].h))

        active_entry = next((e for e in entries if e[0].track_id == active_track_id), None)

        if active_entry is None:
            active_track_id = best_tr.track_id
            chosen_box = best_box
            candidate_track_id = None
            candidate_streak = 0
        elif best_tr.track_id == active_track_id:
            chosen_box = active_entry[1]
            candidate_track_id = None
            candidate_streak = 0
        elif is_speech and best_score >= asd_threshold and best_score > active_entry[2] + 0.15:
            if candidate_track_id == best_tr.track_id:
                candidate_streak += 1
            else:
                candidate_track_id = best_tr.track_id
                candidate_streak = 1

            if candidate_streak >= cooldown_frames:
                active_track_id = best_tr.track_id
                chosen_box = best_box
                candidate_track_id = None
                candidate_streak = 0
            else:
                chosen_box = active_entry[1]
        else:
            # Hold last active speaker's face if still visible
            chosen_box = active_entry[1]
            candidate_track_id = None
            candidate_streak = 0

        raw_cx[i] = chosen_box.cx
        raw_cy[i] = chosen_box.cy
        raw_bh[i] = chosen_box.h
        chosen_ids[i] = active_track_id

    return raw_cx, raw_cy, raw_bh, chosen_ids


def smooth_speaker_targets(
    raw_cx: np.ndarray,
    raw_cy: np.ndarray,
    raw_bh: np.ndarray,
    sample_fps: float,
    src_w: int,
    src_h: int,
    aspect: float = 9.0 / 16.0,
    deadzone_frac: float = 0.05,
    ema_tau_s: float = 0.35,
    absence_fallback_s: float = 1.5,
    cut_frames: set[int] | None = None,
) -> np.ndarray:
    """Apply deadzone, sustained-absence center fallback, EMA smoothing, and cut snapping.

    Returns (M, 4) [cx, cy, cw, ch] strictly clamped within source bounds.
    """
    m = len(raw_cx)
    if m == 0 or src_w <= 0 or src_h <= 0:
        return np.zeros((m, 4), dtype=np.float64)

    base_ch = float(src_h)
    base_cw = min(float(src_w), base_ch * aspect)
    center_x = src_w / 2.0
    center_y = src_h / 2.0

    src_aspect = src_w / src_h
    if src_aspect <= aspect * 1.02:
        cw = float(src_w)
        ch = min(float(src_h), cw / aspect)
        out = np.empty((m, 4), dtype=np.float64)
        out[:, 0] = center_x
        out[:, 1] = center_y
        out[:, 2] = cw
        out[:, 3] = ch
        return out

    dt = 1.0 / max(1.0, sample_fps)
    alpha = 1.0 - math.exp(-dt / max(0.05, ema_tau_s))
    deadzone_px = max(10.0, deadzone_frac * base_cw)
    max_absent_samples = max(1, int(round(absence_fallback_s * sample_fps)))
    cuts = cut_frames or set()

    out = np.empty((m, 4), dtype=np.float64)
    valid_idx = np.flatnonzero(~np.isnan(raw_cx))
    if valid_idx.size > 0:
        first = int(valid_idx[0])
        cur_x = float(raw_cx[first])
        cur_y = float(raw_cy[first]) if not np.isnan(raw_cy[first]) else center_y
    else:
        cur_x = center_x
        cur_y = center_y

    absent_count = 0
    for i in range(m):
        tx = raw_cx[i]
        ty = raw_cy[i]

        if i in cuts:
            # Snap immediately on hard scene cuts instead of panning across empty space
            absent_count = 0
            if not np.isnan(tx):
                cur_x = float(tx)
                cur_y = float(ty) if not np.isnan(ty) else center_y
            else:
                cur_x = center_x
                cur_y = center_y
        elif np.isnan(tx):
            absent_count += 1
            if absent_count >= max_absent_samples:
                target_x = center_x
                target_y = center_y
            else:
                target_x = cur_x
                target_y = cur_y
            cur_x = cur_x + alpha * (target_x - cur_x)
            cur_y = cur_y + alpha * (target_y - cur_y)
        else:
            absent_count = 0
            cand_x = float(tx)
            cand_y = float(ty) if not np.isnan(ty) else cur_y
            target_x = cand_x if abs(cand_x - cur_x) > deadzone_px else cur_x
            target_y = cand_y if abs(cand_y - cur_y) > deadzone_px else cur_y
            cur_x = cur_x + alpha * (target_x - cur_x)
            cur_y = cur_y + alpha * (target_y - cur_y)

        half_w = base_cw / 2.0
        half_h = base_ch / 2.0
        out[i, 0] = min(max(cur_x, half_w), float(src_w) - half_w)
        out[i, 1] = min(max(cur_y, half_h), float(src_h) - half_h)
        out[i, 2] = base_cw
        out[i, 3] = base_ch

    return out


def _is_debug_overlay_enabled() -> bool:
    return os.environ.get("DEBUG_ASD_OVERLAY", "").strip().lower() in ("1", "true", "yes")


def render_debug_asd_overlay(
    frames_bgr: list[np.ndarray],
    tracks: list[FaceTrack],
    sampled_path: np.ndarray,
    chosen_ids: list[int | None],
    cut_frames: set[int],
    src_w: int,
    src_h: int,
    dec_w: int,
    dec_h: int,
    dst_path: Path,
    sample_fps: float = 25.0,
) -> Path | None:
    """Render an annotated diagnostic video showing face boxes, Light-ASD scores, and 9:16 crop."""
    if not frames_bgr:
        return None
    sx = dec_w / max(1, src_w)
    sy = dec_h / max(1, src_h)

    per_frame: list[list[tuple[FaceTrack, FaceDetection, float]]] = [[] for _ in range(len(frames_bgr))]
    for tr in tracks:
        for f_idx, box in zip(tr.frames, tr.boxes, strict=True):
            if 0 <= f_idx < len(frames_bgr):
                win_scores = [tr.scores[k] for k in range(f_idx - 2, f_idx + 3) if k in tr.scores]
                score = float(np.mean(win_scores)) if win_scores else -1.0
                per_frame[f_idx].append((tr, box, score))

    dst_path.parent.mkdir(parents=True, exist_ok=True)
    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    writer = cv2.VideoWriter(str(dst_path), fourcc, sample_fps, (dec_w, dec_h))
    if not writer.isOpened():
        return None

    try:
        for i, frame in enumerate(frames_bgr):
            canvas = frame.copy()
            active_id = chosen_ids[i] if i < len(chosen_ids) else None

            for tr, box, score in per_frame[i]:
                x1 = int(round(box.x * sx))
                y1 = int(round(box.y * sy))
                x2 = int(round((box.x + box.w) * sx))
                y2 = int(round((box.y + box.h) * sy))
                is_active = (tr.track_id == active_id) or (score >= 0.0 and active_id is None)
                color = (0, 220, 0) if is_active else (40, 40, 230)
                cv2.rectangle(canvas, (x1, y1), (x2, y2), color, 2)
                label = f"ID {tr.track_id}: {score:+.2f}"
                cv2.putText(
                    canvas,
                    label,
                    (x1, max(16, y1 - 6)),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.5,
                    color,
                    1,
                    cv2.LINE_AA,
                )

            if i < len(sampled_path):
                cx, cy, cw, ch = sampled_path[i]
                rx1 = int(round((cx - cw * 0.5) * sx))
                ry1 = int(round((cy - ch * 0.5) * sy))
                rx2 = int(round((cx + cw * 0.5) * sx))
                ry2 = int(round((cy + ch * 0.5) * sy))
                cv2.rectangle(canvas, (rx1, ry1), (rx2, ry2), (0, 220, 255), 2)

            if i in cut_frames:
                cv2.putText(canvas, "CUT", (12, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 220, 255), 2, cv2.LINE_AA)

            writer.write(canvas)
    finally:
        writer.release()

    logger.info("Saved Light-ASD debug overlay video: %s", dst_path)
    return dst_path


def build_speaker_camera_path(
    ffmpeg_path: Path,
    models_dir: Path,
    video: VideoInfo,
    t0: float,
    t1: float,
    aspect: str,
    fps: float = 30.0,
    audio: AudioFeatures | None = None,
    cancel: CancelToken | None = None,
    on_progress: Callable[[float, str], None] | None = None,
    debug_dst: Path | None = None,
) -> np.ndarray | None:
    """Build a per-frame (N, 4) [cx, cy, cw, ch] Light-ASD active-speaker camera path.

    Decodes the clip at exact 25 FPS synchronized with 16 kHz mono MFCC audio, detects
    hard scene cuts, scores tracked faces with Light-ASD, and maps the smoothed 9:16
    crop coordinates back to the output frame rate.
    """
    dur = max(0.05, t1 - t0)
    eff_fps = fps if fps > 0 else (video.fps if video.fps > 0 else 30.0)
    n_frames = max(1, int(round(dur * eff_fps)))
    ratio = ASPECTS.get(aspect) or (9, 16)
    aspect_f = ratio[0] / ratio[1]

    if on_progress is not None:
        on_progress(0.05, "Preparing speaker focus…")
    weight_path = ensure_light_asd_weights(models_dir=models_dir)
    if weight_path is None:
        return None
    if cancel is not None:
        cancel.raise_if_cancelled()

    # 1. Decode video at exact 25 FPS & extract synchronized 16 kHz mono MFCCs
    frames_bgr, dec_w, dec_h = _decode_clip_frames_25fps(
        ffmpeg_path=ffmpeg_path,
        src=video.path,
        t0=t0,
        dur=dur,
        src_w=video.width,
        src_h=video.height,
        cancel=cancel,
    )
    if not frames_bgr:
        return None

    sample_fps = 25.0
    n_samples = len(frames_bgr)
    sample_times = t0 + np.arange(n_samples, dtype=np.float64) / sample_fps

    audio_mfcc = np.zeros((0, 13), dtype=np.float32)
    speech_active = np.ones(n_samples, dtype=bool) if video.has_audio else np.zeros(n_samples, dtype=bool)
    if video.has_audio:
        audio_mfcc = _extract_clip_audio_mfcc(ffmpeg_path, video.path, t0, dur, cancel=cancel)
        if audio is not None and audio.rms_db.size > 0 and audio.hop_s > 0:
            idx = np.clip(np.round(sample_times / audio.hop_s).astype(int), 0, audio.rms_db.size - 1)
            speech_active = ~audio.silent[idx] if audio.silent.size == audio.rms_db.size else (audio.rms_db[idx] > -38.0)

    # 2. Convert to grayscale, detect scene cuts, and detect/crop faces per frame
    gray_frames = [cv2.cvtColor(f, cv2.COLOR_BGR2GRAY) for f in frames_bgr]
    cut_frames = detect_scene_cuts(gray_frames, sample_fps=sample_fps)

    backend, detector = _create_face_detector(models_dir)
    detections_per_frame: list[list[FaceDetection]] = []
    crops_per_frame: list[list[np.ndarray]] = []
    sx = dec_w / max(1, video.width)
    sy = dec_h / max(1, video.height)

    for i, (f_bgr, f_gray) in enumerate(zip(frames_bgr, gray_frames, strict=True)):
        if cancel is not None and (i % 10 == 0):
            cancel.raise_if_cancelled()
        dets = _detect_faces_frame(backend, detector, f_bgr, f_gray, video.width, video.height)
        crops = [_crop_face_112(f_gray, d, sx, sy) for d in dets]
        detections_per_frame.append(dets)
        crops_per_frame.append(crops)
        if on_progress is not None and (i % 15 == 0 or i == n_samples - 1):
            on_progress(0.10 + 0.60 * ((i + 1) / n_samples), "Detecting speakers…")

    tracks = link_face_tracks(
        detections_per_frame,
        crops_per_frame,
        sample_fps=sample_fps,
        src_w=video.width,
        cut_frames=cut_frames,
    )

    # 3. Run Light-ASD audio-visual scoring
    if tracks and audio_mfcc.size > 0 and video.has_audio:
        if on_progress is not None:
            on_progress(0.75, "Focusing active speaker…")
        device = select_torch_device()
        asd_model = load_light_asd_model(weight_path, device)
        _score_tracks_with_light_asd(tracks, audio_mfcc, n_samples, asd_model, device, cancel=cancel)

    # 4. Select active speaker with cooldown & cut snapping, then smooth with deadzone + EMA
    raw_cx, raw_cy, raw_bh, chosen_ids = select_active_speaker_series(
        tracks=tracks,
        n_samples=n_samples,
        sample_fps=sample_fps,
        speech_active=speech_active,
        cut_frames=cut_frames,
    )
    sampled_path = smooth_speaker_targets(
        raw_cx=raw_cx,
        raw_cy=raw_cy,
        raw_bh=raw_bh,
        sample_fps=sample_fps,
        src_w=video.width,
        src_h=video.height,
        aspect=aspect_f,
        cut_frames=cut_frames,
    )

    if _is_debug_overlay_enabled():
        target_debug = debug_dst or (Path(tempfile.gettempdir()) / f"vvc_debug_asd_{int(t0)}.mp4")
        render_debug_asd_overlay(
            frames_bgr=frames_bgr,
            tracks=tracks,
            sampled_path=sampled_path,
            chosen_ids=chosen_ids,
            cut_frames=cut_frames,
            src_w=video.width,
            src_h=video.height,
            dec_w=dec_w,
            dec_h=dec_h,
            dst_path=target_debug,
            sample_fps=sample_fps,
        )

    # 5. Map 25 FPS crop coordinates cleanly to output video frame timestamps
    frame_times = t0 + np.arange(n_frames, dtype=np.float64) / eff_fps
    out_path = np.empty((n_frames, 4), dtype=np.float64)
    for col in range(4):
        out_path[:, col] = np.interp(frame_times, sample_times, sampled_path[:, col])

    if on_progress is not None:
        on_progress(1.0, "Speaker focus ready")

    return out_path
