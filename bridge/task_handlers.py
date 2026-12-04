"""Task, probe, media, cache, and Ollama RPC handlers for the VVC bridge."""
from __future__ import annotations

import base64
import hashlib
import logging
import math
import threading
from pathlib import Path
from typing import TYPE_CHECKING, Any

from vvc.analysis.text import OllamaClient
from vvc.config import save_settings
from vvc.core.events import CancelToken, ProgressFn
from vvc.core.pipeline import AnalysisPipeline, make_analysis_task, make_export_task, make_rank_task
from vvc.core.workers import BackgroundTask
from vvc.media.preview import grab_frame
from vvc.models import ScoredClip, Segment, Transcript, VVCError, Word

from bridge.serialize import (
    serialize_scored_clip,
    serialize_video_info,
)

if TYPE_CHECKING:
    from bridge.handlers import BridgeContext

logger = logging.getLogger("vvc.bridge.tasks")


class _FakeTranscriber:
    """Deterministic offline transcriber used only when VVC_FAKE_TRANSCRIBER=1 for E2E tests."""

    name = "fake-transcriber"

    def transcribe(
        self,
        wav_path: Path | Any,
        language: str | None,
        cancel: CancelToken,
        on_progress: ProgressFn | None = None,
    ) -> Transcript:
        import wave

        cancel.raise_if_cancelled()
        if on_progress:
            on_progress(0.5, "Fake transcribing...")
        dur = 10.0
        if hasattr(wav_path, "shape") and hasattr(wav_path, "__len__"):
            dur = max(6.0, len(wav_path) / 16000.0)
        else:
            try:
                with wave.open(str(wav_path), "rb") as wf:
                    frames = wf.getnframes()
                    rate = wf.getframerate() or 16000
                    dur = max(6.0, frames / float(rate))
            except Exception:
                pass

        phrase = ["Wait", "until", "you", "see", "this", "amazing", "studio", "workflow!"]
        segments: list[Segment] = []
        t = 0.5
        while t + 5.0 < dur:
            words = [
                Word(text=w, start=round(t + i * 0.55, 2), end=round(t + i * 0.55 + 0.45, 2), prob=0.99)
                for i, w in enumerate(phrase)
            ]
            segments.append(Segment(text=" ".join(phrase), start=words[0].start, end=words[-1].end, words=words))
            t += 6.0
        if on_progress:
            on_progress(1.0, "Done")
        return Transcript(language=language or "en", segments=segments)


def _require_hw(ctx: BridgeContext) -> Any:
    if ctx.hw is None:
        raise VVCError("Hardware tools are not initialized or FFmpeg is missing.")
    return ctx.hw


def handle_video_probe(ctx: BridgeContext, params: dict[str, Any]) -> dict[str, Any]:
    from vvc.media.probe import probe

    _cancel_prewarm()
    hw = _require_hw(ctx)
    raw_path = params.get("path")
    if not isinstance(raw_path, str) or not raw_path.strip():
        raise VVCError("Video path is required.")
    video_path = Path(raw_path).resolve()
    if not video_path.is_file():
        raise VVCError(f"Video file not found: {video_path}")

    info = probe(hw.ffprobe_path, video_path)
    ctx.video = info
    ctx.analysis = None
    ctx.clips = []

    str_path = str(video_path)
    recents = [p for p in ctx.settings.recent_videos if p != str_path]
    ctx.settings.recent_videos = [str_path] + recents[:7]
    save_settings(ctx.settings, ctx.dirs.config)

    return serialize_video_info(info)


def handle_assets_ensure(ctx: BridgeContext, params: dict[str, Any]) -> dict[str, Any]:
    import os
    from bridge.handlers import RpcError
    from bridge.model_handlers import ensure_whisper_model, is_model_cached
    from vvc.core.assets import ensure_all_required_assets

    if ctx.busy():
        raise RpcError(-32003, "Another background task is already running.")

    whisper_model = str(params.get("whisper_model") or ctx.settings.analysis.whisper_model or "base").strip()
    include_deno = bool(params.get("include_deno", False))

    def task(cancel: CancelToken, emit: Any) -> dict[str, Any]:
        from vvc.hardware import detect_hardware

        if emit is not None:
            emit.progress("assets", 0.0, "Starting first-time setup…")

        fake_mode = os.environ.get("VVC_FAKE_TRANSCRIBER") == "1"
        whisper_ready = fake_mode or is_model_cached(whisper_model, ctx.dirs.models) is not None

        class _ScaledAssetsEmit:
            def __init__(self, inner: Any, scale_max: float) -> None:
                self._inner = inner
                self._scale_max = scale_max

            def progress(self, stage: str, frac: float, msg: str = "", **kw: Any) -> None:
                scaled = max(0.0, min(1.0, frac)) * self._scale_max
                self._inner.progress(stage, scaled, msg, **kw)

            def __getattr__(self, name: str) -> Any:
                return getattr(self._inner, name)

        assets_emit = emit if whisper_ready else _ScaledAssetsEmit(emit, 0.35)
        res = ensure_all_required_assets(
            ctx.dirs,
            whisper_model=whisper_model,
            include_deno=include_deno,
            emit=assets_emit,
            cancel=cancel,
        )
        if not fake_mode:
            ensure_whisper_model(
                whisper_model,
                ctx.dirs.models,
                emit=emit,
                cancel=cancel,
                kind="assets",
                base_frac=0.35,
                span_frac=0.60,
            )
        if emit is not None:
            emit.progress("assets", 0.98, "Almost ready…")
        ctx.hw = detect_hardware(settings=ctx.settings, force_cpu=ctx.settings.force_cpu)
        return res

    task_id = ctx.next_task_id()
    ctx.active_task_id = task_id
    ctx.task = BackgroundTask(kind="assets", target=task, bridge=ctx.bridge)
    ctx.task.start()
    return {"task_id": task_id}


def handle_analysis_start(ctx: BridgeContext, params: dict[str, Any]) -> dict[str, Any]:
    import os
    from bridge.handlers import RpcError

    if ctx.busy():
        raise RpcError(-32003, "Another background task is already running.")

    _cancel_prewarm()
    import shutil
    shutil.rmtree(ctx.dirs.cache / "previews", ignore_errors=True)

    raw_path = params.get("path")
    video_path = Path(raw_path).resolve() if isinstance(raw_path, str) and raw_path.strip() else (ctx.video.path if ctx.video else None)
    if video_path is None:
        raise VVCError("No video selected for analysis.")

    force = bool(params.get("force", False))
    use_fake = os.environ.get("VVC_FAKE_TRANSCRIBER") == "1"

    if use_fake:
        hw = _require_hw(ctx)

        def task(cancel: CancelToken, emit: Any) -> Any:
            pipeline = AnalysisPipeline(
                hw=hw,
                settings=ctx.settings.analysis,
                dirs=ctx.dirs,
                cache=ctx.cache,
                emit=emit,
                cancel=cancel,
                transcriber=_FakeTranscriber(),
            )
            res, clips = pipeline.run(video_path, force=force)
            _prewarm_clips_async(ctx, hw, res, clips)
            return res, clips
    else:
        from bridge.model_handlers import ensure_whisper_model
        from vvc.core.assets import ensure_all_required_assets
        from vvc.hardware import detect_hardware
        from vvc.languages import recommended_model_for_language

        def task(cancel: CancelToken, emit: Any) -> Any:
            effective_model = recommended_model_for_language(
                ctx.settings.analysis.language,
                ctx.settings.analysis.whisper_model,
                auto_upgrade=ctx.settings.analysis.auto_model_for_language,
            )
            ensure_all_required_assets(
                ctx.dirs,
                whisper_model=effective_model,
                emit=emit,
                cancel=cancel,
            )
            if ctx.hw is None:
                ctx.hw = detect_hardware(settings=ctx.settings, force_cpu=ctx.settings.force_cpu)
            ensure_whisper_model(
                effective_model,
                ctx.dirs.models,
                emit=emit,
                cancel=cancel,
            )
            inner_task = make_analysis_task(
                video_path=video_path,
                settings=ctx.settings.analysis,
                hw=ctx.hw,
                dirs=ctx.dirs,
                cache=ctx.cache,
                force=force,
            )
            res, clips = inner_task(cancel, emit)
            _prewarm_clips_async(ctx, ctx.hw, res, clips)
            return res, clips

    task_id = ctx.next_task_id()
    ctx.active_task_id = task_id
    ctx.task = BackgroundTask(kind="analyze", target=task, bridge=ctx.bridge)
    ctx.task.start()
    return {"task_id": task_id}


def handle_analysis_rank(ctx: BridgeContext, _params: dict[str, Any]) -> dict[str, Any]:
    from bridge.handlers import RpcError

    if ctx.busy():
        raise RpcError(-32003, "Another background task is already running.")

    _cancel_prewarm()
    import shutil
    shutil.rmtree(ctx.dirs.cache / "previews", ignore_errors=True)
    hw = _require_hw(ctx)
    if ctx.analysis is None:
        raise VVCError("Run video analysis before re-ranking.")

    inner_rank = make_rank_task(
        result=ctx.analysis,
        settings=ctx.settings.analysis,
        hw=hw,
        dirs=ctx.dirs,
    )
    analysis_ref = ctx.analysis

    def task(cancel: CancelToken, emit: Any) -> Any:
        clips = inner_rank(cancel, emit)
        _prewarm_clips_sync(ctx, hw, analysis_ref, clips, cancel=cancel, emit=emit)
        return clips
    task_id = ctx.next_task_id()
    ctx.active_task_id = task_id
    ctx.task = BackgroundTask(kind="rank", target=task, bridge=ctx.bridge)
    ctx.task.start()
    return {"task_id": task_id}


def handle_analysis_is_cached(ctx: BridgeContext, params: dict[str, Any]) -> dict[str, Any]:
    raw_path = params.get("path")
    video_path = Path(raw_path).resolve() if isinstance(raw_path, str) and raw_path.strip() else (ctx.video.path if ctx.video else None)
    if video_path is None or ctx.cache is None:
        return {"cached": False}
    try:
        hit = ctx.cache.load(video_path, ctx.settings.analysis.whisper_model, ctx.settings.analysis.language)
        return {"cached": hit is not None}
    except Exception:
        return {"cached": False}


def handle_analysis_list_cached(ctx: BridgeContext, _params: dict[str, Any]) -> dict[str, Any]:
    if ctx.cache is None:
        return {"items": []}
    return {"items": ctx.cache.list_cached_videos(limit=12)}


def handle_analysis_load_cached(ctx: BridgeContext, params: dict[str, Any]) -> dict[str, Any]:
    from bridge.serialize import serialize_analysis_summary, serialize_scored_clip, serialize_video_info
    from vvc.analysis.candidates import generate_candidates
    from vvc.analysis.scoring import score_candidates, select_qualified_clips
    from vvc.config import MIN_CLIP_SCORE_THRESHOLD

    raw_path = str(params.get("path") or "").strip()
    if not raw_path:
        raise VVCError("'path' is required.")
    if ctx.cache is None:
        raise VVCError("Analysis cache is not initialized.")

    video_path = Path(raw_path).resolve()
    loaded = ctx.cache.load_latest_for_video(
        video_path,
        ctx.settings.analysis.whisper_model,
        ctx.settings.analysis.language,
    )
    if loaded is None:
        raise VVCError("No cached analysis found for this video.")

    res, clips = loaded
    if clips is None:
        from vvc.core.events import CancelToken

        req_min = max(5.0, float(ctx.settings.analysis.min_duration))
        req_max = max(req_min + 1.0, float(ctx.settings.analysis.max_duration))
        eff_min = min(req_min, max(3.0, res.video.duration * 0.4)) if res.video.duration < req_min else req_min
        eff_max = min(req_max, max(eff_min + 1.0, res.video.duration))
        cands = generate_candidates(
            transcript=res.transcript,
            audio=res.audio,
            visual=res.visual,
            duration=res.video.duration,
            min_len=eff_min,
            max_len=eff_max,
        )
        scored = score_candidates(
            candidates=cands,
            analysis=res,
            settings=ctx.settings.analysis,
            llm=None,
            cancel=CancelToken(),
        )
        clips = select_qualified_clips(clips=scored, min_score=MIN_CLIP_SCORE_THRESHOLD)
        try:
            ctx.cache.save_clips(res.video.path, res.whisper_model, res.language_hint, clips)
        except Exception:
            pass

    ctx.video = res.video
    ctx.analysis = res
    ctx.clips = clips
    ctx.removed_clips = []

    if ctx.hw is not None and clips:
        _prewarm_clips_async(ctx, ctx.hw, res, clips)

    return {
        "video": serialize_video_info(res.video),
        "analysis": serialize_analysis_summary(res),
        "clips": [serialize_scored_clip(c) for c in clips],
    }


def _persist_clips(ctx: BridgeContext) -> None:
    if ctx.cache is not None and ctx.analysis is not None:
        try:
            ctx.cache.save_clips(
                ctx.analysis.video.path,
                ctx.analysis.whisper_model,
                ctx.analysis.language_hint,
                ctx.clips,
            )
        except Exception:
            pass


def handle_task_cancel(ctx: BridgeContext, _params: dict[str, Any]) -> dict[str, Any]:
    if ctx.task is not None and ctx.task.running:
        ctx.task.cancel()
        return {"cancelled": True}
    return {"cancelled": False}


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


def _wipe_dir_contents(path: Path) -> int:
    import shutil

    if not path.is_dir():
        return 0
    removed = 0
    for entry in list(path.iterdir()):
        try:
            if entry.is_dir():
                shutil.rmtree(entry, ignore_errors=True)
            else:
                entry.unlink(missing_ok=True)
            removed += 1
        except OSError:
            pass
    return removed


def handle_cache_info(ctx: BridgeContext, _params: dict[str, Any]) -> dict[str, Any]:
    total = int(ctx.cache.size_bytes())
    for sub in ("previews", "camera_paths", "thumbs"):
        total += _dir_bytes(ctx.dirs.cache / sub)
    return {"size_bytes": total}


def handle_cache_clear(ctx: BridgeContext, _params: dict[str, Any]) -> dict[str, Any]:
    _cancel_prewarm()
    removed = int(ctx.cache.clear())
    for sub in ("previews", "camera_paths", "thumbs"):
        removed += _wipe_dir_contents(ctx.dirs.cache / sub)
    _wipe_dir_contents(ctx.dirs.temp)

    ctx.video = None
    ctx.analysis = None
    ctx.clips = []
    ctx.removed_clips = []
    ctx.download_cache.clear()
    return {"removed": removed, "size_bytes": int(handle_cache_info(ctx, {})["size_bytes"])}


def handle_cache_delete_video(ctx: BridgeContext, params: dict[str, Any]) -> dict[str, Any]:
    raw_path = str(params.get("path") or "").strip()
    if not raw_path:
        raise VVCError("'path' is required.")
    target = Path(raw_path).resolve()
    if ctx.analysis is not None and ctx.analysis.video.path.resolve() == target:
        _cancel_prewarm()
    removed = int(ctx.cache.delete_video(target))
    if ctx.analysis is not None and ctx.analysis.video.path.resolve() == target:
        ctx.analysis = None
        ctx.clips = []
        ctx.removed_clips = []
    return {"removed": removed, "size_bytes": int(handle_cache_info(ctx, {})["size_bytes"])}


def handle_ollama_test(_ctx: BridgeContext, params: dict[str, Any]) -> dict[str, Any]:
    url = str(params.get("url") or "http://localhost:11434")
    model = str(params.get("model") or "qwen2.5:3b")
    client = OllamaClient(url=url, model=model, log=lambda _m: None)
    return {"available": bool(client.available())}


def handle_ollama_status(ctx: BridgeContext, _params: dict[str, Any]) -> dict[str, Any]:
    client = OllamaClient(
        url=ctx.settings.analysis.ollama_url,
        model=ctx.settings.analysis.ollama_model,
        log=lambda _m: None,
    )
    connected = bool(client.available())
    return {
        "connected": connected,
        "model": client.model if connected else None,
    }


def handle_thumbs_get(ctx: BridgeContext, params: dict[str, Any]) -> dict[str, Any]:
    hw = _require_hw(ctx)
    raw_path = params.get("path")
    video_path = Path(raw_path).resolve() if isinstance(raw_path, str) else (ctx.video.path if ctx.video else None)
    if video_path is None or not video_path.is_file():
        raise VVCError("Video file not found.")

    timestamps = params.get("timestamps")
    if not isinstance(timestamps, list):
        timestamps = [0.5]
    max_width = int(params.get("max_width", 240))

    thumbs_dir = ctx.dirs.cache / "thumbs"
    thumbs_dir.mkdir(parents=True, exist_ok=True)
    out: list[dict[str, Any]] = []

    ranges = params.get("ranges")
    if isinstance(ranges, list) and ranges:
        from bridge.review_helpers import pick_non_black_thumb

        for item in ranges:
            if not isinstance(item, (list, tuple)) or len(item) < 2:
                continue
            t0 = max(0.0, float(item[0]))
            t1 = max(t0 + 0.1, float(item[1]))
            picked = pick_non_black_thumb(hw.ffmpeg_path, video_path, t0, t1, thumbs_dir, max_width)
            if picked is not None:
                out.append({"t": picked[0], "path": str(picked[1])})
        return {"thumbs": out}

    for raw_t in timestamps:
        t = max(0.0, float(raw_t))
        key = hashlib.md5(f"{video_path}_{t:.2f}_{max_width}".encode()).hexdigest()[:14]
        out_file = thumbs_dir / f"thumb_{key}.png"
        if not out_file.is_file():
            raw_bytes = grab_frame(hw.ffmpeg_path, video_path, t, max_width=max_width)
            if raw_bytes:
                out_file.write_bytes(raw_bytes)
        if out_file.is_file():
            out.append({"t": t, "path": str(out_file)})

    return {"thumbs": out}


def handle_frame_get(ctx: BridgeContext, params: dict[str, Any]) -> dict[str, Any]:
    import struct

    hw = _require_hw(ctx)
    raw_path = params.get("path")
    video_path = Path(raw_path).resolve() if isinstance(raw_path, str) else (ctx.video.path if ctx.video else None)
    if video_path is None or not video_path.is_file():
        raise VVCError("Video file not found.")

    t = max(0.0, float(params.get("t", 0.0)))
    max_width = int(params.get("max_width", 640))
    vf_prefix = str(params.get("vf_prefix") or params.get("vfPrefix") or "")
    raw_bytes = grab_frame(hw.ffmpeg_path, video_path, t, max_width=max_width, vf_prefix=vf_prefix)
    if not raw_bytes:
        return {"data_url": "", "width": 0, "height": 0}
    w, h = 0, 0
    if len(raw_bytes) >= 24 and raw_bytes[:8] == b"\x89PNG\r\n\x1a\n":
        w, h = struct.unpack(">II", raw_bytes[16:24])
    b64 = base64.b64encode(raw_bytes).decode("ascii")
    return {"data_url": f"data:image/png;base64,{b64}", "width": int(w), "height": int(h)}


def handle_reframe_preview(ctx: BridgeContext, params: dict[str, Any]) -> dict[str, Any]:
    import numpy as np
    from vvc.media.reframe import final_size, preview_filter

    if ctx.video is None:
        raise VVCError("No video loaded.")

    aspect = str(params.get("aspect", ctx.settings.export.aspect))
    fit = str(params.get("fit", ctx.settings.export.fit))
    face_aware = bool(params.get("face_aware", ctx.settings.export.face_aware))
    output_height = int(params.get("output_height", ctx.settings.export.output_height))
    t0 = float(params.get("t0", 0.0))
    t1 = float(params.get("t1", ctx.video.duration))

    visual = ctx.analysis.visual if ctx.analysis is not None else None
    out_w, out_h = final_size(aspect, fit, ctx.video.width, ctx.video.height, output_height)
    vf_str, _, _ = preview_filter(
        aspect=aspect,
        fit=fit,
        info=ctx.video,
        visual=visual,
        t0=t0,
        t1=t1,
        face_aware=face_aware,
    )
    if output_height > 0 and out_w > 0 and out_h > 0:
        scale_part = f"scale={out_w}:{out_h}:flags=lanczos"
        vf_str = f"{vf_str},{scale_part}" if vf_str else scale_part

    face_pct: int | None = None
    face_backend = visual.face_backend if visual is not None else "none"
    face_rect: dict[str, float] | None = None
    if visual is not None and visual.face_cx.size > 0 and visual.step_s > 0:
        i0 = max(0, int(math.floor(t0 / visual.step_s)))
        i1 = min(visual.face_cx.size, max(i0 + 1, int(math.ceil(t1 / visual.step_s))))
        win = visual.face_cx[i0:i1]
        if win.size > 0:
            face_pct = int(round(100.0 * float(np.sum(~np.isnan(win))) / float(win.size)))
        t_cur = float(params.get("t", t0))
        idx = min(visual.face_cx.size - 1, max(0, int(t_cur / visual.step_s)))
        cx = float(visual.face_cx[idx])
        cy = float(visual.face_cy[idx])
        fw = float(visual.face_w[idx])
        fh = float(visual.face_h[idx])
        if not math.isnan(cx) and not math.isnan(cy) and fw > 0 and fh > 0:
            face_rect = {"x": cx - fw / 2.0, "y": cy - fh / 2.0, "w": fw, "h": fh}

    # Normalized crop rectangle [0..1]
    crop_rect = {"x": 0.0, "y": 0.0, "w": 1.0, "h": 1.0}
    if ctx.video.width > 0 and ctx.video.height > 0 and out_w > 0 and out_h > 0:
        src_r = ctx.video.width / ctx.video.height
        tgt_r = out_w / out_h
        if fit == "Crop to fill" and abs(src_r - tgt_r) > 0.005:
            if tgt_r < src_r:
                cw_norm = tgt_r / src_r
                cx_norm = 0.5 - cw_norm / 2.0
                if face_aware and face_rect is not None:
                    fcx = face_rect["x"] + face_rect["w"] / 2.0
                    cx_norm = max(0.0, min(1.0 - cw_norm, fcx - cw_norm / 2.0))
                crop_rect = {"x": cx_norm, "y": 0.0, "w": cw_norm, "h": 1.0}
            else:
                ch_norm = src_r / tgt_r
                cy_norm = 0.5 - ch_norm / 2.0
                crop_rect = {"x": 0.0, "y": cy_norm, "w": 1.0, "h": ch_norm}

    return {
        "out_w": int(out_w),
        "out_h": int(out_h),
        "vf_prefix": vf_str,
        "face_presence_pct": face_pct,
        "face_backend": face_backend,
        "crop_rect": crop_rect,
        "face_rect": face_rect,
    }


_PREVIEW_INFLIGHT_LOCK = threading.Lock()
_PREVIEW_INFLIGHT: dict[str, threading.Event] = {}

_PREWARM_LOCK = threading.Lock()
_PREWARM_CANCEL: CancelToken | None = None


def _cancel_prewarm() -> None:
    global _PREWARM_CANCEL
    with _PREWARM_LOCK:
        tok = _PREWARM_CANCEL
        _PREWARM_CANCEL = None
    if tok is not None:
        tok.cancel()


import atexit
atexit.register(_cancel_prewarm)

DEFAULT_PREVIEW_CACHE_TTL_DAYS = 7.0
DEFAULT_PREVIEW_CACHE_MAX_BYTES = 2 * 1024 * 1024 * 1024  # 2 GB


def _is_protected_cache_file(name: str, inflight_keys: set[str]) -> bool:
    if name.startswith(".") or ".tmp" in name or name.endswith(".tmp"):
        return True
    for key in inflight_keys:
        if key and key in name:
            return True
    return False


def cleanup_preview_cache(
    cache_dir: Path,
    *,
    max_age_days: float = DEFAULT_PREVIEW_CACHE_TTL_DAYS,
    max_bytes: int = DEFAULT_PREVIEW_CACHE_MAX_BYTES,
    inflight_keys: set[str] | None = None,
    now: float | None = None,
) -> dict[str, int]:
    """Evict expired (TTL) and excess (LRU > max_bytes -> <= 80%) files in previews and camera_paths."""
    import os
    import time

    if inflight_keys is None:
        with _PREVIEW_INFLIGHT_LOCK:
            active_keys = set(_PREVIEW_INFLIGHT.keys())
    else:
        active_keys = set(inflight_keys)

    cur_time = time.time() if now is None else float(now)
    cutoff = cur_time - max(0.0, float(max_age_days)) * 86400.0
    target_dirs = (cache_dir / "previews", cache_dir / "camera_paths")

    removed_ttl = 0
    removed_lru = 0
    freed_bytes = 0
    survivors: list[tuple[float, int, Path]] = []

    for d in target_dirs:
        if not d.is_dir():
            continue
        try:
            with os.scandir(d) as it:
                for entry in it:
                    try:
                        if not entry.is_file(follow_symlinks=False):
                            continue
                        if _is_protected_cache_file(entry.name, active_keys):
                            continue
                        st = entry.stat(follow_symlinks=False)
                    except OSError:
                        continue

                    last_used = max(float(st.st_mtime), float(st.st_atime))
                    size = int(st.st_size)
                    p = Path(entry.path)
                    if last_used < cutoff:
                        try:
                            p.unlink()
                            removed_ttl += 1
                            freed_bytes += size
                        except OSError:
                            pass
                    else:
                        survivors.append((last_used, size, p))
        except OSError:
            continue

    total_bytes = sum(item[1] for item in survivors)
    if max_bytes >= 0 and total_bytes > max_bytes:
        target_bytes = int(max_bytes * 0.80)
        survivors.sort(key=lambda item: item[0])
        for _last_used, size, p in survivors:
            if total_bytes <= target_bytes:
                break
            try:
                p.unlink()
                total_bytes -= size
                removed_lru += 1
                freed_bytes += size
            except OSError:
                continue

    return {
        "removed_ttl": removed_ttl,
        "removed_lru": removed_lru,
        "freed_bytes": freed_bytes,
        "remaining_bytes": total_bytes,
    }


def cleanup_preview_cache_async(
    cache_dir: Path,
    *,
    max_age_days: float = DEFAULT_PREVIEW_CACHE_TTL_DAYS,
    max_bytes: int = DEFAULT_PREVIEW_CACHE_MAX_BYTES,
) -> threading.Thread:
    """Run cleanup_preview_cache in a non-blocking daemon thread."""

    def _worker() -> None:
        try:
            cleanup_preview_cache(cache_dir, max_age_days=max_age_days, max_bytes=max_bytes)
        except Exception as exc:
            logger.debug("Preview cache cleanup error: %s", exc)

    t = threading.Thread(target=_worker, name="vvc-preview-cache-cleanup", daemon=True)
    t.start()
    return t


def _preview_cache_key(
    video_path: Path,
    start: float,
    end: float,
    max_height: int,
    aspect: str,
    fit: str,
    speaker_focus: bool,
    captions_on: bool,
    cap_style: Any,
    transcript: Any,
) -> str:
    import json
    from dataclasses import asdict

    tr_sig = sum(len(s.words) for s in transcript.segments) if transcript is not None else 0
    tr_lang = transcript.language if transcript is not None else ""
    style_sig = json.dumps(asdict(cap_style), sort_keys=True)
    key_src = f"{video_path}:{start:.3f}:{end:.3f}:{max_height}:{aspect}:{fit}:{speaker_focus}"
    return hashlib.sha1(key_src.encode("utf-8")).hexdigest()[:16]


def _camera_path_cache_file(
    cache_dir: Path,
    video_path: Path,
    start: float,
    end: float,
    aspect: str,
    fps: float,
    speaker_focus: bool,
    join_cuts: list[float],
) -> Path:
    cuts_sig = ",".join(f"{t:.3f}" for t in join_cuts)
    key_src = f"{video_path}:{start:.3f}:{end:.3f}:{aspect}:{fps:.3f}:{speaker_focus}:{cuts_sig}"
    key = hashlib.sha1(key_src.encode("utf-8")).hexdigest()[:16]
    return cache_dir / "camera_paths" / f"cam_{key}.npy"


def _get_or_build_camera_path(
    *,
    cache_dir: Path,
    ffmpeg_path: Path,
    models_dir: Path,
    video_info: Any,
    visual: Any,
    audio: Any,
    start: float,
    end: float,
    aspect: str,
    fps: float,
    speaker_focus: bool,
    join_cuts: list[float],
) -> Any:
    import numpy as np
    from vvc.media.active_speaker import build_speaker_camera_path
    from vvc.media.reframe import build_frame_camera_path

    cam_file = _camera_path_cache_file(
        cache_dir, video_info.path, start, end, aspect, fps, speaker_focus, join_cuts,
    )
    if cam_file.is_file():
        try:
            return np.load(cam_file, allow_pickle=False)
        except Exception:
            pass

    path_arr = None
    if speaker_focus and (models_dir / "light_asd_ava.model").is_file():
        path_arr = build_speaker_camera_path(
            ffmpeg_path=ffmpeg_path,
            models_dir=models_dir,
            video=video_info,
            t0=start,
            t1=end,
            aspect=aspect,
            fps=fps,
            audio=audio,
        )
    if path_arr is None:
        path_arr = build_frame_camera_path(
            video_info,
            visual,
            start,
            end,
            aspect,
            fps=fps,
            extra_cut_times=join_cuts,
        )

    try:
        cam_file.parent.mkdir(parents=True, exist_ok=True)
        tmp_cam = cam_file.with_suffix(".tmp.npy")
        np.save(tmp_cam, path_arr, allow_pickle=False)
        tmp_cam.replace(cam_file)
    except Exception:
        pass

    return path_arr


def _preview_encoder_args(hw: Any, out_w: int, out_h: int, fps: float) -> list[str]:
    if getattr(hw, "h264_encoder", None) and hw.h264_encoder.hardware:
        enc_name = hw.h264_encoder.name
        if enc_name == "h264_videotoolbox":
            return [
                "-c:v", "h264_videotoolbox",
                "-b:v", "1400k",
                "-maxrate", "2100k",
                "-allow_sw", "1",
                "-pix_fmt", "yuv420p",
            ]
        from vvc.media.encoders import video_args

        return video_args(hw.h264_encoder, quality=0, out_w=out_w, out_h=out_h, fps=fps)
    return ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "30", "-pix_fmt", "yuv420p"]


def _render_clip_preview_file(
    *,
    ctx: BridgeContext,
    hw: Any,
    video_path: Path,
    video_info: Any,
    transcript: Any,
    visual: Any,
    audio: Any,
    start: float,
    end: float,
    max_height: int,
    aspect: str,
    fit: str,
    speaker_focus: bool,
    captions_on: bool,
    cap_style: Any,
    face_aware: bool,
    out_path: Path,
    key: str,
) -> Path:
    import tempfile
    from vvc.config import FIT_CROP
    from vvc.media.captions import build_ass, subtitles_filter
    from vvc.media.preview import render_preview_clip
    from vvc.media.reframe import final_size, preview_filter
    from vvc.media.reframe_render import render_reframed
    from vvc.media.trim_silence import find_speech_segments

    if out_path.is_file() and out_path.stat().st_size > 0:
        return out_path

    # Coordinate concurrent renders of the exact same preview key
    wait_ev: threading.Event | None = None
    own_ev: threading.Event | None = None
    with _PREVIEW_INFLIGHT_LOCK:
        existing = _PREVIEW_INFLIGHT.get(key)
        if existing is not None:
            wait_ev = existing
        else:
            own_ev = threading.Event()
            _PREVIEW_INFLIGHT[key] = own_ev

    if wait_ev is not None:
        wait_ev.wait(timeout=120.0)
        if out_path.is_file() and out_path.stat().st_size > 0:
            return out_path

    try:
        if out_path.is_file() and out_path.stat().st_size > 0:
            return out_path

        out_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_out = out_path.with_name(f".{out_path.stem}.{threading.get_ident()}.tmp.mp4")

        if video_info is None:
            render_preview_clip(hw.ffmpeg_path, video_path, start, end, tmp_out, max_height=max_height)
            tmp_out.replace(out_path)
            return out_path

        segs = find_speech_segments(transcript, start, end)
        join_cuts = [s for s, _ in segs[1:]]
        use_subpixel_pipe = aspect != "Original" and fit == FIT_CROP

        if use_subpixel_pipe:
            fps = video_info.fps if video_info.fps > 0 else 30.0
            out_w, out_h = final_size(aspect, fit, video_info.width, video_info.height, max_height)
            path_arr = _get_or_build_camera_path(
                cache_dir=ctx.dirs.cache,
                ffmpeg_path=hw.ffmpeg_path,
                models_dir=ctx.dirs.models,
                video_info=video_info,
                visual=visual,
                audio=audio,
                start=start,
                end=end,
                aspect=aspect,
                fps=fps,
                speaker_focus=speaker_focus,
                join_cuts=join_cuts,
            )
            with tempfile.TemporaryDirectory(prefix="vvc_prev_") as _tmp_dir:
                vf_extra: list[str] = []
                pipe_cwd: Path | None = None
                enc_args = _preview_encoder_args(hw, out_w, out_h, fps)
                try:
                    render_reframed(
                        ffmpeg_path=hw.ffmpeg_path,
                        src=video_path,
                        t0=start,
                        t1=end,
                        path=path_arr,
                        fps=fps,
                        src_w=video_info.width,
                        src_h=video_info.height,
                        out_w=out_w,
                        out_h=out_h,
                        enc_input_args=[],
                        enc_args=enc_args,
                        audio_args=["-c:a", "aac", "-b:a", "64k"],
                        dst=tmp_out,
                        vf_extra=vf_extra,
                        faststart=True,
                        cwd=pipe_cwd,
                    )
                except Exception:
                    if enc_args[1] != "libx264":
                        render_reframed(
                            ffmpeg_path=hw.ffmpeg_path,
                            src=video_path,
                            t0=start,
                            t1=end,
                            path=path_arr,
                            fps=fps,
                            src_w=video_info.width,
                            src_h=video_info.height,
                            out_w=out_w,
                            out_h=out_h,
                            enc_input_args=[],
                            enc_args=["-c:v", "libx264", "-preset", "ultrafast", "-crf", "30", "-pix_fmt", "yuv420p"],
                            audio_args=["-c:a", "aac", "-b:a", "64k"],
                            dst=tmp_out,
                            vf_extra=vf_extra,
                            faststart=True,
                            cwd=pipe_cwd,
                        )
                    else:
                        raise
        else:
            vf_str, _, _ = preview_filter(
                aspect=aspect,
                fit=fit,
                info=video_info,
                visual=visual,
                t0=start,
                t1=end,
                face_aware=face_aware,
            )
            render_preview_clip(hw.ffmpeg_path, video_path, start, end, tmp_out, max_height=max_height, vf_prefix=vf_str)

        tmp_out.replace(out_path)
        return out_path
    finally:
        if own_ev is not None:
            with _PREVIEW_INFLIGHT_LOCK:
                _PREVIEW_INFLIGHT.pop(key, None)
            own_ev.set()


def _prewarm_clips_sync(
    ctx: BridgeContext,
    hw: Any,
    analysis: Any,
    clips: list[ScoredClip],
    cancel: CancelToken | None = None,
    emit: Any = None,
) -> None:
    import concurrent.futures

    if not clips or analysis is None:
        return
    exp = ctx.settings.export
    ordered_clips = sorted(clips, key=lambda c: c.rank)
    total = len(ordered_clips)

    def _render_one(idx_clip: tuple[int, ScoredClip]) -> None:
        idx, clip = idx_clip
        if cancel is not None and cancel.is_set():
            return
        if emit is not None:
            try:
                frac = 0.90 + 0.09 * (idx - 1) / max(1, total)
                emit.progress("rank", frac, f"Preparing clip previews ({idx}/{total})…")
            except Exception:
                pass
        key = _preview_cache_key(
            analysis.video.path,
            clip.start,
            clip.end,
            480,
            exp.aspect,
            exp.fit,
            exp.speaker_focus,
            exp.captions,
            exp.caption_style,
            analysis.transcript,
        )
        out_path = ctx.dirs.cache / "previews" / f"prev_{key}.mp4"
        if out_path.is_file() and out_path.stat().st_size > 0:
            return
        if cancel is not None and cancel.is_set():
            return
        try:
            _render_clip_preview_file(
                ctx=ctx,
                hw=hw,
                video_path=analysis.video.path,
                video_info=analysis.video,
                transcript=analysis.transcript,
                visual=analysis.visual,
                audio=analysis.audio,
                start=clip.start,
                end=clip.end,
                max_height=480,
                aspect=exp.aspect,
                fit=exp.fit,
                speaker_focus=exp.speaker_focus,
                captions_on=exp.captions,
                cap_style=exp.caption_style,
                face_aware=exp.face_aware,
                out_path=out_path,
                key=key,
            )
        except Exception as exc:
            logger.debug("Preview prewarm failed for clip %s: %s", clip.id, exc)

    if emit is not None or total <= 1:
        for item in enumerate(ordered_clips, start=1):
            if cancel is not None and cancel.is_set():
                return
            _render_one(item)
    else:
        with concurrent.futures.ThreadPoolExecutor(max_workers=2, thread_name_prefix="vvc-prewarm") as pool:
            futures = [pool.submit(_render_one, item) for item in enumerate(ordered_clips, start=1)]
            for fut in futures:
                if cancel is not None and cancel.is_set():
                    for pending in futures:
                        pending.cancel()
                    break
                try:
                    fut.result()
                except Exception:
                    pass
    if cancel is None or not cancel.is_set():
        cleanup_preview_cache_async(ctx.dirs.cache)


def _prewarm_clips_async(ctx: BridgeContext, hw: Any, analysis: Any, clips: list[ScoredClip]) -> CancelToken:
    global _PREWARM_CANCEL
    new_tok = CancelToken()
    with _PREWARM_LOCK:
        old_tok = _PREWARM_CANCEL
        _PREWARM_CANCEL = new_tok
    if old_tok is not None:
        old_tok.cancel()
    t = threading.Thread(
        target=_prewarm_clips_sync,
        args=(ctx, hw, analysis, list(clips)),
        kwargs={"cancel": new_tok},
        name="vvc-preview-prewarm",
        daemon=True,
    )
    t.start()
    return new_tok


def handle_preview_clip(ctx: BridgeContext, params: dict[str, Any]) -> dict[str, Any]:
    hw = _require_hw(ctx)
    raw_path = params.get("path")
    video_path = Path(raw_path).resolve() if isinstance(raw_path, str) else (ctx.video.path if ctx.video else None)
    if video_path is None or not video_path.is_file():
        raise VVCError("Video file not found.")

    start = max(0.0, float(params.get("start", 0.0)))
    end = max(start + 0.2, float(params.get("end", start + 5.0)))
    max_height = int(params.get("max_height", 480))

    exp = ctx.settings.export
    aspect = str(params.get("aspect", exp.aspect))
    fit = str(params.get("fit", exp.fit))
    speaker_focus = bool(params.get("speaker_focus", exp.speaker_focus))
    captions_on = bool(params.get("captions", exp.captions))
    cap_style = exp.caption_style

    transcript = ctx.analysis.transcript if ctx.analysis is not None else None
    visual = ctx.analysis.visual if ctx.analysis is not None else None
    audio = ctx.analysis.audio if ctx.analysis is not None else None
    video_info = ctx.video if (ctx.video is not None and ctx.video.path.resolve() == video_path) else None

    key = _preview_cache_key(
        video_path, start, end, max_height, aspect, fit, speaker_focus, captions_on, cap_style, transcript,
    )
    out_path = ctx.dirs.cache / "previews" / f"prev_{key}.mp4"

    if out_path.is_file() and out_path.stat().st_size > 0:
        return {"path": str(out_path)}

    rendered = _render_clip_preview_file(
        ctx=ctx,
        hw=hw,
        video_path=video_path,
        video_info=video_info,
        transcript=transcript,
        visual=visual,
        audio=audio,
        start=start,
        end=end,
        max_height=max_height,
        aspect=aspect,
        fit=fit,
        speaker_focus=speaker_focus,
        captions_on=captions_on,
        cap_style=cap_style,
        face_aware=exp.face_aware,
        out_path=out_path,
        key=key,
    )
    return {"path": str(rendered)}


def handle_preview_play_external(ctx: BridgeContext, params: dict[str, Any]) -> dict[str, Any]:
    import hashlib
    from vvc.media.preview import render_preview_clip
    from vvc.media.reframe import preview_filter
    from vvc.platform_utils import open_path

    hw = _require_hw(ctx)
    raw_path = params.get("path")
    video_path = Path(raw_path).resolve() if isinstance(raw_path, str) else (ctx.video.path if ctx.video else None)
    if video_path is None or not video_path.is_file():
        raise VVCError("Video file not found.")

    start = max(0.0, float(params.get("start", 0.0)))
    end = max(start + 0.2, float(params.get("end", start + 5.0)))
    aspect = str(params.get("aspect", ctx.settings.export.aspect))
    fit = str(params.get("fit", ctx.settings.export.fit))
    face_aware = bool(params.get("face_aware", ctx.settings.export.face_aware))

    vf_str = ""
    if ctx.video is not None:
        visual = ctx.analysis.visual if ctx.analysis is not None else None
        vf_str, _, _ = preview_filter(
            aspect=aspect,
            fit=fit,
            info=ctx.video,
            visual=visual,
            t0=start,
            t1=end,
            face_aware=face_aware,
        )

    key = hashlib.sha1(f"{video_path}:{start:.3f}:{end:.3f}:{aspect}:{fit}:{face_aware}:{vf_str}".encode()).hexdigest()[:12]
    out_path = ctx.dirs.cache / "previews" / f"preview_{key}.mp4"
    if not out_path.is_file() or out_path.stat().st_size == 0:
        render_preview_clip(hw.ffmpeg_path, video_path, start, end, out_path, max_height=720, vf_prefix=vf_str)
    open_path(out_path)
    return {"mode": "system", "path": str(out_path)}


def handle_debug_active_procs(_ctx: BridgeContext, _params: dict[str, Any]) -> dict[str, Any]:
    from vvc.platform_utils import _ACTIVE_PROCESSES

    alive = sum(1 for p in list(_ACTIVE_PROCESSES) if p.poll() is None)
    return {"active": alive}


def handle_debug_inject_fixture(ctx: BridgeContext, params: dict[str, Any]) -> dict[str, Any]:
    import dataclasses
    import os
    import time
    import numpy as np
    from vvc.config import PIPELINE_VERSION
    from vvc.models import AnalysisResult, AudioFeatures, VisualFeatures
    from bridge.serialize import serialize_analysis_summary, serialize_scored_clip

    if os.environ.get("VVC_ENABLE_TEST_FIXTURES") != "1":
        raise VVCError("Test fixtures are disabled in production mode.")

    if ctx.video is None:
        raise VVCError("Probe a video first.")

    count = int(params.get("count", 100))
    duration = float(params.get("duration", 1200.0))
    words = [
        Word(text=w, start=i * 0.5 + 0.2, end=i * 0.5 + 0.6, prob=0.98)
        for i, w in enumerate(["Wait", "until", "you", "see", "this", "amazing", "viral", "studio", "moment", "right", "now"] * 100)
        if i * 0.5 + 0.6 < duration
    ]
    seg = Segment(text=" ".join(w.text for w in words), start=0.2, end=min(duration, len(words) * 0.5 + 0.6), words=words)
    n_audio = max(10, int(duration / 0.5))
    audio = AudioFeatures(
        hop_s=0.5,
        duration=duration,
        rms_db=np.linspace(-30.0, -5.0, n_audio, dtype=np.float32),
        silent=np.zeros(n_audio, dtype=bool),
        spikes=(np.arange(n_audio) % 20 == 5),
        onset=np.full(n_audio, 0.5, dtype=np.float32),
    )
    n_vis = max(10, int(duration / 1.0))
    visual = VisualFeatures(
        step_s=1.0,
        duration=duration,
        frame_w=ctx.video.width,
        frame_h=ctx.video.height,
        motion=np.full(n_vis, 0.4, dtype=np.float32),
        cuts=[float(t) for t in range(15, int(duration), 30)],
        face_cx=np.full(n_vis, 0.5, dtype=np.float32),
        face_cy=np.full(n_vis, 0.4, dtype=np.float32),
        face_w=np.full(n_vis, 0.2, dtype=np.float32),
        face_h=np.full(n_vis, 0.3, dtype=np.float32),
        face_backend="yunet",
    )
    res = AnalysisResult(
        video=dataclasses.replace(ctx.video, duration=duration),
        transcript=Transcript(language="en", segments=[seg]),
        audio=audio,
        visual=visual,
        whisper_model="tiny",
        language_hint=None,
        pipeline_version=PIPELINE_VERSION,
        created_at=time.time(),
    )
    clips = [
        ScoredClip(
            id=i + 1,
            rank=i + 1,
            start=float((i * 10) % max(10, int(duration) - 35)),
            end=float(((i * 10) % max(10, int(duration) - 35)) + 25.0),
            final_score=max(30, 98 - (i % 65)),
            text_score=0.85,
            audio_score=0.75,
            visual_score=0.70,
            sentiment=0.4,
            wpm=145.0,
            boundary_quality=0.9,
            hook_text=f"Hook #{i + 1}: Wait until you see this amazing studio moment",
            text="Wait until you see this amazing studio moment right now",
            hook_mode="heuristic",
            approved=i < 10,
        )
        for i in range(count)
    ]
    ctx.analysis = res
    ctx.clips = clips
    from vvc.core.events import DoneEvent
    ctx.bridge.put(DoneEvent(kind="analyze", payload=(res, clips), cancelled=False))
    return {
        "analysis": serialize_analysis_summary(res),
        "clips": [serialize_scored_clip(c) for c in clips],
    }


def handle_report_open(ctx: BridgeContext, params: dict[str, Any]) -> dict[str, Any]:
    raw_dir = params.get("output_dir")
    out_dir = Path(raw_dir) if isinstance(raw_dir, str) and raw_dir.strip() else ctx.settings.export.output_dir
    if out_dir is None:
        return {"csv_path": None, "json_path": None}
    csv_p = out_dir / "viral_report.csv"
    json_p = out_dir / "viral_report.json"
    return {
        "csv_path": str(csv_p) if csv_p.is_file() else None,
        "json_path": str(json_p) if json_p.is_file() else None,
    }


def handle_clips_update(ctx: BridgeContext, params: dict[str, Any]) -> dict[str, Any]:
    raw_clips = params.get("clips")
    if not isinstance(raw_clips, list):
        raise VVCError("Invalid clips list.")
    updated: list[ScoredClip] = []
    for c in raw_clips:
        if not isinstance(c, dict):
            continue
        updated.append(
            ScoredClip(
                id=int(c["id"]),
                rank=int(c["rank"]),
                start=float(c["start"]),
                end=float(c["end"]),
                final_score=int(c["final_score"]),
                text_score=float(c["text_score"]),
                audio_score=float(c["audio_score"]),
                visual_score=float(c["visual_score"]),
                sentiment=float(c.get("sentiment", 0.0)),
                wpm=float(c.get("wpm", 0.0)),
                boundary_quality=float(c.get("boundary_quality", 0.0)),
                hook_text=str(c.get("hook_text", "")),
                text=str(c.get("text", "")),
                hook_mode=str(c.get("hook_mode", "heuristic")),
                approved=bool(c.get("approved", True)),
            )
        )
    ctx.clips = updated
    _persist_clips(ctx)
    serialized = [serialize_scored_clip(c) for c in updated]
    ctx.bridge.put(
        __import__("vvc.core.events", fromlist=["ItemEvent"]).ItemEvent(
            kind="clips", name="clips_updated", payload=serialized
        )
    )
    return {"ok": True, "count": len(updated), "clips": serialized}


def handle_reframe_plan(ctx: BridgeContext, params: dict[str, Any]) -> dict[str, Any]:
    from bridge.review_helpers import build_reframe_plan_payload

    if ctx.video is None:
        raise VVCError("No video loaded.")

    clip_id = params.get("clip_id")
    t0 = float(params.get("t0", 0.0))
    t1 = float(params.get("t1", ctx.video.duration))
    if clip_id is not None:
        cid = int(clip_id)
        for c in ctx.clips:
            if c.id == cid:
                t0 = c.start
                t1 = c.end
                break

    aspect = str(params.get("aspect", ctx.settings.export.aspect))
    fit = str(params.get("fit", ctx.settings.export.fit))
    face_aware = bool(params.get("face_aware", ctx.settings.export.face_aware))
    output_height = int(params.get("output_height", ctx.settings.export.output_height))
    visual = ctx.analysis.visual if ctx.analysis is not None else None

    return build_reframe_plan_payload(
        video_w=ctx.video.width,
        video_h=ctx.video.height,
        video_info=ctx.video,
        visual=visual,
        t0=t0,
        t1=t1,
        aspect=aspect,
        fit=fit,
        face_aware=face_aware,
        output_height=output_height,
    )


def handle_clips_remove(ctx: BridgeContext, params: dict[str, Any]) -> dict[str, Any]:
    from bridge.review_helpers import renumber_clips
    from bridge.serialize import serialize_scored_clip

    raw_ids = params.get("clip_ids")
    if not isinstance(raw_ids, list):
        raise VVCError("'clip_ids' list is required.")
    remove_set = {int(cid) for cid in raw_ids}
    kept: list[ScoredClip] = []
    for c in ctx.clips:
        if c.id in remove_set:
            if not any(r.id == c.id for r in ctx.removed_clips):
                ctx.removed_clips.append(c)
        else:
            kept.append(c)
    ctx.clips = renumber_clips(kept)
    _persist_clips(ctx)
    serialized = [serialize_scored_clip(c) for c in ctx.clips]
    ctx.bridge.put(
        __import__("vvc.core.events", fromlist=["ItemEvent"]).ItemEvent(
            kind="clips", name="clips_updated", payload=serialized
        )
    )
    return {
        "clips": serialized,
        "removed_clips": [serialize_scored_clip(c) for c in ctx.removed_clips],
    }


def handle_clips_restore(ctx: BridgeContext, params: dict[str, Any]) -> dict[str, Any]:
    from bridge.review_helpers import renumber_clips
    from bridge.serialize import serialize_scored_clip

    raw_ids = params.get("clip_ids")
    if not isinstance(raw_ids, list):
        raise VVCError("'clip_ids' list is required.")
    restore_set = {int(cid) for cid in raw_ids}
    still_removed: list[ScoredClip] = []
    restored: list[ScoredClip] = []
    for c in ctx.removed_clips:
        if c.id in restore_set:
            restored.append(c)
        else:
            still_removed.append(c)
    ctx.removed_clips = still_removed
    merged = sorted([*ctx.clips, *restored], key=lambda c: (-c.final_score, c.start))
    ctx.clips = renumber_clips(merged)
    _persist_clips(ctx)
    serialized = [serialize_scored_clip(c) for c in ctx.clips]
    ctx.bridge.put(
        __import__("vvc.core.events", fromlist=["ItemEvent"]).ItemEvent(
            kind="clips", name="clips_updated", payload=serialized
        )
    )
    return {
        "clips": serialized,
        "removed_clips": [serialize_scored_clip(c) for c in ctx.removed_clips],
    }


def handle_captions_events(ctx: BridgeContext, params: dict[str, Any]) -> dict[str, Any]:
    import dataclasses
    from bridge.caption_helpers import build_caption_events_payload

    if ctx.video is None or ctx.analysis is None:
        return {"out_w": 0, "out_h": 0, "font_family": "Helvetica Neue", "events": []}

    clip_id = params.get("clip_id")
    t0 = float(params.get("t0", 0.0))
    t1 = float(params.get("t1", ctx.video.duration))
    if clip_id is not None:
        cid = int(clip_id)
        for c in ctx.clips:
            if c.id == cid:
                t0, t1 = c.start, c.end
                break

    exp = ctx.settings.export
    raw_style = params.get("style") if isinstance(params.get("style"), dict) else dataclasses.asdict(exp.caption_style)
    return build_caption_events_payload(
        transcript=ctx.analysis.transcript,
        t0=t0,
        t1=t1,
        video_w=ctx.video.width,
        video_h=ctx.video.height,
        aspect=str(params.get("aspect", exp.aspect)),
        fit=str(params.get("fit", exp.fit)),
        output_height=int(params.get("output_height", exp.output_height)),
        raw_style=raw_style,
        word_edits=params.get("word_edits") if isinstance(params.get("word_edits"), dict) else None,
    )


def handle_captions_exact_frame(ctx: BridgeContext, params: dict[str, Any]) -> dict[str, Any]:
    import dataclasses
    from bridge.caption_helpers import render_exact_captioned_frame

    hw = _require_hw(ctx)
    if ctx.video is None:
        raise VVCError("No video loaded.")

    clip_id = params.get("clip_id")
    t0 = float(params.get("t0", 0.0))
    t1 = float(params.get("t1", ctx.video.duration))
    if clip_id is not None:
        cid = int(clip_id)
        for c in ctx.clips:
            if c.id == cid:
                t0, t1 = c.start, c.end
                break

    t = float(params.get("t", t0))
    exp = ctx.settings.export
    raw_style = params.get("style") if isinstance(params.get("style"), dict) else dataclasses.asdict(exp.caption_style)
    return render_exact_captioned_frame(
        ffmpeg_path=hw.ffmpeg_path,
        video_info=ctx.video,
        visual=ctx.analysis.visual if ctx.analysis else None,
        transcript=ctx.analysis.transcript if ctx.analysis else None,
        t0=t0,
        t1=t1,
        t=t,
        aspect=str(params.get("aspect", exp.aspect)),
        fit=str(params.get("fit", exp.fit)),
        face_aware=bool(params.get("face_aware", exp.face_aware)),
        output_height=int(params.get("output_height", exp.output_height)),
        burn_captions=bool(params.get("captions", exp.captions)),
        raw_style=raw_style,
        word_edits=params.get("word_edits") if isinstance(params.get("word_edits"), dict) else None,
        has_subtitles_filter=bool(hw.has_subtitles_filter),
    )


def _refresh_clips_from_transcript(ctx: BridgeContext) -> None:
    """Update clip text/hook_text from the current ctx.analysis.transcript and notify the UI."""
    import dataclasses
    from bridge.serialize import serialize_scored_clip
    from vvc.analysis.text import TextScorer
    from vvc.core.events import ItemEvent

    if ctx.analysis is None or not ctx.clips:
        return
    scorer = TextScorer(ctx.analysis.transcript)
    updated_clips: list[ScoredClip] = []
    for c in ctx.clips:
        t_res = scorer.score(c.start, c.end)
        clip_text = ctx.analysis.transcript.text_between(c.start, c.end)
        updated_clips.append(
            dataclasses.replace(
                c,
                text=clip_text,
                hook_text=t_res.hook_text or c.hook_text,
            )
        )
    ctx.clips = updated_clips
    _persist_clips(ctx)
    ctx.bridge.put(
        ItemEvent(
            kind="clips",
            name="clips_updated",
            payload=[serialize_scored_clip(c) for c in ctx.clips],
        )
    )


def handle_captions_retranscribe(ctx: BridgeContext, params: dict[str, Any]) -> dict[str, Any]:
    import dataclasses
    import os
    from bridge.serialize import serialize_scored_clip
    from vvc.analysis.audio import load_wav_mono, temp_wav
    from vvc.analysis.text import OllamaClient, build_translations_with_status
    from vvc.analysis.transcribe import create_transcriber
    from vvc.analysis.translate import NllbTranslator
    from vvc.config import DEFAULT_TRANSLATION_MODEL
    from vvc.core.events import CancelToken, Emitter

    raw_lang = params.get("language")
    if raw_lang is None or str(raw_lang).strip().lower() in ("", "auto"):
        language: str | None = None
    else:
        language = str(raw_lang).strip().lower()

    from vvc.analysis.script_guard import apply_language_postprocessing_and_guard
    from vvc.languages import get_asr_code, resolve_caption_language

    target_spec = resolve_caption_language(language)
    target_asr = target_spec.asr_code if target_spec is not None else None

    ctx.settings = dataclasses.replace(
        ctx.settings,
        analysis=dataclasses.replace(ctx.settings.analysis, language=language),
    )

    if ctx.video is None or ctx.analysis is None:
        return {"language": language or "auto", "updated": False}

    if not ctx.video.has_audio:
        return {"language": ctx.analysis.transcript.language or (language or "en"), "updated": False}

    lang_key = language if language else "auto"
    pre_tr = (ctx.analysis.translations or {}).get(lang_key)
    if pre_tr is not None and not pre_tr.is_empty:
        ctx.analysis = dataclasses.replace(ctx.analysis, transcript=pre_tr, language_hint=language)
        _refresh_clips_from_transcript(ctx)
        return {
            "language": pre_tr.language or lang_key,
            "updated": True,
            "clips": [serialize_scored_clip(c) for c in ctx.clips],
        }

    if ctx.analysis.language_hint == language and not ctx.analysis.transcript.is_empty:
        return {
            "language": ctx.analysis.transcript.language,
            "updated": False,
            "clips": [serialize_scored_clip(c) for c in ctx.clips],
        }

    # On-demand translation from source transcript before re-transcribing audio
    source_tr = (ctx.analysis.translations or {}).get("auto") or ctx.analysis.transcript
    source_asr = get_asr_code(source_tr.language)
    if target_asr is not None and not source_tr.is_empty and source_asr != target_asr:
        emit_tr = Emitter(kind="captions", sink=ctx.bridge.put)
        cand_llm = OllamaClient(
            url=ctx.settings.analysis.ollama_url,
            model=ctx.settings.analysis.ollama_model,
            log=emit_tr.log_fn(),
        )
        llm_tr = cand_llm if cand_llm.available() else None
        nllb_tr = NllbTranslator(
            model_dir=ctx.dirs.models / DEFAULT_TRANSLATION_MODEL,
            device="cpu",
            compute_type="int8",
        )
        outcome = build_translations_with_status(
            transcript=source_tr,
            target_languages=(language,),
            llm=llm_tr,
            nllb=nllb_tr,
            log=emit_tr.log_fn(),
        )
        translated_tr = outcome.translations.get(language) or outcome.translations.get(target_asr or "")
        if translated_tr is not None and not translated_tr.is_empty:
            translated_tr, _ = apply_language_postprocessing_and_guard(translated_tr, target_spec, emit=emit_tr)
            new_translations = dict(ctx.analysis.translations or {})
            new_translations[lang_key] = translated_tr
            ctx.analysis = dataclasses.replace(
                ctx.analysis,
                transcript=translated_tr,
                language_hint=language,
                translations=new_translations,
            )
            if ctx.cache is not None:
                try:
                    ctx.cache.save_translation(
                        ctx.video.path,
                        ctx.settings.analysis.whisper_model,
                        language,
                        outcome.engine_used,
                        translated_tr,
                    )
                except Exception:
                    pass
            _refresh_clips_from_transcript(ctx)
            return {
                "language": translated_tr.language or lang_key,
                "updated": True,
                "engine": outcome.engine_used,
                "clips": [serialize_scored_clip(c) for c in ctx.clips],
            }

    if ctx.cache is not None:
        cached = ctx.cache.load(ctx.video.path, ctx.settings.analysis.whisper_model, language)
        if cached is not None and not cached.transcript.is_empty:
            ctx.analysis = dataclasses.replace(ctx.analysis, transcript=cached.transcript, language_hint=language)
            _refresh_clips_from_transcript(ctx)
            return {
                "language": cached.transcript.language,
                "updated": True,
                "clips": [serialize_scored_clip(c) for c in ctx.clips],
            }

    hw = _require_hw(ctx)
    use_fake = os.environ.get("VVC_FAKE_TRANSCRIBER") == "1"
    cancel = CancelToken()
    emit = Emitter(kind="captions", sink=ctx.bridge.put)

    if use_fake:
        transcriber: Any = _FakeTranscriber()
        new_transcript = transcriber.transcribe(ctx.video.path, language=language, cancel=cancel)
    else:
        from bridge.model_handlers import ensure_whisper_model
        from vvc.languages import recommended_model_for_language

        effective_model = recommended_model_for_language(
            ctx.settings.analysis.language,
            ctx.settings.analysis.whisper_model,
            auto_upgrade=ctx.settings.analysis.auto_model_for_language,
        )
        ensure_whisper_model(
            effective_model,
            ctx.dirs.models,
            emit=emit,
            cancel=cancel,
        )
        transcriber = create_transcriber(
            settings=ctx.settings.analysis,
            hw=hw,
            models_dir=ctx.dirs.models,
            log=emit.log_fn(),
        )
        with temp_wav(hw.ffmpeg_path, ctx.video.path, cancel=cancel) as wav_path:
            audio_samples, _ = load_wav_mono(wav_path) if wav_path is not None else (None, 16000)
            audio_in: Any = audio_samples if audio_samples is not None else wav_path
            new_transcript = transcriber.transcribe(
                audio_in,
                language=target_asr,
                cancel=cancel,
            )

    new_transcript, _ = apply_language_postprocessing_and_guard(new_transcript, target_spec, emit=emit)

    new_translations = dict(ctx.analysis.translations or {})
    new_translations[lang_key] = new_transcript
    ctx.analysis = dataclasses.replace(
        ctx.analysis,
        transcript=new_transcript,
        language_hint=language,
        translations=new_translations,
    )
    if ctx.cache is not None:
        try:
            ctx.cache.save(ctx.analysis, language)
        except Exception:
            pass
    _refresh_clips_from_transcript(ctx)

    return {
        "language": new_transcript.language,
        "updated": True,
        "clips": [serialize_scored_clip(c) for c in ctx.clips],
    }


def handle_export_preflight(ctx: BridgeContext, params: dict[str, Any]) -> dict[str, Any]:
    from vvc.config import _parse_export_settings
    from bridge.export_helpers import compose_name_template, preflight_export

    if ctx.video is None:
        return {"items": []}

    raw_settings = params.get("settings")
    export_settings = _parse_export_settings(raw_settings) if isinstance(raw_settings, dict) else ctx.settings.export
    if export_settings.output_dir is None:
        return {"items": []}

    clip_ids_raw = params.get("clip_ids")
    if isinstance(clip_ids_raw, list):
        id_set = {int(cid) for cid in clip_ids_raw}
        target_clips = [c for c in ctx.clips if c.id in id_set]
    else:
        target_clips = [c for c in ctx.clips if c.approved]

    naming = params.get("naming") if isinstance(params.get("naming"), dict) else None
    template = compose_name_template(naming, len(target_clips), export_settings.name_template)
    items = preflight_export(
        out_dir=export_settings.output_dir,
        video_path=ctx.video.path,
        clips=target_clips,
        ext=export_settings.ext,
        template=template,
    )
    return {"items": items}


def handle_export_start(ctx: BridgeContext, params: dict[str, Any]) -> dict[str, Any]:
    from vvc.config import _parse_export_settings
    from bridge.export_helpers import compose_name_template, run_export_with_conflicts
    from bridge.handlers import RpcError

    if ctx.busy():
        raise RpcError(-32003, "Another background task is already running.")

    _cancel_prewarm()
    hw = _require_hw(ctx)
    if ctx.analysis is None:
        raise VVCError("Analyze a video before exporting.")

    raw_settings = params.get("settings")
    export_settings = _parse_export_settings(raw_settings) if isinstance(raw_settings, dict) else ctx.settings.export
    approved_clips = [c for c in ctx.clips if c.approved]
    naming = params.get("naming") if isinstance(params.get("naming"), dict) else None
    export_settings.name_template = compose_name_template(naming, len(approved_clips), export_settings.name_template)
    conflict_mode = str(params.get("conflict_mode") or "replace")
    raw_overrides = params.get("clip_caption_overrides")
    overrides: dict[int, dict[str, Any]] = {}
    if isinstance(raw_overrides, dict):
        for k, v in raw_overrides.items():
            if isinstance(v, dict):
                try:
                    overrides[int(k)] = v
                except ValueError:
                    pass
    word_edits = params.get("word_edits") if isinstance(params.get("word_edits"), dict) else None

    def _task(cancel: Any, emit: Any) -> list[Any]:
        from dataclasses import asdict, replace
        from vvc.config import _parse_caption_style
        from bridge.caption_helpers import apply_word_edits

        base_analysis = ctx.analysis
        assert base_analysis is not None
        patched_analysis = (
            replace(base_analysis, transcript=apply_word_edits(base_analysis.transcript, word_edits))
            if word_edits
            else base_analysis
        )
        if not overrides:
            return run_export_with_conflicts(
                analysis=patched_analysis,
                approved_clips=approved_clips,
                settings=export_settings,
                hw=hw,
                conflict_mode=conflict_mode,
                emit=emit,
                cancel=cancel,
                models_dir=ctx.dirs.models,
            )

        # Group approved clips by effective (captions, caption_style)
        groups: dict[str, tuple[bool, Any, list[ScoredClip]]] = {}
        for clip in approved_clips:
            ov = overrides.get(clip.id)
            eff_cap = bool(ov.get("captions", export_settings.captions)) if ov else export_settings.captions
            eff_style = (
                _parse_caption_style(ov["caption_style"])
                if ov and isinstance(ov.get("caption_style"), dict)
                else export_settings.caption_style
            )
            key = f"{eff_cap}:{sorted(asdict(eff_style).items())}"
            if key not in groups:
                groups[key] = (eff_cap, eff_style, [])
            groups[key][2].append(clip)

        all_results: list[Any] = []
        for eff_cap, eff_style, grp_clips in groups.values():
            grp_settings = replace(export_settings, captions=eff_cap, caption_style=eff_style)
            res = run_export_with_conflicts(
                analysis=patched_analysis,
                approved_clips=grp_clips,
                settings=grp_settings,
                hw=hw,
                conflict_mode=conflict_mode,
                emit=emit,
                cancel=cancel,
                models_dir=ctx.dirs.models,
            )
            all_results.extend(res)
        by_id = {r.clip_id: r for r in all_results}
        return [by_id[c.id] for c in approved_clips if c.id in by_id]

    task_id = ctx.next_task_id()
    ctx.active_task_id = task_id
    ctx.task = BackgroundTask(kind="export", target=_task, bridge=ctx.bridge)
    ctx.task.start()
    return {"task_id": task_id}
