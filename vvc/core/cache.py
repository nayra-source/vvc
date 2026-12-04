from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
from dataclasses import asdict
from pathlib import Path
from typing import Any

import numpy as np

from vvc.config import PIPELINE_VERSION
from vvc.models import (
    AnalysisResult,
    AudioFeatures,
    ScoredClip,
    Segment,
    Transcript,
    VideoInfo,
    VisualFeatures,
    Word,
)


def _transcript_to_dict(transcript: Transcript) -> dict[str, Any]:
    return {
        "language": str(transcript.language),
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
            for seg in transcript.segments
        ],
    }


def _transcript_from_dict(t_dict: dict[str, Any]) -> Transcript:
    segments: list[Segment] = []
    for s in t_dict.get("segments", []):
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
    return Transcript(language=str(t_dict.get("language", "")), segments=segments)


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
        "transcript": _transcript_to_dict(result.transcript),
        "translations": {
            str(lang): _transcript_to_dict(tr)
            for lang, tr in (result.translations or {}).items()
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

    transcript = _transcript_from_dict(meta["transcript"])
    raw_translations = meta.get("translations") or {}
    translations: dict[str, Transcript] = {
        str(lang): _transcript_from_dict(tr_dict)
        for lang, tr_dict in raw_translations.items()
        if isinstance(tr_dict, dict)
    }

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
        translations=translations,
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
                existing_clips = target_dir / "clips.json"
                if existing_clips.is_file():
                    shutil.copy2(existing_clips, temp_dir / "clips.json")
                shutil.rmtree(target_dir, ignore_errors=True)

            temp_dir.replace(target_dir)
            self.purge_stale_versions()
        except Exception:
            shutil.rmtree(temp_dir, ignore_errors=True)
            raise

    def has_stale_version(self, video: Path) -> bool:
        """Return True if an older-pipeline-version cache entry exists for this video."""
        resolved = str(video.resolve())
        for entry in self._analysis_dir.iterdir():
            if not entry.is_dir():
                continue
            meta_path = entry / "meta.json"
            if not meta_path.is_file():
                continue
            try:
                meta_raw = json.loads(meta_path.read_text(encoding="utf-8"))
                if (
                    isinstance(meta_raw, dict)
                    and meta_raw.get("pipeline_version") != PIPELINE_VERSION
                    and isinstance(meta_raw.get("video"), dict)
                    and meta_raw["video"].get("path") == resolved
                ):
                    return True
            except Exception:
                continue
        return False

    def purge_stale_versions(self) -> int:
        """Delete cached analysis directories from older PIPELINE_VERSIONs."""
        removed = 0
        for entry in self._analysis_dir.iterdir():
            if not entry.is_dir():
                continue
            meta_path = entry / "meta.json"
            if not meta_path.is_file():
                continue
            try:
                meta_raw = json.loads(meta_path.read_text(encoding="utf-8"))
                if isinstance(meta_raw, dict) and meta_raw.get("pipeline_version") != PIPELINE_VERSION:
                    shutil.rmtree(entry, ignore_errors=True)
                    removed += 1
            except Exception:
                continue
        return removed

    def save_clips(
        self,
        video: Path,
        whisper_model: str,
        language: str | None,
        clips: list[ScoredClip],
    ) -> None:
        """Persist ranked/edited ScoredClip list alongside a cached AnalysisResult."""
        entry_dir = self._analysis_dir / self.key(video, whisper_model, language)
        if not entry_dir.is_dir():
            return
        payload = [asdict(c) for c in clips]
        tmp_path = entry_dir / "clips.json.tmp"
        dst_path = entry_dir / "clips.json"
        tmp_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        tmp_path.replace(dst_path)

    def _load_clips_from_dir(self, entry_dir: Path) -> list[ScoredClip] | None:
        clips_path = entry_dir / "clips.json"
        if not clips_path.is_file():
            return None
        try:
            raw = json.loads(clips_path.read_text(encoding="utf-8"))
            if not isinstance(raw, list):
                return None
            out: list[ScoredClip] = []
            for item in raw:
                if not isinstance(item, dict):
                    continue
                out.append(
                    ScoredClip(
                        id=int(item["id"]),
                        rank=int(item["rank"]),
                        start=float(item["start"]),
                        end=float(item["end"]),
                        final_score=int(item["final_score"]),
                        text_score=float(item["text_score"]),
                        audio_score=float(item["audio_score"]),
                        visual_score=float(item["visual_score"]),
                        sentiment=float(item["sentiment"]),
                        wpm=float(item["wpm"]),
                        boundary_quality=float(item["boundary_quality"]),
                        hook_text=str(item["hook_text"]),
                        text=str(item["text"]),
                        hook_mode=str(item.get("hook_mode", "heuristic")),
                        approved=bool(item.get("approved", True)),
                    )
                )
            return out
        except Exception:
            return None

    def load_clips(self, video: Path, whisper_model: str, language: str | None) -> list[ScoredClip] | None:
        """Load persisted clips.json for the given cache key, or None if missing."""
        entry_dir = self._analysis_dir / self.key(video, whisper_model, language)
        return self._load_clips_from_dir(entry_dir)

    def load_latest_for_video(
        self,
        video: Path,
        whisper_model: str,
        language: str | None,
    ) -> tuple[AnalysisResult, list[ScoredClip] | None] | None:
        """Load exact cached entry or the newest valid cached entry for the same video file."""
        exact = self.load(video, whisper_model, language)
        if exact is not None:
            return exact, self.load_clips(video, whisper_model, language)

        if not self._analysis_dir.is_dir():
            return None
        try:
            resolved_target = str(video.resolve())
        except OSError:
            resolved_target = str(video)

        best_created = -1.0
        best_dir: Path | None = None
        best_meta: dict[str, Any] | None = None

        for child in self._analysis_dir.iterdir():
            if not child.is_dir():
                continue
            meta_path = child / "meta.json"
            npz_path = child / "arrays.npz"
            if not meta_path.is_file() or not npz_path.is_file():
                continue
            try:
                meta_raw = json.loads(meta_path.read_text(encoding="utf-8"))
                if not isinstance(meta_raw, dict) or meta_raw.get("pipeline_version") != PIPELINE_VERSION:
                    continue
                v_path = str((meta_raw.get("video") or {}).get("path") or "")
                if not v_path:
                    continue
                try:
                    v_resolved = str(Path(v_path).resolve())
                except OSError:
                    v_resolved = v_path
                if v_resolved != resolved_target:
                    continue
                created = float(meta_raw.get("created_at") or 0.0)
                if created >= best_created:
                    best_created = created
                    best_dir = child
                    best_meta = meta_raw
            except Exception:
                continue

        if best_dir is None or best_meta is None:
            return None
        try:
            with np.load(best_dir / "arrays.npz") as npz:
                arrays = {k: npz[k] for k in npz.files}
            res = result_from_dict(best_meta, arrays)
            return res, self._load_clips_from_dir(best_dir)
        except Exception:
            return None

    def list_cached_videos(self, limit: int = 12) -> list[dict[str, Any]]:
        """List previously analyzed videos whose source files still exist, newest first."""
        if not self._analysis_dir.is_dir():
            return []

        by_path: dict[str, dict[str, Any]] = {}
        for child in self._analysis_dir.iterdir():
            if not child.is_dir():
                continue
            meta_path = child / "meta.json"
            npz_path = child / "arrays.npz"
            if not meta_path.is_file() or not npz_path.is_file():
                continue
            try:
                meta_raw = json.loads(meta_path.read_text(encoding="utf-8"))
                if not isinstance(meta_raw, dict) or meta_raw.get("pipeline_version") != PIPELINE_VERSION:
                    continue
                v_dict = meta_raw.get("video") or {}
                v_path_str = str(v_dict.get("path") or "")
                if not v_path_str:
                    continue
                v_path = Path(v_path_str)
                if not v_path.is_file():
                    continue
                resolved = str(v_path.resolve())
                created = float(meta_raw.get("created_at") or 0.0)
                prev = by_path.get(resolved)
                if prev is not None and float(prev["created_at"]) >= created:
                    continue
                clips = self._load_clips_from_dir(child)
                clip_count = len(clips) if clips is not None else 0
                by_path[resolved] = {
                    "path": str(v_path),
                    "title": v_path.stem.replace("_", " ").replace("-", " ").strip() or v_path.name,
                    "duration": float(v_dict.get("duration") or 0.0),
                    "clip_count": clip_count,
                    "created_at": created,
                }
            except Exception:
                continue

        items = sorted(by_path.values(), key=lambda x: float(x["created_at"]), reverse=True)
        return items[: max(1, limit)]

    def delete_video(self, video: Path) -> int:
        """Delete all cached analysis entries for the given video path. Returns removed count."""
        if not self._analysis_dir.is_dir():
            return 0
        try:
            target_resolved = str(video.resolve())
        except OSError:
            target_resolved = str(video)

        removed = 0
        for child in self._analysis_dir.iterdir():
            if not child.is_dir():
                continue
            meta_path = child / "meta.json"
            if not meta_path.is_file():
                continue
            try:
                meta_raw = json.loads(meta_path.read_text(encoding="utf-8"))
                v_path = str((meta_raw.get("video") or {}).get("path") or "")
                if not v_path:
                    continue
                try:
                    v_resolved = str(Path(v_path).resolve())
                except OSError:
                    v_resolved = v_path
                if v_resolved == target_resolved:
                    shutil.rmtree(child, ignore_errors=True)
                    removed += 1
            except Exception:
                continue
        tr_dir = self._analysis_dir / "translations"
        if tr_dir.is_dir():
            for tr_file in list(tr_dir.glob("*.json")):
                try:
                    raw = json.loads(tr_file.read_text(encoding="utf-8"))
                    v_path = str(raw.get("video_path") or "")
                    if v_path and str(Path(v_path).resolve()) == target_resolved:
                        tr_file.unlink(missing_ok=True)
                        removed += 1
                except Exception:
                    continue
        return removed

    def _translation_path(
        self,
        video: Path,
        whisper_model: str,
        target_lang: str,
        engine: str,
    ) -> Path:
        base_key = self.key(video, whisper_model, None)
        safe_lang = "".join(c for c in target_lang.lower() if c.isalnum() or c in ("-", "_")) or "unknown"
        safe_eng = "".join(c for c in engine.lower() if c.isalnum() or c in ("-", "_")) or "none"
        return self._analysis_dir / "translations" / f"{base_key}_{safe_lang}_{safe_eng}.json"

    def save_translation(
        self,
        video: Path,
        whisper_model: str,
        target_lang: str,
        engine: str,
        transcript: Transcript,
    ) -> None:
        """Persist a translated transcript separately from Whisper/visual analysis cache."""
        tr_path = self._translation_path(video, whisper_model, target_lang, engine)
        tr_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "video_path": str(video.resolve()),
            "target_lang": target_lang,
            "engine": engine,
            "transcript": _transcript_to_dict(transcript),
        }
        tr_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    def load_translation(
        self,
        video: Path,
        whisper_model: str,
        target_lang: str,
        engine: str,
    ) -> Transcript | None:
        """Load a separately cached translated transcript keyed by (target_lang, engine)."""
        tr_path = self._translation_path(video, whisper_model, target_lang, engine)
        if not tr_path.is_file():
            return None
        try:
            raw = json.loads(tr_path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict) or not isinstance(raw.get("transcript"), dict):
                return None
            return _transcript_from_dict(raw["transcript"])
        except Exception:
            return None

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
