from __future__ import annotations

import collections
import logging
import math
from pathlib import Path

import cv2
import numpy as np
import requests

from vvc.core.events import CancelToken, LogFn, ProgressFn
from vvc.media.tracking import Detection, PersonTracker, SubjectSelector, detect_people_hog
from vvc.models import VideoInfo, VisualFeatures

logger = logging.getLogger("vvc.analysis.visual")

YUNET_URL = (
    "https://github.com/opencv/opencv_zoo/raw/main/models/"
    "face_detection_yunet/face_detection_yunet_2023mar.onnx"
)
YUNET_NAME = "face_detection_yunet_2023mar.onnx"


def clamp01(x: float) -> float:
    return float(min(1.0, max(0.0, x)))


def norm(x: float, lo: float, hi: float) -> float:
    if hi == lo:
        return 0.0
    return clamp01((x - lo) / (hi - lo))


def ensure_yunet(models_dir: Path, assets: Path, log: LogFn | None = None) -> Path | None:
    """Locate YuNet ONNX face detection model in assets or models_dir, downloading once if needed.

    Never raises; logs and returns None on any failure.
    """
    # 1. Check in assets directory
    asset_file = assets / YUNET_NAME
    if asset_file.is_file() and asset_file.stat().st_size > 100_000:
        return asset_file

    # 2. Check in models directory
    model_file = models_dir / YUNET_NAME
    if model_file.is_file() and model_file.stat().st_size > 100_000:
        return model_file

    # 3. Attempt single download to models_dir
    models_dir.mkdir(parents=True, exist_ok=True)
    part_file = models_dir / f"{YUNET_NAME}.part"
    if log is not None:
        log(f"Downloading YuNet face detection model from '{YUNET_URL}'...")

    try:
        resp = requests.get(YUNET_URL, timeout=20.0, stream=True)
        resp.raise_for_status()

        with open(part_file, "wb") as f:
            for chunk in resp.iter_content(chunk_size=65536):
                if chunk:
                    f.write(chunk)

        if part_file.stat().st_size < 100_000:
            part_file.unlink(missing_ok=True)
            if log is not None:
                log("YuNet download failed: file is smaller than expected (<100 KB).")
            return None

        part_file.replace(model_file)
        if log is not None:
            log("YuNet model downloaded successfully.")
        return model_file
    except Exception as exc:
        part_file.unlink(missing_ok=True)
        if log is not None:
            log(f"Notice: YuNet model download skipped/failed ({exc}). Falling back to Haar cascade.")
        return None


def analyze_visual(
    video: Path,
    info: VideoInfo,
    models_dir: Path,
    assets: Path,
    cancel: CancelToken,
    on_progress: ProgressFn | None = None,
    log: LogFn | None = None,
) -> VisualFeatures:
    """Analyze video sequentially for motion, scene cuts, and face presence/geometry."""
    cancel.raise_if_cancelled()

    cap = cv2.VideoCapture(str(video))
    if not cap.isOpened():
        logger.warning(f"Failed to open video file '{video}' with cv2.")
        return VisualFeatures(
            step_s=0.25,
            duration=info.duration,
            frame_w=info.width,
            frame_h=info.height,
            motion=np.zeros(0, dtype=np.float32),
            cuts=[],
            face_cx=np.zeros(0, dtype=np.float32),
            face_cy=np.zeros(0, dtype=np.float32),
            face_w=np.zeros(0, dtype=np.float32),
            face_h=np.zeros(0, dtype=np.float32),
            face_backend="none",
        )

    fps = info.fps if info.fps > 0 else float(cap.get(cv2.CAP_PROP_FPS) or 30.0)
    if fps <= 0 or math.isnan(fps):
        fps = 30.0

    # Sample every 2 to 3 frames (~10 Hz) on ~640px wide frames
    frame_step = max(2, min(3, int(round(fps / 10.0))))
    step_s = frame_step / fps
    total_sec = max(info.duration, 0.1)

    tracker = PersonTracker(max_missed=6)
    selector = SubjectSelector(fps=1.0 / step_s, min_dwell_s=1.5, margin=1.3, confirm_s=0.5)

    # 1. Initialize face detector backend
    face_backend = "none"
    yunet_detector = None
    haar_cascade = None

    yunet_path = ensure_yunet(models_dir=models_dir, assets=assets, log=log)
    if yunet_path is not None and hasattr(cv2, "FaceDetectorYN"):
        try:
            yunet_detector = cv2.FaceDetectorYN.create(
                model=str(yunet_path),
                config="",
                input_size=(320, 180),
                score_threshold=0.7,
                nms_threshold=0.3,
            )
            face_backend = "yunet"
        except Exception as exc:
            logger.warning(f"Failed to initialize YuNet: {exc}")

    if face_backend == "none":
        try:
            cv2_data = getattr(cv2, "data", None)
            haar_path = getattr(cv2_data, "haarcascades", "") + "haarcascade_frontalface_default.xml"
            haar_cascade = cv2.CascadeClassifier(haar_path)
            if not haar_cascade.empty():
                face_backend = "haar"
        except Exception as exc:
            logger.warning(f"Failed to initialize Haar cascade: {exc}")

    motions_list: list[float] = []
    cuts_list: list[float] = []
    face_cx_list: list[float] = []
    face_cy_list: list[float] = []
    face_w_list: list[float] = []
    face_h_list: list[float] = []

    prev_gray: np.ndarray | None = None
    prev_hist: np.ndarray | None = None
    motion_history: collections.deque[float] = collections.deque(maxlen=15)

    frame_idx = 0
    sample_count = 0

    try:
        while True:
            if (frame_idx % 20) == 0:
                cancel.raise_if_cancelled()

            # Sequential reading: grab skipped frames, retrieve sample frames
            if (frame_idx % frame_step) != 0:
                if not cap.grab():
                    break
                frame_idx += 1
                continue

            ret, frame = cap.read()
            if not ret or frame is None:
                break

            current_time = frame_idx / fps
            frame_idx += 1
            sample_count += 1

            # Rotation correction based on container metadata
            if info.rotation == 90:
                frame = cv2.rotate(frame, cv2.ROTATE_90_CLOCKWISE)
            elif info.rotation == 180:
                frame = cv2.rotate(frame, cv2.ROTATE_180)
            elif info.rotation == 270:
                frame = cv2.rotate(frame, cv2.ROTATE_90_COUNTERCLOCKWISE)

            h, w = frame.shape[:2]
            # Downscale to ~640px wide for fast, accurate detection
            target_w = min(640, w)
            if target_w < w:
                target_h = max(1, int(round(h * (target_w / w))))
                small_frame = cv2.resize(frame, (target_w, target_h), interpolation=cv2.INTER_AREA)
            else:
                small_frame = frame
                target_h = h

            gray = cv2.cvtColor(small_frame, cv2.COLOR_BGR2GRAY)

            # Motion estimation
            if prev_gray is not None and prev_gray.shape == gray.shape:
                diff = np.abs(gray.astype(np.float32) - prev_gray.astype(np.float32)) / 255.0
                mean_diff = float(np.mean(diff))
                motion_val = min(1.0, mean_diff / 0.25)
            else:
                motion_val = 0.0

            motions_list.append(motion_val)
            motion_history.append(motion_val)

            # Scene cut detection
            hsv = cv2.cvtColor(small_frame, cv2.COLOR_BGR2HSV)
            hist = cv2.calcHist([hsv], [0, 1], None, [16, 16], [0, 180, 0, 256])
            cv2.normalize(hist, hist, 0, 1, cv2.NORM_MINMAX)

            is_cut = False
            if prev_hist is not None:
                corr = float(cv2.compareHist(prev_hist, hist, cv2.HISTCMP_CORREL))
                med_motion = float(np.median(motion_history)) if motion_history else 0.05
                if corr < 0.55 or (motion_val > max(3.0 * med_motion, 0.2)):
                    is_cut = True

            if is_cut:
                if not cuts_list or (current_time - cuts_list[-1] >= 0.5):
                    cuts_list.append(current_time)

            prev_gray = gray
            prev_hist = hist

            # Multi-subject detection + tracking + sticky main-subject selection
            dets: list[Detection] = []
            if face_backend == "yunet" and yunet_detector is not None:
                try:
                    yunet_detector.setInputSize((target_w, target_h))
                    _, faces = yunet_detector.detect(small_frame)
                    if faces is not None and len(faces) > 0:
                        for f in faces:
                            bx, by, bw, bh = float(f[0]), float(f[1]), float(f[2]), float(f[3])
                            # YuNet landmarks: nose (8,9), mouth-right (10,11), mouth-left (12,13)
                            mouth_width = abs(float(f[12]) - float(f[10])) / max(bw, 1.0)
                            speak_est = clamp01((mouth_width - 0.28) * 3.0)
                            dets.append(
                                Detection(
                                    cx=clamp01((bx + bw * 0.5) / target_w),
                                    cy=clamp01((by + bh * 0.5) / target_h),
                                    w=clamp01(bw / target_w),
                                    h=clamp01(bh / target_h),
                                    speaking=speak_est,
                                )
                            )
                except Exception:
                    pass
            elif face_backend == "haar" and haar_cascade is not None:
                try:
                    faces = haar_cascade.detectMultiScale(
                        gray,
                        scaleFactor=1.1,
                        minNeighbors=4,
                        minSize=(24, 24),
                    )
                    for f in faces:
                        bx, by, bw, bh = float(f[0]), float(f[1]), float(f[2]), float(f[3])
                        dets.append(
                            Detection(
                                cx=clamp01((bx + bw * 0.5) / target_w),
                                cy=clamp01((by + bh * 0.5) / target_h),
                                w=clamp01(bw / target_w),
                                h=clamp01(bh / target_h),
                            )
                        )
                except Exception:
                    pass

            # Wide-shot person fallback when no face is detected (every 2nd sample for speed)
            if not dets and (sample_count % 2) == 1:
                try:
                    dets = detect_people_hog(small_frame)
                except Exception:
                    dets = []

            tracks = tracker.update(dets)
            chosen, speaker_cut = selector.pick(sample_count, tracks)
            if speaker_cut and (not cuts_list or (current_time - cuts_list[-1] >= 0.5)):
                cuts_list.append(current_time)

            if chosen is not None:
                face_cx_list.append(clamp01(chosen.cx))
                face_cy_list.append(clamp01(chosen.cy))
                face_w_list.append(clamp01(chosen.w))
                face_h_list.append(clamp01(chosen.h))
            else:
                face_cx_list.append(np.nan)
                face_cy_list.append(np.nan)
                face_w_list.append(np.nan)
                face_h_list.append(np.nan)

            if on_progress is not None and (sample_count % 10) == 0:
                frac = min(1.0, current_time / total_sec)
                on_progress(frac, f"{current_time:.1f}s / {total_sec:.1f}s")
    finally:
        cap.release()

    if on_progress is not None:
        on_progress(1.0, "Visual analysis complete")

    return VisualFeatures(
        step_s=step_s,
        duration=info.duration,
        frame_w=info.width,
        frame_h=info.height,
        motion=np.array(motions_list, dtype=np.float32),
        cuts=cuts_list,
        face_cx=np.array(face_cx_list, dtype=np.float32),
        face_cy=np.array(face_cy_list, dtype=np.float32),
        face_w=np.array(face_w_list, dtype=np.float32),
        face_h=np.array(face_h_list, dtype=np.float32),
        face_backend=face_backend,
    )


def window_visual_score(feats: VisualFeatures, t0: float, t1: float) -> float:
    """Compute visual dynamics score (0..100) for time window [t0, t1].

    Weights:
      0.30 * motion (0.01..0.12)
      0.25 * scene cut rate (3..20 cuts/min)
      0.25 * face presence ratio
      0.20 * closeup ratio (face_h >= 0.20 or face area >= 0.04)
    """
    dur = max(t1 - t0, 1e-3)
    if feats.motion.size == 0 or feats.step_s <= 0:
        return 0.0

    i0 = max(0, int(math.floor(t0 / feats.step_s)))
    i1 = min(feats.motion.size, max(i0 + 1, int(math.ceil(t1 / feats.step_s))))

    sub_motion = feats.motion[i0:i1]
    if sub_motion.size == 0:
        return 0.0

    # 1. Motion points
    mean_motion = float(np.mean(sub_motion))
    motion_pts = norm(mean_motion, 0.02, 0.40)

    # 2. Cut points (cuts within [t0, t1])
    cuts_in_window = sum(1 for c in feats.cuts if t0 <= c <= t1)
    cuts_per_min = cuts_in_window / (dur / 60.0)
    cut_pts = norm(cuts_per_min, 3.0, 20.0)

    # 3. Face presence and closeups (only evaluated on frames where face detector was run)
    sub_face_h = feats.face_h[i0:i1]
    valid_face_frames = ~np.isnan(sub_face_h)
    eval_count = int(np.sum(valid_face_frames))

    if eval_count > 0:
        face_detected_mask = sub_face_h[valid_face_frames] > 0.02
        face_pts = float(np.sum(face_detected_mask)) / eval_count

        # Closeup: face_h >= 0.20 or face_area >= 0.04
        sub_face_w = feats.face_w[i0:i1][valid_face_frames]
        closeups = (sub_face_h[valid_face_frames] >= 0.20) | (
            sub_face_h[valid_face_frames] * sub_face_w >= 0.04
        )
        close_pts = float(np.sum(closeups)) / eval_count
    else:
        face_pts = 0.0
        close_pts = 0.0

    score = 0.30 * motion_pts + 0.25 * cut_pts + 0.25 * face_pts + 0.20 * close_pts
    return round(100.0 * clamp01(score), 1)
