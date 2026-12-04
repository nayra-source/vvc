"""Bridge handlers and helpers for Whisper speech model status and first-run download."""
from __future__ import annotations

import shutil
from pathlib import Path
from typing import TYPE_CHECKING, Any

from vvc.core.events import CancelToken, ProgressEvent
from vvc.models import VVCError

from bridge.frozen import resource_dir

if TYPE_CHECKING:
    from bridge.handlers import BridgeContext

_APPROX_MODEL_MB: dict[str, int] = {
    "tiny": 75,
    "tiny.en": 75,
    "base": 140,
    "base.en": 140,
    "small": 465,
    "small.en": 465,
    "medium": 1500,
    "medium.en": 1500,
    "large-v2": 3000,
    "large-v3": 3000,
    "turbo": 1600,
}


def _copy_bundled_model_if_present(model_name: str, models_dir: Path) -> bool:
    """Copy a pre-bundled model from Resources/models into the user's models_dir on first launch."""
    res_models = resource_dir() / "models"
    if not res_models.is_dir():
        return False

    repo_folder = f"models--Systran--faster-whisper-{model_name}"
    candidates = [
        res_models / model_name / repo_folder,
        res_models / repo_folder,
        res_models / model_name,
    ]
    for src in candidates:
        if not src.is_dir():
            continue
        models_dir.mkdir(parents=True, exist_ok=True)
        dst = models_dir / (repo_folder if src.name == repo_folder else src.name)
        if not dst.exists():
            shutil.copytree(src, dst)
        return True
    return False


def is_model_cached(model_name: str, models_dir: Path) -> str | None:
    """Return local snapshot path if model is cached in models_dir (or copied from bundle), else None."""
    _copy_bundled_model_if_present(model_name, models_dir)
    flat_dir = models_dir / model_name
    if (flat_dir / "model.bin").is_file():
        return str(flat_dir)
    try:
        from faster_whisper.utils import download_model

        path = download_model(model_name, local_files_only=True, cache_dir=str(models_dir))
        if path and Path(path).exists():
            return str(path)
    except Exception:
        pass
    return None


def ensure_whisper_model(
    model_name: str,
    models_dir: Path,
    *,
    emit: Any | None = None,
    cancel: CancelToken | None = None,
    kind: str = "analyze",
) -> str:
    """Ensure Whisper model is available locally, downloading once if needed."""
    cached = is_model_cached(model_name, models_dir)
    if cached:
        return cached

    if cancel is not None:
        cancel.raise_if_cancelled()

    approx_mb = _APPROX_MODEL_MB.get(model_name, 140)
    if emit is not None:
        emit.progress(
            kind,
            0.05 if kind != "assets" else 0.82,
            f"Preparing smart speech & caption tools (about {approx_mb} MB, one time)…",
        )

    models_dir.mkdir(parents=True, exist_ok=True)
    try:
        from faster_whisper.utils import download_model

        path = download_model(model_name, local_files_only=False, cache_dir=str(models_dir))
        if cancel is not None:
            cancel.raise_if_cancelled()
        if emit is not None:
            emit.progress(kind, 0.15 if kind != "assets" else 0.96, "Almost ready…")
        return str(path)
    except Exception as exc:
        if cancel is not None and cancel.cancelled:
            cancel.raise_if_cancelled()
        raise VVCError(
            f"Could not download speech model '{model_name}' (about {approx_mb} MB). "
            "First-time transcription requires an internet connection. "
            f"Connect to the internet and try again.\nDetails: {exc}"
        ) from exc


def handle_models_status(ctx: BridgeContext, params: dict[str, Any]) -> dict[str, Any]:
    model_name = str(params.get("model") or ctx.settings.analysis.whisper_model or "base").strip()
    path = is_model_cached(model_name, ctx.dirs.models)
    return {
        "model": model_name,
        "cached": path is not None,
        "path": path,
        "models_dir": str(ctx.dirs.models),
        "approx_size_mb": _APPROX_MODEL_MB.get(model_name, 140),
    }


def handle_models_ensure(ctx: BridgeContext, params: dict[str, Any]) -> dict[str, Any]:
    from bridge.handlers import RpcError
    from vvc.core.workers import BackgroundTask

    model_name = str(params.get("model") or ctx.settings.analysis.whisper_model or "base").strip()
    cached = is_model_cached(model_name, ctx.dirs.models)
    if cached:
        return {
            "model": model_name,
            "cached": True,
            "path": cached,
            "started": False,
        }

    if ctx.busy():
        raise RpcError(-32003, "Another background task is already running.")

    def task(cancel: CancelToken, emit: Any) -> dict[str, Any]:
        p = ensure_whisper_model(model_name, ctx.dirs.models, emit=emit, cancel=cancel, kind="models")
        return {"model": model_name, "cached": True, "path": p}

    task_id = ctx.next_task_id()
    ctx.active_task_id = task_id
    ctx.task = BackgroundTask(
        kind="models",
        task_fn=task,
        bridge=ctx.bridge,
        name=f"vvc-model-{model_name}",
    )
    ctx.task.start()
    return {"task_id": task_id, "model": model_name, "cached": False, "started": True}
