"""RPC method handlers and UiBridge event pump for the VVC sidecar."""
from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from typing import Any

import vvc
from vvc.config import (
    ASPECT_PRESETS,
    FIT_HINTS,
    FIT_MODES,
    FORMATS,
    MODE_HINTS,
    QUALITY_LEVELS,
    RESOLUTION_PRESETS,
    AppSettings,
    load_settings,
    save_settings,
)
from vvc.core.cache import AnalysisCache
from vvc.core.events import DoneEvent, ErrorEvent
from vvc.core.workers import BackgroundTask, UiBridge
from vvc.hardware import (
    HardwareInfo,
    detect_hardware,
    format_self_test,
    require_tools,
    run_self_test,
    self_test_ok,
)
from vvc.models import AnalysisResult, ScoredClip, ToolMissingError, VideoInfo, VVCError
from vvc.platform_utils import AppDirs, get_app_dirs, purge_stale_temp

from bridge.download_handlers import (
    extend_selftest_items,
    handle_download_engine_check_update,
    handle_download_engine_restart,
    handle_download_engine_revert,
    handle_download_engine_status,
    handle_download_engine_update,
    handle_download_fetch,
    handle_download_history_clear,
    handle_download_history_list,
    handle_download_history_remove,
    handle_download_history_verify,
    handle_download_preflight,
    handle_download_reselect,
    handle_download_start,
    handle_download_thumb,
)
from bridge.frozen import bundled_ffmpeg_info
from bridge.model_handlers import (
    handle_models_ensure,
    handle_models_status,
    handle_nllb_download,
    handle_nllb_status,
    handle_requirements_check,
    handle_requirements_ensure,
)
from bridge.serialize import (
    deserialize_app_settings,
    serialize_app_dirs,
    serialize_app_settings,
    serialize_event,
    serialize_hardware_info,
    serialize_self_test_item,
)
from bridge.task_handlers import (
    handle_analysis_is_cached,
    handle_analysis_list_cached,
    handle_analysis_load_cached,
    handle_analysis_rank,
    handle_analysis_start,
    handle_assets_ensure,
    handle_cache_clear,
    handle_cache_delete_video,
    handle_cache_info,
    handle_captions_events,
    handle_captions_exact_frame,
    handle_captions_retranscribe,
    handle_clips_remove,
    handle_clips_restore,
    handle_clips_update,
    handle_debug_active_procs,
    handle_debug_inject_fixture,
    handle_export_preflight,
    handle_export_start,
    handle_frame_get,
    handle_ollama_status,
    handle_ollama_test,
    handle_preview_clip,
    handle_preview_play_external,
    handle_reframe_plan,
    handle_reframe_preview,
    handle_report_open,
    handle_task_cancel,
    handle_thumbs_get,
    handle_video_probe,
)

logger = logging.getLogger("vvc.bridge")

PROTOCOL_VERSION = 1


class RpcError(Exception):
    def __init__(self, code: int, message: str, data: Any = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.data = data


class BridgeContext:
    """Holds shared read-only backend state and active BackgroundTask."""

    def __init__(
        self,
        notify_fn: Callable[[str, dict[str, Any]], None],
        *,
        config_dir: str | None = None,
        force_cpu: bool = False,
        ffmpeg_override: str | None = None,
        ffprobe_override: str | None = None,
    ) -> None:
        import dataclasses
        from pathlib import Path

        self.dirs: AppDirs = get_app_dirs()
        if config_dir:
            cfg = Path(config_dir).resolve()
            cfg.mkdir(parents=True, exist_ok=True)
            self.dirs = dataclasses.replace(self.dirs, config=cfg)
        purge_stale_temp(self.dirs.temp)
        self.settings: AppSettings = load_settings(self.dirs.config)
        if force_cpu:
            self.settings.force_cpu = True
        if ffmpeg_override:
            self.settings.ffmpeg_override = ffmpeg_override
        if ffprobe_override:
            self.settings.ffprobe_override = ffprobe_override
        self.cache: AnalysisCache = AnalysisCache(self.dirs.cache)
        self.bridge: UiBridge = UiBridge()
        self.hw: HardwareInfo | None = None
        self.video: VideoInfo | None = None
        self.analysis: AnalysisResult | None = None
        self.clips: list[ScoredClip] = []
        self.removed_clips: list[ScoredClip] = []
        self.download_cache: dict[str, Any] = {}
        self.task: BackgroundTask | None = None
        self.active_task_id: str | None = None
        self._task_seq = 0
        self._notify_fn = notify_fn
        self._stop_event = threading.Event()
        self._pump_thread = threading.Thread(target=self._pump_loop, name="vvc-bridge-pump", daemon=True)
        self._pump_thread.start()

    def busy(self) -> bool:
        return self.task is not None and self.task.running

    def next_task_id(self) -> str:
        self._task_seq += 1
        return f"task_{self._task_seq}"

    def _capture_done_state(self, ev: DoneEvent) -> None:
        if not ev.cancelled:
            if ev.kind == "analyze" and isinstance(ev.payload, tuple) and len(ev.payload) == 2:
                res, clips = ev.payload
                if isinstance(res, AnalysisResult) and isinstance(clips, list):
                    self.analysis = res
                    self.clips = [c for c in clips if isinstance(c, ScoredClip)]
            elif ev.kind == "rank" and isinstance(ev.payload, list):
                self.clips = [c for c in ev.payload if isinstance(c, ScoredClip)]
        self.task = None

    def _pump_loop(self) -> None:
        while not self._stop_event.is_set():
            events = self.bridge.drain(max_items=100)
            for ev in events:
                try:
                    if isinstance(ev, DoneEvent):
                        self._capture_done_state(ev)
                    elif isinstance(ev, ErrorEvent):
                        self.task = None
                    payload = serialize_event(ev, task_id=self.active_task_id)
                    self._notify_fn("event", payload)
                except Exception as exc:
                    logger.warning("Failed to serialize bridge event: %s", exc)
            self._stop_event.wait(0.03)

    def shutdown(self) -> None:
        if self.task is not None and self.task.running:
            self.task.cancel()
            self.task.join(timeout=2.0)
        self._stop_event.set()
        self._pump_thread.join(timeout=1.0)
        import shutil
        shutil.rmtree(self.dirs.cache / "previews", ignore_errors=True)


def handle_app_init(ctx: BridgeContext, _params: dict[str, Any]) -> dict[str, Any]:
    ctx.settings = load_settings(ctx.dirs.config)
    if ctx.settings.export.output_dir is not None:
        ctx.settings.export.output_dir = None
        save_settings(ctx.settings, ctx.dirs.config)
    tools_ok = True
    tools_error: str | None = None

    try:
        require_tools(ctx.settings.ffmpeg_override, ctx.settings.ffprobe_override)
        ctx.hw = detect_hardware(settings=ctx.settings, force_cpu=ctx.settings.force_cpu)
    except ToolMissingError as exc:
        tools_ok = False
        tools_error = str(exc)
        ctx.hw = None
    except VVCError as exc:
        tools_ok = False
        tools_error = str(exc)
        ctx.hw = None

    import os
    from bridge.model_handlers import is_model_cached
    from vvc.languages import get_ui_language_catalog

    whisper_model = ctx.settings.analysis.whisper_model or "base"
    skip_setup = os.environ.get("VVC_SKIP_ASSET_SETUP") == "1"
    is_fake = os.environ.get("VVC_FAKE_TRANSCRIBER") == "1"
    whisper_ready = skip_setup or is_fake or (is_model_cached(whisper_model, ctx.dirs.models) is not None)
    assets_ready = bool(skip_setup or (tools_ok and whisper_ready))

    return {
        "protocol_version": PROTOCOL_VERSION,
        "vvc_version": str(vvc.__version__),
        "dirs": serialize_app_dirs(ctx.dirs),
        "settings": serialize_app_settings(ctx.settings),
        "hardware": serialize_hardware_info(ctx.hw) if ctx.hw is not None else None,
        "tools_ok": tools_ok,
        "assets_ready": assets_ready,
        "tools_error": tools_error,
        "bundled_ffmpeg": bundled_ffmpeg_info(),
        "catalog": {
            "aspects": [
                {"key": p.key, "label": p.label, "ratio": list(p.ratio) if p.ratio else None, "hint": p.hint}
                for p in ASPECT_PRESETS
            ],
            "fit_modes": [{"key": m, "hint": FIT_HINTS.get(m, "")} for m in FIT_MODES],
            "formats": [
                {"ext": ext, "label": str(spec["label"]), "desc": str(spec["desc"])}
                for ext, spec in FORMATS.items()
            ],
            "quality_levels": list(QUALITY_LEVELS),
            "resolution_presets": [{"label": lbl, "height": h} for lbl, h in RESOLUTION_PRESETS],
            "mode_hints": dict(MODE_HINTS),
            "languages": get_ui_language_catalog(),
        },
    }


def handle_settings_get(ctx: BridgeContext, _params: dict[str, Any]) -> dict[str, Any]:
    ctx.settings = load_settings(ctx.dirs.config)
    ctx.settings.export.output_dir = None
    return serialize_app_settings(ctx.settings)


def handle_settings_set(ctx: BridgeContext, params: dict[str, Any]) -> dict[str, Any]:
    raw_settings = params.get("settings")
    if not isinstance(raw_settings, dict):
        raise RpcError(-32602, "Invalid params: 'settings' object is required.")
    sanitized = dict(raw_settings)
    if isinstance(sanitized.get("export"), dict):
        exp_copy = dict(sanitized["export"])
        exp_copy["output_dir"] = None
        sanitized["export"] = exp_copy
    updated = deserialize_app_settings(sanitized)
    updated.export.output_dir = None
    save_settings(updated, ctx.dirs.config)
    ctx.settings = updated
    return serialize_app_settings(ctx.settings)


def handle_selftest_run(ctx: BridgeContext, _params: dict[str, Any]) -> dict[str, Any]:
    from vvc.hardware import SelfTestItem

    items = run_self_test(ctx.hw, ctx.dirs)
    extend_selftest_items(ctx, items)
    bf = bundled_ffmpeg_info()
    if bf.get("bundled") and not ctx.settings.ffmpeg_override:
        ver = bf.get("version") or "unknown"
        items.append(
            SelfTestItem(
                name="Bundled FFmpeg",
                ok=True,
                detail=f"Bundled FFmpeg {ver}",
                fatal=False,
            )
        )
    return {
        "ok": bool(self_test_ok(items)),
        "items": [serialize_self_test_item(i) for i in items],
        "formatted": format_self_test(items),
    }


HANDLERS: dict[str, Callable[[BridgeContext, dict[str, Any]], Any]] = {
    "app.init": handle_app_init,
    "settings.get": handle_settings_get,
    "settings.set": handle_settings_set,
    "selftest.run": handle_selftest_run,
    "video.probe": handle_video_probe,
    "analysis.start": handle_analysis_start,
    "analysis.is_cached": handle_analysis_is_cached,
    "analysis.list_cached": handle_analysis_list_cached,
    "analysis.load_cached": handle_analysis_load_cached,
    "analysis.rank": handle_analysis_rank,
    "analysis.cancel": handle_task_cancel,
    "cache.info": handle_cache_info,
    "cache.clear": handle_cache_clear,
    "cache.delete_video": handle_cache_delete_video,
    "ollama.test": handle_ollama_test,
    "ollama.status": handle_ollama_status,
    "thumbs.get": handle_thumbs_get,
    "frame.get": handle_frame_get,
    "clips.update": handle_clips_update,
    "clips.remove": handle_clips_remove,
    "clips.restore": handle_clips_restore,
    "reframe.preview": handle_reframe_preview,
    "reframe.plan": handle_reframe_plan,
    "captions.events": handle_captions_events,
    "captions.exact_frame": handle_captions_exact_frame,
    "captions.retranscribe": handle_captions_retranscribe,
    "preview.clip": handle_preview_clip,
    "preview.play_external": handle_preview_play_external,
    "export.preflight": handle_export_preflight,
    "export.start": handle_export_start,
    "export.cancel": handle_task_cancel,
    "download.fetch": handle_download_fetch,
    "download.reselect": handle_download_reselect,
    "download.preflight": handle_download_preflight,
    "download.start": handle_download_start,
    "download.cancel": handle_task_cancel,
    "download.thumb": handle_download_thumb,
    "download.history.list": handle_download_history_list,
    "download.history.remove": handle_download_history_remove,
    "download.history.clear": handle_download_history_clear,
    "download.history.verify": handle_download_history_verify,
    "download.engine.status": handle_download_engine_status,
    "download.engine.check_update": handle_download_engine_check_update,
    "download.engine.update": handle_download_engine_update,
    "download.engine.revert": handle_download_engine_revert,
    "download.engine.restart": handle_download_engine_restart,
    "report.open": handle_report_open,
    "models.status": handle_models_status,
    "models.ensure": handle_models_ensure,
    "requirements.check": handle_requirements_check,
    "requirements.ensure": handle_requirements_ensure,
    "nllb.status": handle_nllb_status,
    "nllb.download": handle_nllb_download,
    "assets.ensure": handle_assets_ensure,
    "debug.active_procs": handle_debug_active_procs,
    "debug.inject_fixture": handle_debug_inject_fixture,
}
