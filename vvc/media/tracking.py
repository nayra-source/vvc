from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np


def ort_providers() -> list[str]:
    """Return available ONNX Runtime execution providers in priority order, ending with CPU."""
    try:
        import onnxruntime as ort

        avail = set(ort.get_available_providers())
    except Exception:
        return ["CPUExecutionProvider"]

    pref = [
        "CoreMLExecutionProvider",
        "CUDAExecutionProvider",
        "DmlExecutionProvider",
        "CPUExecutionProvider",
    ]
    chosen = [p for p in pref if p in avail]
    return chosen if chosen else ["CPUExecutionProvider"]


@dataclass
class Detection:
    """Single-frame subject bounding box in normalized [0..1] coordinates."""
    cx: float
    cy: float
    w: float
    h: float
    speaking: float = 0.0  # 0..1 mouth/voice activity score


@dataclass
class Track:
    """Tracked person/face across frames with velocity state."""
    id: int
    cx: float
    cy: float
    w: float
    h: float
    vx: float = 0.0
    vy: float = 0.0
    speaking: float = 0.0
    age: int = 1
    missed: int = 0

    @property
    def area(self) -> float:
        return max(0.0, self.w * self.h)

    @property
    def center(self) -> float:
        # 1.0 at horizontal center (0.5), 0.0 at edges
        return max(0.0, 1.0 - 2.0 * abs(self.cx - 0.5))


def _iou(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    ax1, ay1 = a[0] - a[2] / 2.0, a[1] - a[3] / 2.0
    ax2, ay2 = a[0] + a[2] / 2.0, a[1] + a[3] / 2.0
    bx1, by1 = b[0] - b[2] / 2.0, b[1] - b[3] / 2.0
    bx2, by2 = b[0] + b[2] / 2.0, b[1] + b[3] / 2.0

    ix1, iy1 = max(ax1, bx1), max(ay1, by1)
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    iw, ih = max(0.0, ix2 - ix1), max(0.0, iy2 - iy1)
    inter = iw * ih
    if inter <= 0.0:
        return 0.0
    union = a[2] * a[3] + b[2] * b[3] - inter
    return inter / union if union > 0.0 else 0.0


class PersonTracker:
    """Lightweight IoU + constant-velocity Kalman-style multi-subject tracker."""

    def __init__(self, max_missed: int = 6, iou_thresh: float = 0.15) -> None:
        self.max_missed = max_missed
        self.iou_thresh = iou_thresh
        self._next_id = 1
        self._tracks: list[Track] = []

    def update(self, detections: list[Detection]) -> list[Track]:
        # Predict step: advance each track by its velocity
        for t in self._tracks:
            t.cx += t.vx
            t.cy += t.vy
            t.missed += 1

        used_dets: set[int] = set()
        for t in self._tracks:
            best_idx = -1
            best_score = -1.0
            t_box = (t.cx, t.cy, t.w, t.h)
            for di, det in enumerate(detections):
                if di in used_dets:
                    continue
                iou = _iou(t_box, (det.cx, det.cy, det.w, det.h))
                dist = ((t.cx - det.cx) ** 2 + (t.cy - det.cy) ** 2) ** 0.5
                if iou >= self.iou_thresh or dist < 0.14:
                    score = iou + max(0.0, 0.25 - dist)
                    if score > best_score:
                        best_score = score
                        best_idx = di

            if best_idx >= 0:
                det = detections[best_idx]
                used_dets.add(best_idx)
                # Alpha-beta / Kalman-like velocity update
                dx = det.cx - t.cx
                dy = det.cy - t.cy
                t.vx = 0.6 * t.vx + 0.4 * dx
                t.vy = 0.6 * t.vy + 0.4 * dy
                t.cx = det.cx
                t.cy = det.cy
                t.w = 0.7 * det.w + 0.3 * t.w
                t.h = 0.7 * det.h + 0.3 * t.h
                t.speaking = 0.5 * t.speaking + 0.5 * det.speaking
                t.age += 1
                t.missed = 0

        # Spawn new tracks for unmatched detections
        for di, det in enumerate(detections):
            if di not in used_dets:
                self._tracks.append(
                    Track(
                        id=self._next_id,
                        cx=det.cx,
                        cy=det.cy,
                        w=det.w,
                        h=det.h,
                        speaking=det.speaking,
                    )
                )
                self._next_id += 1

        # Prune expired tracks
        self._tracks = [t for t in self._tracks if t.missed <= self.max_missed]
        return [t for t in self._tracks if t.missed == 0 or t.age >= 2]


class SubjectSelector:
    """Sticky main-subject selector that prevents flickering between speakers."""

    def __init__(
        self,
        fps: float,
        min_dwell_s: float = 1.5,
        margin: float = 1.3,
        confirm_s: float = 0.5,
    ) -> None:
        self.fps = max(1.0, fps)
        self.margin = margin
        self.min_dwell = max(1, int(round(min_dwell_s * self.fps)))
        self.confirm = max(1, int(round(confirm_s * self.fps)))
        self.cur_id: int | None = None
        self.since = 0
        self.challenger: int | None = None
        self.chal_frames = 0

    @staticmethod
    def _score(t: Track, speaking_id: int | None) -> float:
        speak_bonus = 0.3 if (speaking_id is not None and t.id == speaking_id) else 0.15 * t.speaking
        return 0.5 * min(1.0, t.area * 4.0) + 0.2 * t.center + speak_bonus

    def pick(self, frame_idx: int, tracks: list[Track], speaking_id: int | None = None) -> tuple[Track | None, bool]:
        """Select the main subject track and indicate whether a hard speaker-switch cut occurred."""
        if not tracks:
            self.challenger, self.chal_frames = None, 0
            return None, False

        scores = {t.id: self._score(t, speaking_id) for t in tracks}
        best = max(scores, key=lambda tid: scores[tid])
        switched_far = False

        if self.cur_id not in scores:
            prev_track = None
            self.cur_id = best
            self.since = frame_idx
            self.challenger, self.chal_frames = None, 0
            _ = prev_track
        elif (
            best != self.cur_id
            and (frame_idx - self.since) >= self.min_dwell
            and scores[best] > self.margin * max(scores[self.cur_id], 1e-4)
        ):
            self.chal_frames = self.chal_frames + 1 if self.challenger == best else 1
            self.challenger = best
            if self.chal_frames >= self.confirm:
                old_t = next(t for t in tracks if t.id == self.cur_id)
                new_t = next(t for t in tracks if t.id == best)
                if abs(new_t.cx - old_t.cx) > 0.28:
                    switched_far = True
                self.cur_id = best
                self.since = frame_idx
                self.challenger, self.chal_frames = None, 0
        else:
            self.challenger, self.chal_frames = None, 0

        chosen = next(t for t in tracks if t.id == self.cur_id)
        return chosen, switched_far


_HOG: cv2.HOGDescriptor | None = None


def detect_people_hog(frame_bgr: np.ndarray) -> list[Detection]:
    """Fallback person detector using OpenCV built-in HOG people detector (0 extra model size)."""
    global _HOG
    if _HOG is None:
        hog = cv2.HOGDescriptor()
        hog.setSVMDetector(cv2.HOGDescriptor_getDefaultPeopleDetector())
        _HOG = hog

    h, w = frame_bgr.shape[:2]
    if w <= 0 or h <= 0:
        return []
    rects, weights = _HOG.detectMultiScale(frame_bgr, winStride=(8, 8), padding=(8, 8), scale=1.08)
    out: list[Detection] = []
    for (rx, ry, rw, rh), wt in zip(rects, weights, strict=False):
        if float(wt) < 0.45:
            continue
        # Focus on upper half / head-to-chest region for vertical framing
        cx = (rx + rw * 0.5) / w
        cy = (ry + rh * 0.28) / h
        out.append(Detection(cx=cx, cy=cy, w=rw / w, h=(rh * 0.55) / h, speaking=0.0))
    return out
