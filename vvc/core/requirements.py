"""Automatic requirements resolver: maps language, features, and hardware to required local components."""
from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from vvc.analysis.transcribe import is_apple_silicon
from vvc.hardware import HardwareInfo
from vvc.languages import recommended_model_for_language, resolve_caption_language
from vvc.models import AnalysisSettings

# Generic manifest table for downloadable runtime components.
# Future setup manifests can extend this table without rewriting the resolver.
REQUIREMENT_MANIFEST: dict[str, dict[str, Any]] = {
    "whisper-base": {
        "id": "whisper-base",
        "kind": "whisper_model",
        "model_name": "base",
        "name": "Speech Recognition Model (Base)",
        "why": "Fast offline speech-to-text for English and auto-detection.",
        "approx_mb": 140,
        "source": "Systran/faster-whisper-base",
        "sha256": None,
        "required_for": "language=en|auto",
    },
    "whisper-small": {
        "id": "whisper-small",
        "kind": "whisper_model",
        "model_name": "small",
        "name": "Multilingual Speech Model (Small)",
        "why": "Higher accuracy offline speech-to-text for non-English languages.",
        "approx_mb": 465,
        "source": "Systran/faster-whisper-small",
        "sha256": None,
        "required_for": "language!=en",
    },
    "whisper-medium": {
        "id": "whisper-medium",
        "kind": "whisper_model",
        "model_name": "medium",
        "name": "High-Accuracy Speech Model (Medium)",
        "why": "High-precision offline speech-to-text.",
        "approx_mb": 1500,
        "source": "Systran/faster-whisper-medium",
        "sha256": None,
        "required_for": "explicit_override",
    },
    "whisper-tiny": {
        "id": "whisper-tiny",
        "kind": "whisper_model",
        "model_name": "tiny",
        "name": "Compact Speech Model (Tiny)",
        "why": "Lightweight offline speech-to-text.",
        "approx_mb": 75,
        "source": "Systran/faster-whisper-tiny",
        "sha256": None,
        "required_for": "explicit_override",
    },
    "whisper-large-v3": {
        "id": "whisper-large-v3",
        "kind": "whisper_model",
        "model_name": "large-v3",
        "name": "Large Speech Model (v3)",
        "why": "Maximum-accuracy offline speech-to-text.",
        "approx_mb": 3000,
        "source": "Systran/faster-whisper-large-v3",
        "sha256": None,
        "required_for": "explicit_override",
    },
}


@dataclass(frozen=True)
class RequirementItem:
    id: str
    kind: str
    model_name: str
    name: str
    why: str
    approx_mb: int
    source: str
    sha256: str | None
    installed: bool


@dataclass(frozen=True)
class RequirementsPlan:
    asr_engine: str
    whisper_model: str
    items: tuple[RequirementItem, ...]
    missing: tuple[RequirementItem, ...]
    total_download_mb: int
    free_disk_mb: int
    disk_ok: bool
    all_ready: bool
    error: str | None = None


def _get_free_disk_bytes(path: Path) -> int:
    try:
        target = path if path.exists() else path.parent
        while not target.exists() and target != target.parent:
            target = target.parent
        return int(shutil.disk_usage(target).free)
    except OSError:
        return 10 * 1024 * 1024 * 1024  # Fallback 10 GB if statvfs unavailable


def resolve_requirements(
    settings: AnalysisSettings,
    hw: HardwareInfo | None,
    models_dir: Path,
    *,
    is_cached_fn: Any | None = None,
    free_disk_bytes: int | None = None,
    platform_name: str | None = None,
    machine: str | None = None,
) -> RequirementsPlan:
    """Resolve required ASR engine and model components for the current language and hardware."""
    from bridge.model_handlers import is_model_cached

    cache_check = is_cached_fn if is_cached_fn is not None else is_model_cached

    # Determine ASR engine
    use_mlx = is_apple_silicon(platform_name, machine) and settings.device.lower() != "cpu"
    asr_engine = "mlx-whisper" if use_mlx else "faster-whisper"

    # Determine model size from language + hardware
    spec = resolve_caption_language(settings)
    lang_code = spec.code if spec is not None else None
    target_model = recommended_model_for_language(
        lang_code,
        settings.whisper_model or "base",
        auto_upgrade=settings.auto_model_for_language,
    )

    manifest_key = f"whisper-{target_model}"
    entry = REQUIREMENT_MANIFEST.get(manifest_key) or {
        "id": manifest_key,
        "kind": "whisper_model",
        "model_name": target_model,
        "name": f"Speech Recognition Model ({target_model})",
        "why": "Offline speech-to-text transcription.",
        "approx_mb": 140,
        "source": f"Systran/faster-whisper-{target_model}",
        "sha256": None,
    }

    installed = cache_check(target_model, models_dir) is not None
    item = RequirementItem(
        id=str(entry["id"]),
        kind=str(entry["kind"]),
        model_name=str(entry["model_name"]),
        name=str(entry["name"]),
        why=str(entry["why"]),
        approx_mb=int(entry["approx_mb"]),
        source=str(entry["source"]),
        sha256=entry.get("sha256"),
        installed=installed,
    )

    items = (item,)
    missing = tuple(it for it in items if not it.installed)
    total_download_mb = sum(it.approx_mb for it in missing)

    free_bytes = free_disk_bytes if free_disk_bytes is not None else _get_free_disk_bytes(models_dir)
    free_disk_mb = int(free_bytes // (1024 * 1024))
    # Require 100 MB safety headroom above download size
    disk_ok = (total_download_mb == 0) or (free_disk_mb >= total_download_mb + 100)
    err_msg: str | None = None
    if not disk_ok:
        err_msg = (
            f"Not enough free disk space: need {total_download_mb + 100} MB, "
            f"but only {free_disk_mb} MB is available."
        )

    return RequirementsPlan(
        asr_engine=asr_engine,
        whisper_model=target_model,
        items=items,
        missing=missing,
        total_download_mb=total_download_mb,
        free_disk_mb=free_disk_mb,
        disk_ok=disk_ok,
        all_ready=(len(missing) == 0),
        error=err_msg,
    )
