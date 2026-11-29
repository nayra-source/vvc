from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
from pathlib import Path
from typing import Any

import numpy as np

from vvc.config import PIPELINE_VERSION
from vvc.models import (
    AnalysisResult,
    AudioFeatures,
    Segment,
    Transcript,
    VideoInfo,
    VisualFeatures,
    Word,
)


def result_to_dict(result: AnalysisResult) -> dict[str, Any]:
    """Serialize metadata portions of AnalysisResult to a JSON-compatible dictionary."""
    return {
        "pipeline_version": result.pipeline_version,
        "whisper_model": result.whisper_model,
        "language_hint": result.language_hint,
        "created_at": result.created_at,
        "video": {
            "path": str(result.video.path),
            "duration": float(result.video.duration),
            "width": int(result.video.width),
            "height": int(result.video.height),
            "fps": float(result.video.fps),
            "video_codec": str(result.video.video_codec),
            "audio_codec": str(result.video.audio_codec) if result.video.audio_codec else None,
            "has_audio": bool(result.video.has_audio),
            "size_bytes": int(result.video.size_bytes),
            "bit_rate": int(result.video.bit_rate),
            "rotation": int(result.video.rotation),
        },
        "transcript": {
            "language": str(result.transcript.language),
            "segments": [
                {
                    "text": str(seg.text),
                    "start": float(seg.start),
                    "end": float(seg.end),
                    "words": [
                        {
                            "text": str(w.text),
                            "start": float(w.start),
                            "end": float(w.end),
                            "prob": float(w.prob),
                        }
                        for w in seg.words
                    ],
                }
                for seg in result.transcript.segments
            ],
        },
        "audio": {
            "hop_s": float(result.audio.hop_s),
            "duration": float(result.audio.duration),
        },
        "visual": {
            "step_s": float(result.visual.step_s),
            "duration": float(result.visual.duration),
            "frame_w": int(result.visual.frame_w),
            "frame_h": int(result.visual.frame_h),
            "cuts": [float(c) for c in result.visual.cuts],
            "face_backend": str(result.visual.face_backend),
        },
    }


def result_from_dict(
    meta: dict[str, Any],
    arrays: dict[str, np.ndarray],
) -> AnalysisResult:
    """Reconstruct an AnalysisResult from metadata and loaded numpy array archives."""
    v_dict = meta["video"]
    video = VideoInfo(
        path=Path(v_dict["path"]),
        duration=float(v_dict["duration"]),
        width=int(v_dict["width"]),
        height=int(v_dict["height"]),
        fps=float(v_dict["fps"]),
        video_codec=str(v_dict["video_codec"]),
        audio_codec=v_dict["audio_codec"],
        has_audio=bool(v_dict["has_audio"]),
        size_bytes=int(v_dict["size_bytes"]),
        bit_rate=int(v_dict.get("bit_rate", 0)),
        rotation=int(v_dict.get("rotation", 0)),
    )

    t_dict = meta["transcript"]
    segments: list[Segment] = []
    for s in t_dict["segments"]:
        words = [
            Word(
                text=str(w["text"]),
                start=float(w["start"]),
                end=float(w["end"]),
                prob=float(w.get("prob", 1.0)),
            )
            for w in s.get("words", [])
        ]
        segments.append(
            Segment(
                text=str(s["text"]),
                start=float(s["start"]),
                end=float(s["end"]),
                words=words,
            )
        )
    transcript = Transcript(language=str(t_dict["language"]), segments=segments)

    a_dict = meta["audio"]
    audio = AudioFeatures(
        hop_s=float(a_dict["hop_s"]),
        duration=float(a_dict["duration"]),
        rms_db=arrays["audio_rms_db"],
        silent=arrays["audio_silent"].astype(bool),
        spikes=arrays["audio_spikes"].astype(bool),
        onset=arrays["audio_onset"],
    )

    vis_dict = meta["visual"]
    visual = VisualFeatures(
        step_s=float(vis_dict["step_s"]),
        duration=float(vis_dict["duration"]),
        frame_w=int(vis_dict["frame_w"]),
        frame_h=int(vis_dict["frame_h"]),
        motion=arrays["visual_motion"],
        cuts=[float(c) for c in vis_dict["cuts"]],
        face_cx=arrays["visual_face_cx"],
        face_cy=arrays["visual_face_cy"],
        face_w=arrays["visual_face_w"],
        face_h=arrays["visual_face_h"],
        face_backend=str(vis_dict["face_backend"]),
    )

    return AnalysisResult(
        video=video,
        transcript=transcript,
        audio=audio,
        visual=visual,
        whisper_model=str(meta["whisper_model"]),
        language_hint=meta.get("language_hint"),
        pipeline_version=int(meta["pipeline_version"]),
        created_at=float(meta["created_at"]),
    )


class AnalysisCache:
    """Disk cache for AnalysisResult entries, keyed by video path, file metadata, model, and language."""

    def __init__(self, cache_dir: Path) -> None:
        self._analysis_dir = cache_dir / "analysis"
        self._analysis_dir.mkdir(parents=True, exist_ok=True)

    def key(self, video: Path, whisper_model: str, language: str | None) -> str:
        """Compute SHA-1 hash from resolved path, size, mtime_ns, whisper_model, language, and pipeline version."""
        try:
            resolved = video.resolve()
            st = resolved.stat()
            size = st.st_size
            mtime_ns = st.st_mtime_ns
        except OSError:
            resolved = video
            size = 0
            mtime_ns = 0

        lang_tag = language if language else "auto"
        seed = f"{resolved}:{size}:{mtime_ns}:{whisper_model}:{lang_tag}:{PIPELINE_VERSION}"
        return hashlib.sha1(seed.encode("utf-8")).hexdigest()

    def load(self, video: Path, whisper_model: str, language: str | None) -> AnalysisResult | None:
        """Load AnalysisResult from cache. Returns None on cache miss, corruption, or version mismatch."""
        try:
            entry_key = self.key(video, whisper_model, language)
            entry_dir = self._analysis_dir / entry_key
            meta_path = entry_dir / "meta.json"
            npz_path = entry_dir / "arrays.npz"

            if not meta_path.is_file() or not npz_path.is_file():
                return None

            meta_raw = json.loads(meta_path.read_text(encoding="utf-8"))
            if not isinstance(meta_raw, dict):
                return None

            if meta_raw.get("pipeline_version") != PIPELINE_VERSION:
                return None

            with np.load(npz_path) as npz:
                arrays = {k: npz[k] for k in npz.files}

            return result_from_dict(meta_raw, arrays)
        except Exception:
            return None

    def save(self, result: AnalysisResult, language: str | None) -> None:
        """Atomically save AnalysisResult (meta.json + arrays.npz) to cache directory."""
        entry_key = self.key(result.video.path, result.whisper_model, language)
        target_dir = self._analysis_dir / entry_key

        temp_dir = Path(tempfile.mkdtemp(dir=self._analysis_dir))
        try:
            meta_dict = result_to_dict(result)
            (temp_dir / "meta.json").write_text(json.dumps(meta_dict, indent=2), encoding="utf-8")

            np.savez_compressed(
                temp_dir / "arrays.npz",
                audio_rms_db=result.audio.rms_db,
                audio_silent=result.audio.silent,
                audio_spikes=result.audio.spikes,
                audio_onset=result.audio.onset,
                visual_motion=result.visual.motion,
                visual_face_cx=result.visual.face_cx,
                visual_face_cy=result.visual.face_cy,
                visual_face_w=result.visual.face_w,
                visual_face_h=result.visual.face_h,
            )

            if target_dir.exists():
                shutil.rmtree(target_dir, ignore_errors=True)

            temp_dir.replace(target_dir)
        except Exception:
            shutil.rmtree(temp_dir, ignore_errors=True)
            raise

    def clear_all(self) -> int:
        """Alias for clear(). Remove all cached analysis entries."""
        return self.clear()

    def clear(self) -> int:
        """Remove all cached analysis entries. Returns the number of removed entries."""
        count = 0
        if not self._analysis_dir.exists():
            return 0

        for child in self._analysis_dir.iterdir():
            if child.is_dir():
                shutil.rmtree(child, ignore_errors=True)
                count += 1
            elif child.is_file():
                child.unlink(missing_ok=True)
        return count

    def size_bytes(self) -> int:
        """Calculate total size of all cache files in bytes."""
        total = 0
        if not self._analysis_dir.exists():
            return 0

        for p in self._analysis_dir.rglob("*"):
            if p.is_file():
                try:
                    total += p.stat().st_size
                except OSError:
                    pass
        return total
