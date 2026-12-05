"""Serialization and deserialization helpers for the VVC JSON-RPC bridge."""
from __future__ import annotations

import math
from dataclasses import asdict
from pathlib import Path
from typing import Any

import numpy as np

from vvc.config import (
    AppSettings,
    _parse_analysis_settings,
    _parse_export_settings,
)
from vvc.core.events import DoneEvent, ErrorEvent, Event, ItemEvent, LogEvent, ProgressEvent
from vvc.hardware import HardwareInfo, SelfTestItem
from vvc.models import (
    AnalysisResult,
    AnalysisSettings,
    AudioFeatures,
    Candidate,
    CaptionStyle,
    ExportResult,
    ExportSettings,
    ScoredClip,
    Segment,
    Transcript,
    VideoInfo,
    VisualFeatures,
    Word,
)
from vvc.platform_utils import AppDirs

MAX_SIGNAL_POINTS = 4000


def _clean_float(val: float) -> float | None:
    if math.isnan(val) or math.isinf(val):
        return None
    return float(val)


def downsample_array(arr: np.ndarray, max_points: int = MAX_SIGNAL_POINTS) -> list[float | None]:
    """Downsample a 1D numpy array to <= max_points, converting NaN/Inf to None."""
    n = int(arr.size)
    if n == 0:
        return []
    if n <= max_points:
        return [_clean_float(float(x)) for x in arr]
    indices = np.linspace(0, n - 1, num=max_points, dtype=int)
    return [_clean_float(float(arr[i])) for i in indices]


def serialize_app_dirs(dirs: AppDirs) -> dict[str, str]:
    return {
        "config": str(dirs.config),
        "cache": str(dirs.cache),
        "logs": str(dirs.logs),
        "models": str(dirs.models),
        "temp": str(dirs.temp),
    }


def serialize_video_info(info: VideoInfo) -> dict[str, Any]:
    return {
        "path": str(info.path),
        "duration": float(info.duration),
        "width": int(info.width),
        "height": int(info.height),
        "fps": float(info.fps),
        "video_codec": str(info.video_codec),
        "audio_codec": str(info.audio_codec) if info.audio_codec is not None else None,
        "has_audio": bool(info.has_audio),
        "size_bytes": int(info.size_bytes),
        "bit_rate": int(info.bit_rate),
        "rotation": int(info.rotation),
    }


def serialize_word(word: Word) -> dict[str, Any]:
    return {
        "text": str(word.text),
        "start": float(word.start),
        "end": float(word.end),
        "prob": float(word.prob),
    }


def serialize_segment(seg: Segment) -> dict[str, Any]:
    return {
        "text": str(seg.text),
        "start": float(seg.start),
        "end": float(seg.end),
        "words": [serialize_word(w) for w in seg.words],
    }


def serialize_transcript(transcript: Transcript) -> dict[str, Any]:
    return {
        "language": str(transcript.language),
        "segments": [serialize_segment(s) for s in transcript.segments],
    }


def serialize_audio_features(audio: AudioFeatures) -> dict[str, Any]:
    return {
        "hop_s": float(audio.hop_s),
        "duration": float(audio.duration),
        "rms_db": downsample_array(audio.rms_db),
        "silent": [bool(x) for x in audio.silent[:MAX_SIGNAL_POINTS]],
        "spikes_t": [
            round(float(i * audio.hop_s), 3)
            for i in np.where(audio.spikes)[0]
        ] if audio.spikes.size > 0 else [],
        "onset": downsample_array(audio.onset),
    }


def serialize_visual_features(visual: VisualFeatures) -> dict[str, Any]:
    return {
        "step_s": float(visual.step_s),
        "duration": float(visual.duration),
        "frame_w": int(visual.frame_w),
        "frame_h": int(visual.frame_h),
        "motion": downsample_array(visual.motion),
        "cuts": [float(c) for c in visual.cuts],
        "face_cx": downsample_array(visual.face_cx),
        "face_cy": downsample_array(visual.face_cy),
        "face_w": downsample_array(visual.face_w),
        "face_h": downsample_array(visual.face_h),
        "face_backend": str(visual.face_backend),
    }


def serialize_candidate(cand: Candidate) -> dict[str, Any]:
    return {
        "start": float(cand.start),
        "end": float(cand.end),
        "boundary_quality": float(cand.boundary_quality),
    }


def serialize_scored_clip(clip: ScoredClip) -> dict[str, Any]:
    return {
        "id": int(clip.id),
        "rank": int(clip.rank),
        "start": float(clip.start),
        "end": float(clip.end),
        "final_score": int(clip.final_score),
        "text_score": float(clip.text_score),
        "audio_score": float(clip.audio_score),
        "visual_score": float(clip.visual_score),
        "sentiment": float(clip.sentiment),
        "wpm": float(clip.wpm),
        "boundary_quality": float(clip.boundary_quality),
        "hook_text": str(clip.hook_text),
        "text": str(clip.text),
        "hook_mode": str(clip.hook_mode),
        "approved": bool(clip.approved),
    }


def serialize_analysis_summary(result: AnalysisResult) -> dict[str, Any]:
    all_words = result.transcript.all_words()
    spikes_t = (
        [round(float(i * result.audio.hop_s), 3) for i in np.where(result.audio.spikes)[0]]
        if result.audio.spikes.size > 0
        else []
    )
    rms_ds = downsample_array(result.audio.rms_db)
    n_faces = int((result.visual.face_w > 0).sum()) if result.visual.face_w.size > 0 else 0

    return {
        "video": serialize_video_info(result.video),
        "whisper_model": str(result.whisper_model),
        "language": str(result.transcript.language),
        "language_hint": result.language_hint,
        "pipeline_version": int(result.pipeline_version),
        "created_at": float(result.created_at),
        "counts": {
            "words": len(all_words),
            "spikes": len(spikes_t),
            "faces": n_faces,
            "cuts": len(result.visual.cuts),
        },
        "signals": {
            "duration": float(result.video.duration),
            "speech_intervals": [[float(w.start), float(w.end)] for w in all_words],
            "face_track": {
                "step_s": float(result.visual.step_s),
                "frame_w": int(result.visual.frame_w),
                "frame_h": int(result.visual.frame_h),
                "face_backend": str(result.visual.face_backend),
                "cx": downsample_array(result.visual.face_cx),
                "cy": downsample_array(result.visual.face_cy),
                "w": downsample_array(result.visual.face_w),
                "h": downsample_array(result.visual.face_h),
            },
        },
        "transcript_segments": [serialize_segment(s) for s in result.transcript.segments],
    }


def serialize_caption_style(style: CaptionStyle) -> dict[str, Any]:
    return asdict(style)


def serialize_analysis_settings(settings: AnalysisSettings) -> dict[str, Any]:
    return asdict(settings)


def serialize_export_settings(settings: ExportSettings) -> dict[str, Any]:
    data = asdict(settings)
    data["output_dir"] = str(settings.output_dir) if settings.output_dir is not None else None
    return data


def serialize_app_settings(settings: AppSettings) -> dict[str, Any]:
    return {
        "analysis": serialize_analysis_settings(settings.analysis),
        "export": serialize_export_settings(settings.export),
        "ffmpeg_override": str(settings.ffmpeg_override),
        "ffprobe_override": str(settings.ffprobe_override),
        "appearance": str(settings.appearance),
        "last_input_dir": str(settings.last_input_dir),
        "force_cpu": bool(settings.force_cpu),
        "recent_videos": [str(x) for x in settings.recent_videos[:8]],
        "window_geometry": str(settings.window_geometry),
    }


def deserialize_app_settings(raw: dict[str, Any]) -> AppSettings:
    defaults = AppSettings()
    analysis = _parse_analysis_settings(raw.get("analysis", {}))
    export = _parse_export_settings(raw.get("export", {}))
    raw_recents = raw.get("recent_videos", [])
    recent_videos = [str(x) for x in raw_recents if isinstance(x, str)][:8] if isinstance(raw_recents, list) else []
    return AppSettings(
        analysis=analysis,
        export=export,
        ffmpeg_override=str(raw.get("ffmpeg_override", defaults.ffmpeg_override)),
        ffprobe_override=str(raw.get("ffprobe_override", defaults.ffprobe_override)),
        appearance=str(raw.get("appearance", defaults.appearance)),
        last_input_dir=str(raw.get("last_input_dir", defaults.last_input_dir)),
        force_cpu=bool(raw.get("force_cpu", defaults.force_cpu)),
        recent_videos=recent_videos,
        window_geometry=str(raw.get("window_geometry", defaults.window_geometry)),
    )


def serialize_export_result(res: ExportResult) -> dict[str, Any]:
    return {
        "clip_id": int(res.clip_id),
        "ok": bool(res.ok),
        "path": str(res.path) if res.path is not None else None,
        "mode": str(res.mode),
        "encoder": str(res.encoder),
        "seconds": float(res.seconds),
        "error": str(res.error) if res.error is not None else None,
        "notes": [str(n) for n in res.notes],
    }


def serialize_hardware_info(hw: HardwareInfo) -> dict[str, Any]:
    return {
        "os_name": str(hw.os_name),
        "arch": str(hw.arch),
        "ffmpeg_path": str(hw.ffmpeg_path),
        "ffprobe_path": str(hw.ffprobe_path),
        "ffmpeg_version": str(hw.ffmpeg_version),
        "encoders": sorted(str(e) for e in hw.encoders),
        "has_libx264": bool(hw.has_libx264),
        "has_subtitles_filter": bool(hw.has_subtitles_filter),
        "cuda_available": bool(hw.cuda_available),
        "cuda_device_name": str(hw.cuda_device_name),
        "whisper_device": str(hw.whisper_device),
        "whisper_compute": str(hw.whisper_compute),
        "h264_encoder": {
            "name": str(hw.h264_encoder.name),
            "hardware": bool(hw.h264_encoder.hardware),
        },
        "notes": [str(n) for n in hw.notes],
        "summary": hw.summary(),
    }


def serialize_self_test_item(item: SelfTestItem) -> dict[str, Any]:
    return {
        "name": str(item.name),
        "ok": bool(item.ok),
        "detail": str(item.detail),
        "fatal": bool(item.fatal),
    }


def serialize_event_payload(payload: Any) -> Any:
    if payload is None:
        return None
    if isinstance(payload, ExportResult):
        return serialize_export_result(payload)
    if isinstance(payload, VideoInfo):
        return serialize_video_info(payload)
    if isinstance(payload, ScoredClip):
        return serialize_scored_clip(payload)
    if isinstance(payload, AnalysisResult):
        return serialize_analysis_summary(payload)
    if isinstance(payload, HardwareInfo):
        return serialize_hardware_info(payload)
    if isinstance(payload, tuple) and len(payload) == 2 and isinstance(payload[0], AnalysisResult):
        res, clips = payload
        return {
            "analysis": serialize_analysis_summary(res),
            "clips": [serialize_scored_clip(c) for c in clips if isinstance(c, ScoredClip)],
        }
    if isinstance(payload, list):
        return [serialize_event_payload(x) for x in payload]
    if isinstance(payload, dict):
        return {str(k): serialize_event_payload(v) for k, v in payload.items()}
    if isinstance(payload, Path):
        return str(payload)
    return payload


def serialize_event(event: Event, task_id: str | None = None) -> dict[str, Any]:
    base: dict[str, Any] = {"kind": event.kind}
    if task_id is not None:
        base["task_id"] = task_id

    if isinstance(event, LogEvent):
        base["type"] = "log"
        base["level"] = event.level
        base["text"] = event.text
    elif isinstance(event, ProgressEvent):
        base["type"] = "progress"
        base["stage"] = event.stage
        base["fraction"] = float(event.fraction)
        base["message"] = event.message
        base["eta_s"] = float(event.eta_s) if event.eta_s is not None else None
        if event.telemetry is not None:
            base["telemetry"] = event.telemetry
    elif isinstance(event, ItemEvent):
        base["type"] = "item"
        base["name"] = event.name
        base["payload"] = serialize_event_payload(event.payload)
    elif isinstance(event, DoneEvent):
        base["type"] = "done"
        base["cancelled"] = bool(event.cancelled)
        base["payload"] = serialize_event_payload(event.payload)
    elif isinstance(event, ErrorEvent):
        base["type"] = "error"
        base["message"] = event.user_message or event.message
        base["traceback"] = event.traceback
        base["code"] = event.code
        base["user_message"] = event.user_message or event.message
        base["user_hint"] = event.user_hint
        base["retryable"] = bool(event.retryable)
        base["technical_detail"] = event.technical_detail
    return base
