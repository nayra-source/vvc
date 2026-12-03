"""Helpers for R8/R9/R10 export naming, preflight, and conflict resolution."""
from __future__ import annotations

import dataclasses
import logging
import shutil
import tempfile
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any, TypeVar

from vvc.core.events import CancelToken, Emitter
from vvc.hardware import HardwareInfo
from vvc.media.export import build_output_path, export_clips
from vvc.models import AnalysisResult, ExportResult, ExportSettings, ScoredClip, VVCError

logger = logging.getLogger("vvc.bridge.export")
_T = TypeVar("_T")


def atomic_backup_replace(target: Path, fn: Callable[[], _T]) -> tuple[_T, bool]:
    """Back up existing target before running fn(); restore on error/cancel."""
    bak: Path | None = None
    had_existing = target.exists()
    if had_existing:
        bak = target.parent / f".vvc-bak-{uuid.uuid4().hex[:8]}{target.suffix}"
        shutil.move(str(target), str(bak))
    try:
        res = fn()
        if bak is not None:
            try:
                bak.unlink(missing_ok=True)
            except OSError:
                pass
        return res, had_existing
    except Exception:
        if bak is not None:
            try:
                if target.exists():
                    target.unlink(missing_ok=True)
                if bak.exists():
                    shutil.move(str(bak), str(target))
            except OSError as exc:
                logger.warning("Failed to restore backup %s -> %s: %s", bak, target, exc)
        raise


def compose_name_template(naming: dict[str, Any] | None, clip_count: int, fallback: str) -> str:
    """Compose a backend format template from friendly naming fields."""
    if not isinstance(naming, dict):
        return fallback
    if naming.get("advanced_enabled"):
        adv = str(naming.get("advanced_template") or "").strip()
        return adv if adv else fallback

    raw_base = str(naming.get("base_name") or "Clip").strip() or "Clip"
    # Escape literal braces so Python str.format does not treat them as placeholders.
    escaped_base = raw_base.replace("{", "{{").replace("}", "}}")
    if (
        clip_count == 1
        and raw_base != "Clip"
        and not naming.get("add_score_prefix")
        and not naming.get("add_source_stem")
    ):
        return escaped_base
    width = max(2, len(str(max(1, clip_count))))

    parts: list[str] = []
    if naming.get("add_score_prefix"):
        parts.append("score_{score:02d}")
    parts.append(escaped_base)
    if naming.get("add_source_stem"):
        parts.append("{stem}")
    parts.append(f"{{rank:0{width}d}}")
    return "_".join(parts)


def renumber_clips_for_export(clips: list[ScoredClip], rank_offset: int = 0) -> list[ScoredClip]:
    """Return shallow copies of clips with contiguous 1-based ranks (+ optional offset)."""
    return [dataclasses.replace(c, rank=idx + 1 + rank_offset) for idx, c in enumerate(clips)]


def compute_pure_output_paths(
    out_dir: Path,
    video_path: Path | str,
    clips: list[ScoredClip],
    ext: str,
    template: str,
) -> list[tuple[ScoredClip, Path]]:
    """Compute target paths in out_dir without unique_path collision renaming."""
    norm_ext = ext if ext.startswith(".") else f".{ext}"
    results: list[tuple[ScoredClip, Path]] = []
    with tempfile.TemporaryDirectory(prefix="vvc_preflight_") as tmp:
        tmp_dir = Path(tmp)
        for clip in clips:
            pure = build_output_path(tmp_dir, video_path, clip, norm_ext, template)
            results.append((clip, out_dir / pure.name))
    return results


def find_free_rank_offset(
    out_dir: Path,
    video_path: Path | str,
    clips: list[ScoredClip],
    ext: str,
    template: str,
) -> int:
    """Find the smallest non-negative rank offset where all target filenames are free."""
    if "{rank" not in template or not clips:
        return 0
    offset = 0
    while offset < 10_000:
        renumbered = renumber_clips_for_export(clips, rank_offset=offset)
        pairs = compute_pure_output_paths(out_dir, video_path, renumbered, ext, template)
        if not any(target.exists() for _, target in pairs):
            return offset
        # Jump past the highest conflicting rank if possible, else +1
        offset += 1
    return 0


def preflight_export(
    out_dir: Path,
    video_path: Path | str,
    clips: list[ScoredClip],
    ext: str,
    template: str,
) -> list[dict[str, Any]]:
    """Inspect target paths in out_dir and return existence/stat metadata per clip."""
    renumbered = renumber_clips_for_export(clips)
    pairs = compute_pure_output_paths(out_dir, video_path, renumbered, ext, template)
    items: list[dict[str, Any]] = []
    for clip, target in pairs:
        exists = target.is_file()
        size_bytes = 0
        mtime_ms = 0
        if exists:
            try:
                st = target.stat()
                size_bytes = int(st.st_size)
                mtime_ms = int(st.st_mtime * 1000)
            except OSError:
                pass
        items.append({
            "clip_id": int(clip.id),
            "rank": int(clip.rank),
            "filename": target.name,
            "path": str(target),
            "exists": exists,
            "size_bytes": size_bytes,
            "mtime_ms": mtime_ms,
        })
    return items


def run_export_with_conflicts(
    *,
    analysis: AnalysisResult,
    approved_clips: list[ScoredClip],
    settings: ExportSettings,
    hw: HardwareInfo,
    conflict_mode: str,
    emit: Emitter,
    cancel: CancelToken,
    models_dir: Path | None = None,
) -> list[ExportResult]:
    """Execute export with replace / keep_both / skip conflict semantics."""
    if settings.output_dir is None:
        raise VVCError("Output directory is not specified.")
    out_dir = settings.output_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    renumbered = renumber_clips_for_export(approved_clips)
    pairs = compute_pure_output_paths(out_dir, analysis.video.path, renumbered, settings.ext, settings.name_template)

    if conflict_mode == "skip":
        to_export: list[ScoredClip] = []
        skipped_results: dict[int, ExportResult] = {}
        for clip, target in pairs:
            if target.exists():
                skipped_results[clip.id] = ExportResult(
                    clip_id=clip.id,
                    ok=True,
                    path=target,
                    mode="skipped",
                    encoder="",
                    seconds=0.0,
                    error=None,
                    notes=["Skipped · already exists"],
                )
            else:
                to_export.append(clip)

        exported: list[ExportResult] = []
        if to_export:
            exported = export_clips(
                video=analysis.video,
                clips=to_export,
                settings=settings,
                transcript=analysis.transcript,
                visual=analysis.visual,
                hw=hw,
                emit=emit,
                cancel=cancel,
                models_dir=models_dir,
                audio=analysis.audio,
            )
        by_id = {r.clip_id: r for r in exported}
        by_id.update(skipped_results)
        return [by_id[c.id] for c in renumbered if c.id in by_id]

    if conflict_mode == "keep_both":
        offset = find_free_rank_offset(out_dir, analysis.video.path, approved_clips, settings.ext, settings.name_template)
        shifted = renumber_clips_for_export(approved_clips, rank_offset=offset)
        return export_clips(
            video=analysis.video,
            clips=shifted,
            settings=settings,
            transcript=analysis.transcript,
            visual=analysis.visual,
            hw=hw,
            emit=emit,
            cancel=cancel,
            models_dir=models_dir,
            audio=analysis.audio,
        )

    if conflict_mode == "replace":
        backups: list[tuple[Path, Path, int]] = []
        for clip, target in pairs:
            if target.exists():
                bak = out_dir / f".vvc-bak-{clip.id}-{uuid.uuid4().hex[:8]}{target.suffix}"
                shutil.move(str(target), str(bak))
                backups.append((target, bak, clip.id))
        replaced_ids = {cid for _, _, cid in backups}
        try:
            results = export_clips(
                video=analysis.video,
                clips=renumbered,
                settings=settings,
                transcript=analysis.transcript,
                visual=analysis.visual,
                hw=hw,
                emit=emit,
                cancel=cancel,
                models_dir=models_dir,
                audio=analysis.audio,
            )
            cancel.raise_if_cancelled()
            for _, bak, _ in backups:
                try:
                    bak.unlink(missing_ok=True)
                except OSError:
                    pass
            for r in results:
                if r.ok and r.clip_id in replaced_ids:
                    r.notes.append("Replaced existing file")
            return results
        except Exception:
            for target, bak, _ in backups:
                try:
                    if target.exists():
                        target.unlink(missing_ok=True)
                    if bak.exists():
                        shutil.move(str(bak), str(target))
                except OSError as exc:
                    logger.warning("Failed to restore backup %s -> %s: %s", bak, target, exc)
            raise

    # Default fallback
    return export_clips(
        video=analysis.video,
        clips=renumbered,
        settings=settings,
        transcript=analysis.transcript,
        visual=analysis.visual,
        hw=hw,
        emit=emit,
        cancel=cancel,
        models_dir=models_dir,
        audio=analysis.audio,
    )
