"""Task, probe, media, cache, and Ollama RPC handlers for the VVC bridge."""
from __future__ import annotations

import base64
import hashlib
import logging
import math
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


def handle_analysis_start(ctx: BridgeContext, params: dict[str, Any]) -> dict[str, Any]:
    import os
    from bridge.handlers import RpcError

    if ctx.busy():
        raise RpcError(-32003, "Another background task is already running.")

    hw = _require_hw(ctx)
    raw_path = params.get("path")
    video_path = Path(raw_path).resolve() if isinstance(raw_path, str) and raw_path.strip() else (ctx.video.path if ctx.video else None)
    if video_path is None:
        raise VVCError("No video selected for analysis.")

    force = bool(params.get("force", False))
    use_fake = os.environ.get("VVC_FAKE_TRANSCRIBER") == "1"

    if use_fake:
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
            return pipeline.run(video_path, force=force)
    else:
        from bridge.model_handlers import ensure_whisper_model

        inner_task = make_analysis_task(
            video_path=video_path,
            settings=ctx.settings.analysis,
            hw=hw,
            dirs=ctx.dirs,
            cache=ctx.cache,
            force=force,
        )

        def task(cancel: CancelToken, emit: Any) -> Any:
            ensure_whisper_model(
                ctx.settings.analysis.whisper_model,
                ctx.dirs.models,
                emit=emit,
                cancel=cancel,
            )
            return inner_task(cancel, emit)

    task_id = ctx.next_task_id()
    ctx.active_task_id = task_id
    ctx.task = BackgroundTask(kind="analyze", target=task, bridge=ctx.bridge)
    ctx.task.start()
    return {"task_id": task_id}


def handle_analysis_rank(ctx: BridgeContext, _params: dict[str, Any]) -> dict[str, Any]:
    from bridge.handlers import RpcError

    if ctx.busy():
        raise RpcError(-32003, "Another background task is already running.")
    hw = _require_hw(ctx)
    if ctx.analysis is None:
        raise VVCError("Run video analysis before re-ranking.")

    task = make_rank_task(
        result=ctx.analysis,
        settings=ctx.settings.analysis,
        hw=hw,
        dirs=ctx.dirs,
    )
    task_id = ctx.next_task_id()
    ctx.active_task_id = task_id
    ctx.task = BackgroundTask(kind="rank", target=task, bridge=ctx.bridge)
    ctx.task.start()
    return {"task_id": task_id}


def handle_task_cancel(ctx: BridgeContext, _params: dict[str, Any]) -> dict[str, Any]:
    if ctx.task is not None and ctx.task.running:
        ctx.task.cancel()
        return {"cancelled": True}
    return {"cancelled": False}


def handle_cache_info(ctx: BridgeContext, _params: dict[str, Any]) -> dict[str, Any]:
    return {"size_bytes": int(ctx.cache.size_bytes())}


def handle_cache_clear(ctx: BridgeContext, _params: dict[str, Any]) -> dict[str, Any]:
    removed = int(ctx.cache.clear())
    return {"removed": removed, "size_bytes": int(ctx.cache.size_bytes())}


def handle_ollama_test(_ctx: BridgeContext, params: dict[str, Any]) -> dict[str, Any]:
    url = str(params.get("url") or "http://localhost:11434")
    model = str(params.get("model") or "qwen2.5:3b")
    client = OllamaClient(url=url, model=model, log=lambda _m: None)
    return {"available": bool(client.available())}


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


def handle_preview_clip(ctx: BridgeContext, params: dict[str, Any]) -> dict[str, Any]:
    from vvc.media.preview import render_preview_clip

    hw = _require_hw(ctx)
    raw_path = params.get("path")
    video_path = Path(raw_path).resolve() if isinstance(raw_path, str) else (ctx.video.path if ctx.video else None)
    if video_path is None or not video_path.is_file():
        raise VVCError("Video file not found.")

    start = max(0.0, float(params.get("start", 0.0)))
    end = max(start + 0.2, float(params.get("end", start + 5.0)))
    max_height = int(params.get("max_height", 480))

    key = hashlib.md5(f"{video_path}_{start:.2f}_{end:.2f}_{max_height}".encode()).hexdigest()[:14]
    out_path = ctx.dirs.cache / "previews" / f"prev_{key}.mp4"
    if not out_path.is_file():
        render_preview_clip(hw.ffmpeg_path, video_path, start, end, out_path, max_height=max_height)
    return {"path": str(out_path)}


def handle_preview_play_external(ctx: BridgeContext, params: dict[str, Any]) -> dict[str, Any]:
    from vvc.media.preview import find_ffplay, play_segment, render_preview_clip
    from vvc.platform_utils import open_path

    hw = _require_hw(ctx)
    raw_path = params.get("path")
    video_path = Path(raw_path).resolve() if isinstance(raw_path, str) else (ctx.video.path if ctx.video else None)
    if video_path is None or not video_path.is_file():
        raise VVCError("Video file not found.")

    start = max(0.0, float(params.get("start", 0.0)))
    end = max(start + 0.2, float(params.get("end", start + 5.0)))
    ffplay = find_ffplay(hw.ffmpeg_path)
    if ffplay is not None:
        play_segment(ffplay, video_path, start, end)
        return {"mode": "ffplay"}
    out_path = ctx.dirs.cache / "previews" / "external_preview.mp4"
    render_preview_clip(hw.ffmpeg_path, video_path, start, end, out_path)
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
    return build_caption_events_payload(
        transcript=ctx.analysis.transcript,
        t0=t0,
        t1=t1,
        video_w=ctx.video.width,
        video_h=ctx.video.height,
        aspect=str(params.get("aspect", exp.aspect)),
        fit=str(params.get("fit", exp.fit)),
        output_height=int(params.get("output_height", exp.output_height)),
        raw_style=params.get("style") if isinstance(params.get("style"), dict) else None,
        word_edits=params.get("word_edits") if isinstance(params.get("word_edits"), dict) else None,
    )


def handle_captions_exact_frame(ctx: BridgeContext, params: dict[str, Any]) -> dict[str, Any]:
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
        raw_style=params.get("style") if isinstance(params.get("style"), dict) else None,
        word_edits=params.get("word_edits") if isinstance(params.get("word_edits"), dict) else None,
        has_subtitles_filter=bool(hw.has_subtitles_filter),
    )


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
            )
            all_results.extend(res)
        by_id = {r.clip_id: r for r in all_results}
        return [by_id[c.id] for c in approved_clips if c.id in by_id]

    task_id = ctx.next_task_id()
    ctx.active_task_id = task_id
    ctx.task = BackgroundTask(kind="export", target=_task, bridge=ctx.bridge)
    ctx.task.start()
    return {"task_id": task_id}
