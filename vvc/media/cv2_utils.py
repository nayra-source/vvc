"""OpenCV initialization helpers that suppress noisy C++ DNN warnings across platforms."""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any


def suppress_opencv_warnings() -> None:
    """Suppress OpenCV C++ INFO/WARN logs (e.g. OpenCV 5 setPreferableTarget warnings)."""
    os.environ.setdefault("OPENCV_LOG_LEVEL", "ERROR")
    try:
        import cv2
    except Exception:
        return

    try:
        utils = getattr(cv2, "utils", None)
        cv_logging = getattr(utils, "logging", None)
        if cv_logging is not None and hasattr(cv_logging, "setLogLevel"):
            level = getattr(cv_logging, "LOG_LEVEL_ERROR", 3)
            cv_logging.setLogLevel(level)
        elif hasattr(cv2, "setLogLevel"):
            cv2.setLogLevel(3)
    except Exception:
        pass


def _cuda_dnn_available(cv2: Any) -> bool:
    """Return True only on Windows/Linux when OpenCV CUDA DNN backend is verified available."""
    if sys.platform == "darwin":
        return False
    try:
        cuda_mod = getattr(cv2, "cuda", None)
        if cuda_mod is None or not hasattr(cuda_mod, "getCudaEnabledDeviceCount"):
            return False
        return int(cuda_mod.getCudaEnabledDeviceCount()) > 0
    except Exception:
        return False


def create_yunet_detector(
    model_path: Path | str,
    input_size: tuple[int, int],
    score_threshold: float = 0.55,
    nms_threshold: float = 0.3,
    top_k: int = 5000,
) -> Any:
    """Create a cv2.FaceDetectorYN instance with suppressed warnings and safe backend selection."""
    suppress_opencv_warnings()
    import cv2

    kwargs: dict[str, Any] = {
        "model": str(model_path),
        "config": "",
        "input_size": input_size,
        "score_threshold": score_threshold,
        "nms_threshold": nms_threshold,
        "top_k": top_k,
    }
    if _cuda_dnn_available(cv2):
        dnn_mod = getattr(cv2, "dnn", None)
        if dnn_mod is not None:
            backend_id = getattr(dnn_mod, "DNN_BACKEND_CUDA", None)
            target_id = getattr(dnn_mod, "DNN_TARGET_CUDA", None)
            if backend_id is not None and target_id is not None:
                kwargs["backend_id"] = backend_id
                kwargs["target_id"] = target_id

    return cv2.FaceDetectorYN.create(**kwargs)
