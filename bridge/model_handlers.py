"""Bridge handlers and helpers for Whisper speech model status and first-run download."""
from __future__ import annotations

import shutil
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from vvc.core.events import CancelToken
from vvc.models import Cancelled, VVCError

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


def _dir_bytes(path: Path) -> int:
    if not path.is_dir():
        return 0
    total = 0
    for p in path.rglob("*"):
        try:
            if p.is_file():
                total += p.stat().st_size
        except OSError:
            pass
    return total


def ensure_whisper_model(
    model_name: str,
    models_dir: Path,
    *,
    emit: Any | None = None,
    cancel: CancelToken | None = None,
    kind: str = "analyze",
    base_frac: float | None = None,
    span_frac: float | None = None,
) -> str:
    """Ensure Whisper model is available locally, downloading once if needed."""
    cached = is_model_cached(model_name, models_dir)
    if cached:
        return cached

    if cancel is not None:
        cancel.raise_if_cancelled()

    base = base_frac if base_frac is not None else (0.35 if kind == "assets" else 0.05)
    span = span_frac if span_frac is not None else (0.60 if kind == "assets" else 0.12)
    approx_mb = _APPROX_MODEL_MB.get(model_name, 140)

    if emit is not None:
        emit.progress(
            kind,
            base,
            f"Preparing smart speech & caption tools (about {approx_mb} MB, one time)…",
        )

    models_dir.mkdir(parents=True, exist_ok=True)
    initial_bytes = _dir_bytes(models_dir)
    stop_ev = threading.Event()
    progress_lock = threading.Lock()
    state = {"bytes_done": 0, "bytes_total": 0, "last_emit_t": 0.0, "last_pct": -1, "last_mb": -1}

    def _emit_byte_progress(force: bool = False) -> None:
        if emit is None:
            return
        with progress_lock:
            dir_delta = max(0, _dir_bytes(models_dir) - initial_bytes)
            cur_bytes = max(state["bytes_done"], dir_delta)
            total_bytes = max(state["bytes_total"], approx_mb * 1024 * 1024)
            done_mb = int(cur_bytes // (1024 * 1024))
            total_mb = max(approx_mb, int(round(total_bytes / (1024 * 1024))))
            ratio = min(0.95, cur_bytes / max(1.0, float(total_bytes)))
            frac = base + span * ratio
            pct_key = int(round(frac * 100))
            now = time.monotonic()
            if not force and (pct_key <= state["last_pct"] and done_mb <= state["last_mb"]):
                return
            if not force and (now - state["last_emit_t"]) < 0.2 and done_mb == state["last_mb"]:
                return
            state["last_pct"] = max(state["last_pct"], pct_key)
            state["last_mb"] = max(state["last_mb"], done_mb)
            state["last_emit_t"] = now
        if done_mb >= 1:
            msg = f"Downloading speech & caption tools ({min(done_mb, total_mb)} / {total_mb} MB)…"
        else:
            msg = f"Preparing smart speech & caption tools (about {total_mb} MB, one time)…"
        emit.progress(
            kind,
            frac,
            msg,
            telemetry={"bytesDone": int(cur_bytes), "bytesTotal": int(total_bytes), "mbDone": done_mb, "mbTotal": total_mb},
        )

    def _monitor() -> None:
        while not stop_ev.wait(0.4):
            if cancel is not None and cancel.is_set():
                return
            _emit_byte_progress()

    mon_thread = threading.Thread(target=_monitor, name="vvc-whisper-dl-mon", daemon=True)
    mon_thread.start()
    try:
        import huggingface_hub
        from faster_whisper import utils as fw_utils
        from huggingface_hub.utils import tqdm as _HfTqdm

        class _LiveProgressTqdm(_HfTqdm):
            def __init__(self, *args: Any, **kwargs: Any) -> None:
                unit = str(kwargs.get("unit") or getattr(self, "unit", "") or "")
                unit_scale = bool(kwargs.get("unit_scale", False))
                total = kwargs.get("total")
                self._is_bytes = unit == "B" or unit_scale or (
                    isinstance(total, (int, float)) and total > 10_000
                )
                kwargs["disable"] = True
                super().__init__(*args, **kwargs)
                if self._is_bytes and isinstance(total, (int, float)) and total > 0:
                    with progress_lock:
                        state["bytes_total"] += int(total)

            def update(self, n: int | float = 1) -> bool | None:
                if cancel is not None and cancel.is_set():
                    raise Cancelled()
                if self._is_bytes and n and n > 0:
                    with progress_lock:
                        state["bytes_done"] += int(n)
                    _emit_byte_progress()
                return super().update(n)

            def close(self) -> None:
                if self._is_bytes:
                    _emit_byte_progress(force=True)
                super().close()

        repo_id = model_name if "/" in model_name else fw_utils._MODELS.get(model_name)
        if repo_id:
            allow_patterns = [
                "config.json",
                "preprocessor_config.json",
                "model.bin",
                "tokenizer.json",
                "vocabulary.*",
            ]
            path = huggingface_hub.snapshot_download(
                repo_id,
                local_files_only=False,
                allow_patterns=allow_patterns,
                tqdm_class=_LiveProgressTqdm,
                cache_dir=str(models_dir),
            )
        else:
            path = fw_utils.download_model(model_name, local_files_only=False, cache_dir=str(models_dir))

        if cancel is not None:
            cancel.raise_if_cancelled()
        if emit is not None:
            emit.progress(kind, base + span, "Speech & caption tools ready…")
        return str(path)
    except Cancelled:
        raise
    except Exception as exc:
        if cancel is not None and cancel.is_set():
            cancel.raise_if_cancelled()
        raise VVCError(
            f"Could not download speech model '{model_name}' (about {approx_mb} MB). "
            "First-time transcription requires an internet connection. "
            f"Connect to the internet and try again.\nDetails: {exc}"
        ) from exc
    finally:
        stop_ev.set()
        mon_thread.join(timeout=1.0)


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


def is_nllb_cached(models_dir: Path, model_id: str | None = None) -> Path | None:
    """Return local NLLB model directory if all required files are present and non-empty."""
    from vvc.config import DEFAULT_TRANSLATION_MODEL, TRANSLATION_MODELS

    key = model_id or DEFAULT_TRANSLATION_MODEL
    spec = TRANSLATION_MODELS.get(key)
    if not spec:
        return None
    target_dir = models_dir / key
    if not target_dir.is_dir():
        return None
    for fname in spec.get("required_files", ()):
        fpath = target_dir / str(fname)
        if not fpath.is_file() or fpath.stat().st_size <= 0:
            return None
    return target_dir


def verify_nllb_checksums(model_dir: Path, spec: dict[str, Any]) -> None:
    """Verify required files exist and match pinned SHA-256 digests in TRANSLATION_MODELS."""
    import hashlib

    required = tuple(spec.get("required_files", ()))
    expected_map = spec.get("file_sha256") or {}

    for fname in required:
        fpath = model_dir / str(fname)
        if not fpath.is_file() or fpath.stat().st_size <= 0:
            raise VVCError(f"Offline translation model file missing or empty: {fname}")
        expected_hex = str(expected_map.get(fname) or "").strip()
        if not expected_hex:
            raise VVCError(
                f"TODO: pin SHA-256 checksum for '{fname}' in TRANSLATION_MODELS before verifying NLLB model."
            )
        h = hashlib.sha256()
        with fpath.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                h.update(chunk)
        actual_hex = h.hexdigest().lower()
        if actual_hex != expected_hex.lower():
            raise VVCError(f"Checksum mismatch for '{fname}' (expected {expected_hex[:12]}…, got {actual_hex[:12]}…)")


def ensure_nllb_model(
    models_dir: Path,
    *,
    model_id: str | None = None,
    emit: Any | None = None,
    cancel: CancelToken | None = None,
) -> Path:
    """Download the offline NLLB translation model once, with progress, cancel, and checksum checks."""
    from vvc.config import DEFAULT_TRANSLATION_MODEL, TRANSLATION_MODELS

    key = model_id or DEFAULT_TRANSLATION_MODEL
    spec = TRANSLATION_MODELS.get(key)
    if not spec:
        raise VVCError(f"Unknown translation model: {key}")

    cached = is_nllb_cached(models_dir, key)
    if cached is not None:
        verify_nllb_checksums(cached, spec)
        return cached

    if cancel is not None:
        cancel.raise_if_cancelled()

    approx_mb = int(spec.get("approx_mb", 650))
    target_dir = models_dir / key
    tmp_dir = models_dir / f".{key}.downloading"
    if tmp_dir.exists():
        shutil.rmtree(tmp_dir, ignore_errors=True)
    tmp_dir.mkdir(parents=True, exist_ok=True)

    if emit is not None:
        emit.progress(
            "nllb_download",
            0.02,
            f"Downloading offline translation model (~{approx_mb} MB, one time)…",
        )

    stop_ev = threading.Event()

    def _monitor() -> None:
        total_bytes = approx_mb * 1024 * 1024
        last_mb = -1
        while not stop_ev.wait(0.25):
            if cancel is not None and cancel.is_set():
                return
            cur_bytes = _dir_bytes(tmp_dir)
            done_mb = int(cur_bytes // (1024 * 1024))
            if done_mb != last_mb and emit is not None:
                last_mb = done_mb
                ratio = min(0.95, cur_bytes / max(1.0, float(total_bytes)))
                emit.progress(
                    "nllb_download",
                    0.02 + 0.93 * ratio,
                    f"Downloading offline translation model ({done_mb} / {approx_mb} MB)…",
                )

    mon = threading.Thread(target=_monitor, name="vvc-nllb-dl-mon", daemon=True)
    mon.start()
    try:
        from huggingface_hub import snapshot_download

        snapshot_download(
            repo_id=str(spec["repo_id"]),
            revision=str(spec["revision"]),
            local_dir=str(tmp_dir),
            allow_patterns=list(spec.get("required_files", ())),
        )
        if cancel is not None:
            cancel.raise_if_cancelled()
        verify_nllb_checksums(tmp_dir, spec)
        if target_dir.exists():
            shutil.rmtree(target_dir, ignore_errors=True)
        tmp_dir.replace(target_dir)
        if emit is not None:
            emit.progress("nllb_download", 1.0, "Offline translation model ready")
        return target_dir
    except Cancelled:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        raise
    except Exception as exc:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        raise VVCError(
            f"Could not download offline translation model '{key}' (~{approx_mb} MB). "
            f"Check your internet connection and try again.\nDetails: {exc}"
        ) from exc
    finally:
        stop_ev.set()
        mon.join(timeout=1.0)


def handle_nllb_status(ctx: BridgeContext, _params: dict[str, Any]) -> dict[str, Any]:
    from vvc.config import DEFAULT_TRANSLATION_MODEL, TRANSLATION_MODELS

    spec = TRANSLATION_MODELS[DEFAULT_TRANSLATION_MODEL]
    cached = is_nllb_cached(ctx.dirs.models, DEFAULT_TRANSLATION_MODEL)
    return {
        "installed": cached is not None,
        "model": DEFAULT_TRANSLATION_MODEL,
        "approx_mb": int(spec.get("approx_mb", 650)),
        "license": str(spec.get("license", "CC-BY-NC-4.0")),
        "path": str(cached) if cached is not None else None,
    }


def handle_nllb_download(ctx: BridgeContext, _params: dict[str, Any]) -> dict[str, Any]:
    from bridge.handlers import RpcError
    from vvc.config import DEFAULT_TRANSLATION_MODEL
    from vvc.core.workers import BackgroundTask

    cached = is_nllb_cached(ctx.dirs.models, DEFAULT_TRANSLATION_MODEL)
    if cached is not None:
        return {"installed": True, "path": str(cached), "started": False}

    if ctx.busy():
        raise RpcError(-32003, "Another background task is already running.")

    def task(cancel: CancelToken, emit: Any) -> dict[str, Any]:
        p = ensure_nllb_model(ctx.dirs.models, model_id=DEFAULT_TRANSLATION_MODEL, emit=emit, cancel=cancel)
        return {"installed": True, "path": str(p)}

    task_id = ctx.next_task_id()
    ctx.active_task_id = task_id
    ctx.task = BackgroundTask(kind="nllb_download", target=task, bridge=ctx.bridge)
    ctx.task.start()
    return {"task_id": task_id, "installed": False, "started": True}


def _serialize_requirements_plan(plan: Any) -> dict[str, Any]:
    return {
        "asr_engine": plan.asr_engine,
        "whisper_model": plan.whisper_model,
        "items": [
            {
                "id": it.id,
                "kind": it.kind,
                "model_name": it.model_name,
                "name": it.name,
                "why": it.why,
                "approx_mb": it.approx_mb,
                "source": it.source,
                "installed": it.installed,
            }
            for it in plan.items
        ],
        "missing": [
            {
                "id": it.id,
                "kind": it.kind,
                "model_name": it.model_name,
                "name": it.name,
                "why": it.why,
                "approx_mb": it.approx_mb,
                "source": it.source,
                "installed": it.installed,
            }
            for it in plan.missing
        ],
        "total_download_mb": plan.total_download_mb,
        "free_disk_mb": plan.free_disk_mb,
        "disk_ok": plan.disk_ok,
        "all_ready": plan.all_ready,
        "error": plan.error,
    }


def handle_requirements_check(ctx: BridgeContext, params: dict[str, Any]) -> dict[str, Any]:
    import dataclasses
    from vvc.core.requirements import resolve_requirements

    settings = ctx.settings.analysis
    if "language" in params:
        raw = params.get("language")
        lang = None if raw is None or str(raw).strip().lower() in ("", "auto") else str(raw).strip().lower()
        settings = dataclasses.replace(settings, language=lang)
    plan = resolve_requirements(settings, ctx.hw, ctx.dirs.models)
    return _serialize_requirements_plan(plan)


def handle_requirements_ensure(ctx: BridgeContext, params: dict[str, Any]) -> dict[str, Any]:
    import dataclasses
    from bridge.handlers import RpcError
    from vvc.core.requirements import resolve_requirements
    from vvc.core.workers import BackgroundTask

    settings = ctx.settings.analysis
    if "language" in params:
        raw = params.get("language")
        lang = None if raw is None or str(raw).strip().lower() in ("", "auto") else str(raw).strip().lower()
        settings = dataclasses.replace(settings, language=lang)

    plan = resolve_requirements(settings, ctx.hw, ctx.dirs.models)
    if plan.all_ready:
        return {"started": False, "all_ready": True, "plan": _serialize_requirements_plan(plan)}
    if not plan.disk_ok:
        raise RpcError(-32004, plan.error or "Not enough free disk space for setup download.")
    if ctx.busy():
        raise RpcError(-32003, "Another background task is already running.")

    def task(cancel: CancelToken, emit: Any) -> dict[str, Any]:
        for it in plan.missing:
            if it.kind == "whisper_model":
                ensure_whisper_model(
                    it.model_name,
                    ctx.dirs.models,
                    emit=emit,
                    cancel=cancel,
                    kind="setup",
                    base_frac=0.0,
                    span_frac=1.0,
                )
        return {"all_ready": True, "whisper_model": plan.whisper_model}

    task_id = ctx.next_task_id()
    ctx.active_task_id = task_id
    ctx.task = BackgroundTask(kind="setup", target=task, bridge=ctx.bridge)
    ctx.task.start()
    return {
        "task_id": task_id,
        "started": True,
        "all_ready": False,
        "plan": _serialize_requirements_plan(plan),
    }
