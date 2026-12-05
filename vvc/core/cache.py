from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import tempfile
import time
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


EVENTS_CACHE_VERSION = 1
EVENTS_MAX_AGE_DAYS = 7.0
EVENTS_MAX_TOTAL_BYTES = 50 * 1024 * 1024
_cache_logger = logging.getLogger("vvc.core.cache")


class AnalysisCache:
    """Disk cache for AnalysisResult entries, keyed by video path, file metadata, model, and language."""

    def __init__(self, cache_dir: Path) -> None:
        self._analysis_dir = cache_dir / "analysis"
        self._analysis_dir.mkdir(parents=True, exist_ok=True)
        self.cleanup_caption_events()

    def entry_dir(self, video: Path, whisper_model: str, language: str | None) -> Path:
        """Return the cache directory for a given video, model, and language."""
        return self._analysis_dir / self.key(video, whisper_model, language)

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
        return removed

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

    def load_caption_event(self, entry_dir: Path, event_key: str) -> dict[str, Any] | None:
        """Load one cached caption-events payload by key. Returns None on miss or corruption."""
        try:
            events_path = entry_dir / "events.json"
            if not events_path.is_file():
                return None
            raw = json.loads(events_path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict) or raw.get("version") != EVENTS_CACHE_VERSION:
                return None
            entries = raw.get("entries")
            if not isinstance(entries, dict):
                return None
            hit = entries.get(event_key)
            if not isinstance(hit, dict):
                return None
            payload = hit.get("payload")
            return payload if isinstance(payload, dict) else None
        except Exception as exc:
            _cache_logger.warning("Failed to read caption events cache (%s): %s", entry_dir, exc)
            return None

    def save_caption_events(
        self,
        entry_dir: Path,
        new_entries: dict[str, dict[str, Any]],
        *,
        replace_clip_ids: set[int] | None = None,
    ) -> None:
        """Atomically merge/save caption event entries into entry_dir/events.json."""
        if not new_entries and not replace_clip_ids:
            return
        try:
            entry_dir.mkdir(parents=True, exist_ok=True)
            events_path = entry_dir / "events.json"
            existing: dict[str, Any] = {}
            if events_path.is_file():
                try:
                    raw = json.loads(events_path.read_text(encoding="utf-8"))
                    if isinstance(raw, dict) and raw.get("version") == EVENTS_CACHE_VERSION:
                        ent = raw.get("entries")
                        if isinstance(ent, dict):
                            existing = dict(ent)
                except Exception:
                    existing = {}

            if replace_clip_ids:
                existing = {
                    k: v
                    for k, v in existing.items()
                    if not (isinstance(v, dict) and v.get("clip_id") in replace_clip_ids)
                }

            now = time.time()
            for k, v in new_entries.items():
                existing[k] = {
                    "clip_id": int(v.get("clip_id", 0)),
                    "updated_at": now,
                    "payload": v.get("payload", v),
                }

            doc = {
                "version": EVENTS_CACHE_VERSION,
                "updated_at": now,
                "entries": existing,
            }
            fd, tmp_name = tempfile.mkstemp(prefix=".events_", suffix=".tmp", dir=str(entry_dir))
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    json.dump(doc, fh, separators=(",", ":"))
                os.replace(tmp_name, events_path)
            except Exception:
                Path(tmp_name).unlink(missing_ok=True)
                raise
        except Exception as exc:
            _cache_logger.warning("Failed to write caption events cache (%s): %s", entry_dir, exc)

    def prune_caption_events(
        self,
        entry_dir: Path,
        *,
        keep_clip_ids: set[int] | None = None,
        remove_clip_ids: set[int] | None = None,
    ) -> None:
        """Remove stale clip entries from entry_dir/events.json without failing."""
        try:
            events_path = entry_dir / "events.json"
            if not events_path.is_file():
                return
            raw = json.loads(events_path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict) or raw.get("version") != EVENTS_CACHE_VERSION:
                return
            entries = raw.get("entries")
            if not isinstance(entries, dict):
                return
            filtered: dict[str, Any] = {}
            for k, v in entries.items():
                cid = v.get("clip_id") if isinstance(v, dict) else None
                if remove_clip_ids is not None and cid in remove_clip_ids:
                    continue
                if keep_clip_ids is not None and cid not in keep_clip_ids:
                    continue
                filtered[k] = v
            if len(filtered) == len(entries):
                return
            doc = {"version": EVENTS_CACHE_VERSION, "updated_at": time.time(), "entries": filtered}
            fd, tmp_name = tempfile.mkstemp(prefix=".events_", suffix=".tmp", dir=str(entry_dir))
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    json.dump(doc, fh, separators=(",", ":"))
                os.replace(tmp_name, events_path)
            except Exception:
                Path(tmp_name).unlink(missing_ok=True)
                raise
        except Exception as exc:
            _cache_logger.warning("Failed to prune caption events cache (%s): %s", entry_dir, exc)

    def cleanup_caption_events(
        self,
        max_age_days: float = EVENTS_MAX_AGE_DAYS,
        max_total_bytes: int = EVENTS_MAX_TOTAL_BYTES,
    ) -> int:
        """Remove events.json files older than max_age_days or exceeding max_total_bytes (oldest first)."""
        removed = 0
        try:
            if not self._analysis_dir.is_dir():
                return 0
            now = time.time()
            max_age_s = max(0.0, float(max_age_days)) * 86400.0
            remaining: list[tuple[float, int, Path]] = []
            for ev_path in self._analysis_dir.glob("*/events.json"):
                try:
                    st = ev_path.stat()
                    if max_age_s > 0 and (now - st.st_mtime) > max_age_s:
                        ev_path.unlink(missing_ok=True)
                        removed += 1
                    else:
                        remaining.append((st.st_mtime, st.st_size, ev_path))
                except OSError:
                    continue

            total_bytes = sum(sz for _, sz, _ in remaining)
            if total_bytes > max_total_bytes:
                remaining.sort(key=lambda item: item[0])  # oldest first
                for _, sz, ev_path in remaining:
                    if total_bytes <= max_total_bytes:
                        break
                    try:
                        ev_path.unlink(missing_ok=True)
                        total_bytes -= sz
                        removed += 1
                    except OSError:
                        continue
        except Exception as exc:
            _cache_logger.warning("Failed to cleanup caption events cache: %s", exc)
        return removed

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
