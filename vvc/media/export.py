from __future__ import annotations

import csv
import json
import logging
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import time
from collections import deque
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np

from vvc.config import ASPECTS, FORMATS, _migrate_aspect, _migrate_fit
from vvc.core.events import CancelToken, Emitter
from vvc.hardware import HardwareInfo
from vvc.media.active_speaker import build_speaker_camera_path
from vvc.media.captions import build_ass, subtitles_filter
from vvc.media.encoders import (
    audio_args,
    available_encoders,
    copy_compatible,
    pick_audio_encoder,
    select_video_encoder,
    video_args,
)
from vvc.media.probe import probe
from vvc.media.reframe import build_frame_camera_path, build_reframe, final_size
from vvc.media.reframe_render import render_reframed
from vvc.media.trim_silence import find_speech_segments
from vvc.models import (
    AudioFeatures,
    Cancelled,
    ExportResult,
    ExportSettings,
    ScoredClip,
    Transcript,
    VideoInfo,
    VisualFeatures,
    VVCError,
)
from vvc.platform_utils import (
    free_disk_bytes,
    get_app_dirs,
    popen_kwargs,
    safe_filename,
    unique_path,
)

logger = logging.getLogger("vvc.media.export")


@dataclass(frozen=True)
class BuiltCommand:
    """Pre-flight FFmpeg export command parameters."""
    cmd: list[str]
    mode: str
    notes: list[str]
    partial: Path
    final: Path
    cwd: Path | None
    encoder: str
    out_w: int = 0
    out_h: int = 0


def container_signature_ok(path: Path, ext: str) -> bool:
    """Verify binary container magic bytes to distinguish MP4, MOV, MKV, WEBM, and AVI."""
    try:
        with open(path, "rb") as fh:
            head = fh.read(64)
    except OSError:
        return False

    if ext == ".mp4":
        return head[4:8] == b"ftyp" and head[8:12] != b"qt  "
    if ext == ".mov":
        return head[4:8] == b"ftyp" and head[8:12] == b"qt  "
    if ext == ".mkv":
        return head[:4] == b"\x1a\x45\xdf\xa3" and b"matroska" in head
    if ext == ".webm":
        return head[:4] == b"\x1a\x45\xdf\xa3" and b"webm" in head
    if ext == ".avi":
        return head[:4] == b"RIFF" and head[8:12] == b"AVI "
    return True


def build_output_path(
    output_dir: Path,
    video_path: Path | str,
    clip: ScoredClip,
    ext: str,
    template: str,
) -> Path:
    """Format safe, unique output file path using template placeholders."""
    p_vid = Path(video_path) if isinstance(video_path, (str, Path)) else Path("source")
    stem = p_vid.stem
    score = clip.final_score
    rank = clip.rank
    clip_id = clip.id
    start = int(round(clip.start))
    end = int(round(clip.end))

    try:
        filename = template.format(
            score=score,
            stem=stem,
            rank=rank,
            id=clip_id,
            start=start,
            end=end,
        )
    except Exception:
        filename = f"score_{score:02d}_{stem}_{rank:02d}"

    cleaned = safe_filename(filename)
    if not cleaned.lower().endswith(ext.lower()):
        cleaned += ext

    return unique_path(output_dir / cleaned)


def build_command(
    ffmpeg: Path,
    info: VideoInfo,
    clip: ScoredClip,
    settings: ExportSettings,
    hw: HardwareInfo,
    transcript: Transcript | None,
    visual: VisualFeatures | None,
    final: Path,
    workdir: Path,
    force_software: bool = False,
    force_static_crop: bool = False,
) -> BuiltCommand:
    """Construct FFmpeg command line, filter chain, and execution context for a clip."""
    spec = FORMATS.get(settings.ext)
    if not spec:
        raise VVCError(f"Unsupported export container format: '{settings.ext}'")

    notes: list[str] = []
    clip_dur = max(0.1, clip.end - clip.start)
    partial = final.parent / f".{final.stem}.partial{settings.ext}"

    # 1. Determine Reframing Plan
    ref_face_aware = settings.face_aware and not force_static_crop
    canonical_aspect = _migrate_aspect(settings.aspect)
    canonical_fit = _migrate_fit(settings.fit)
    ref_plan = build_reframe(
        aspect=canonical_aspect,
        fit=canonical_fit,
        info=info,
        visual=visual,
        t0=clip.start,
        t1=clip.end,
        face_aware=ref_face_aware,
    )
    notes.extend(ref_plan.notes)

    # 1b. Output resolution scaling
    current_out_w = ref_plan.out_w
    current_out_h = ref_plan.out_h
    scale_filter = ""
    if settings.output_height > 0 and current_out_h > 0:
        target_h = settings.output_height
        target_ratio = ASPECTS.get(canonical_aspect)
        if target_ratio:
            target_w = max(2, int(round(target_h * (target_ratio[0] / target_ratio[1]))) // 2 * 2)
        else:
            target_w = max(2, int(round(current_out_w * (target_h / current_out_h))) // 2 * 2)
        target_h = max(2, target_h // 2 * 2)
        if (target_w, target_h) != (current_out_w, current_out_h):
            scale_filter = f"scale={target_w}:{target_h}:flags=lanczos"
            if target_h > current_out_h:
                notes.append(f"Upscaled to {target_w}x{target_h} (flags=lanczos).")
            else:
                notes.append(f"Rescaled to {target_w}x{target_h} (flags=lanczos).")
            current_out_w = target_w
            current_out_h = target_h

    # 2. Determine Mode: copy vs encode
    has_reframe = len(ref_plan.vf) > 0 or bool(ref_plan.filter_complex) or bool(scale_filter)
    can_copy = (
        settings.fast_copy
        and (not has_reframe)
        and (not settings.captions)
        and copy_compatible(settings.ext, info)
    )

    mode = "copy" if can_copy else "encode"
    if settings.fast_copy and mode == "encode":
        if has_reframe:
            notes.append("Aspect ratio reframing requires re-encoding; using precise mode.")
        elif settings.captions:
            notes.append("Burning captions requires re-encoding; using precise mode.")
        else:
            notes.append(f"Source codecs not copy-compatible with {spec['label']}; using precise re-encode.")

    # 3. Assemble Command
    cmd: list[str] = [
        str(ffmpeg),
        "-hide_banner",
        "-nostdin",
        "-loglevel",
        "error",
        "-progress",
        "pipe:1",
        "-nostats",
        "-y",
    ]

    cwd: Path | None = None
    encoder_name = "copy"

    if mode == "copy":
        cmd.extend([
            "-ss", f"{clip.start:.3f}",
            "-i", str(info.path),
            "-t", f"{clip_dur:.3f}",
            "-map", "0:v:0",
            "-map", "0:a:0?",
            "-map_metadata", "0",
            "-map_chapters", "-1",
            "-c", "copy",
        ])
        if info.video_codec == "hevc" and settings.ext in (".mp4", ".mov"):
            cmd.extend(["-tag:v", "hvc1"])
    else:
        encoders = available_encoders(ffmpeg)
        use_hw = settings.use_hw_encoder and not force_software
        v_choice = select_video_encoder(settings.ext, hw, use_hw, encoders)
        encoder_name = v_choice.name

        # Choice input args placed before -i
        if v_choice.input_args:
            cmd.extend(v_choice.input_args)

        cmd.extend([
            "-ss", f"{clip.start:.3f}",
            "-i", str(info.path),
            "-t", f"{clip_dur:.3f}",
        ])
        if not ref_plan.filter_complex:
            cmd.extend([
                "-map", "0:v:0",
            ])
        cmd.extend([
            "-map", "0:a:0?",
            "-map_metadata", "0",
            "-map_chapters", "-1",
        ])

        # Filter Chain
        vf_chain: list[str] = list(ref_plan.vf)
        if scale_filter:
            vf_chain.append(scale_filter)

        # Captions Subtitles Filter
        captions_filter = ""
        if settings.captions and hw.has_subtitles_filter and transcript is not None:
            ass_path = workdir / "captions.ass"
            ass_generated = build_ass(
                transcript=transcript,
                t0=clip.start,
                t1=clip.end,
                out_w=current_out_w,
                out_h=current_out_h,
                style=settings.caption_style,
                out_path=ass_path,
            )
            if ass_generated is not None:
                cwd = workdir
                captions_filter = subtitles_filter(ass_path.name)
                notes.append("Burned subtitles enabled.")

        if ref_plan.filter_complex:
            # FIT_BLUR uses filter_complex with [vout] stream
            # Append scale_filter and captions_filter chained onto [vout]
            fc = ref_plan.filter_complex
            curr_tag = "[vout]"
            post_filters: list[str] = []
            if scale_filter:
                post_filters.append(scale_filter)
            if captions_filter:
                post_filters.append(captions_filter)
            if v_choice.filter_suffix:
                post_filters.append(v_choice.filter_suffix)

            if post_filters:
                fc += f";{curr_tag}{','.join(post_filters)}[final_v]"
                curr_tag = "[final_v]"

            cmd.extend(["-filter_complex", fc, "-map", curr_tag])
        else:
            if captions_filter:
                vf_chain.append(captions_filter)

            # Ensure even dimensions if not reframed
            if not vf_chain and (info.width % 2 or info.height % 2):
                vf_chain.append("scale=trunc(iw/2)*2:trunc(ih/2)*2")

            if v_choice.filter_suffix:
                vf_chain.append(v_choice.filter_suffix)

            if vf_chain:
                cmd.extend(["-vf", ",".join(vf_chain)])

        cmd.extend(video_args(v_choice, settings.quality, current_out_w, current_out_h, info.fps))

        if info.has_audio:
            aenc = pick_audio_encoder(settings.ext, encoders)
            cmd.extend(audio_args(aenc))
            cmd.extend(["-af", "aresample=async=1:first_pts=0"])

    if spec.get("faststart"):
        cmd.extend(["-movflags", "+faststart"])

    cmd.extend(["-avoid_negative_ts", "make_zero", "-f", spec["muxer"], str(partial)])

    return BuiltCommand(
        cmd=cmd,
        mode=mode,
        notes=notes,
        partial=partial,
        final=final,
        cwd=cwd,
        encoder=encoder_name,
        out_w=current_out_w,
        out_h=current_out_h,
    )


def run_ffmpeg(
    cmd: list[str],
    total_seconds: float,
    on_frac: Callable[[float], None],
    cancel: CancelToken,
    cwd: Path | None = None,
) -> None:
    """Execute FFmpeg process, parsing progress pipe:1 and updating progress callback."""
    cancel.raise_if_cancelled()

    proc: subprocess.Popen[str] | None = None
    tail: deque[str] = deque(maxlen=15)

    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            cwd=str(cwd) if cwd else None,
            **popen_kwargs(),
        )
        cancel.register_process(proc)

        assert proc.stdout is not None
        for line in proc.stdout:
            line = line.strip()
            if line.startswith(("out_time_us=", "out_time_ms=")):
                try:
                    val = int(line.split("=")[1])
                    if line.startswith("out_time_ms="):
                        val *= 1000
                    frac = min(1.0, max(0.0, (val / 1_000_000.0) / max(total_seconds, 0.1)))
                    on_frac(frac)
                except ValueError:
                    pass
            elif line and not re.match(r"^[a-z_0-9]+=\S*$", line):
                tail.append(line)

        code = proc.wait()
        if proc.stdout is not None:
            proc.stdout.close()
        cancel.unregister_process(proc)

        if cancel.is_set():
            raise Cancelled()
        if code != 0:
            err_text = "\n".join(tail)
            raise VVCError(f"FFmpeg encoding failed (exit code {code}):\n{err_text}")
    finally:
        if proc is not None:
            if proc.stdout is not None and not proc.stdout.closed:
                proc.stdout.close()
            cancel.unregister_process(proc)


def verify_output(
    ffprobe: Path,
    path: Path,
    ext: str | None = None,
    expected_duration: float | None = None,
    has_audio: bool = False,
    mode: str = "encode",
    expect_size: tuple[int, int] | None = None,
    tolerance: float = 2.0,
) -> None:
    """Verify integrity of exported clip against container, stream, and codec requirements."""
    if ext is None:
        ext = path.suffix.lower()

    spec = FORMATS.get(ext)
    if not spec:
        raise VVCError(f"Unknown format specification for extension: '{ext}'")

    out = probe(ffprobe, path)
    allowed_v = spec["copy_v"] if mode == "copy" else spec["vnames"]

    if out.video_codec not in allowed_v:
        raise VVCError(
            f"Exported video codec '{out.video_codec}' does not match required {spec['label']} "
            f"codec ({', '.join(allowed_v)})."
        )

    if not container_signature_ok(path, ext):
        raise VVCError(f"Exported container header signature does not match '{ext}'.")

    if has_audio and not out.has_audio:
        raise VVCError("Exported file has no audio stream despite source containing audio.")

    if out.duration <= 0:
        raise VVCError("Exported file duration is zero or invalid.")

    if expected_duration is not None and expected_duration > 0:
        actual_tol = tolerance if mode != "copy" else max(tolerance, 5.0)
        if abs(out.duration - expected_duration) > actual_tol:
            raise VVCError(
                f"Exported duration {out.duration:.2f}s differs from expected {expected_duration:.2f}s "
                f"by more than {actual_tol}s."
            )

    if expect_size and out.width > 0 and out.height > 0:
        target_r = expect_size[0] / expect_size[1]
        out_r = out.width / out.height
        if abs(out_r - target_r) / target_r > 0.015:
            raise VVCError(
                f"Exported frame aspect ratio {out.width}x{out.height} ({out_r:.4f}) diverges from target "
                f"{expect_size[0]}x{expect_size[1]} ({target_r:.4f}) by >1%."
            )


def write_report(
    results: list[ExportResult],
    clips: list[ScoredClip],
    video: VideoInfo,
    out_dir: Path,
) -> tuple[Path, Path]:
    """Write viral_report.csv (utf-8-sig) and viral_report.json summaries to output directory."""
    out_dir.mkdir(parents=True, exist_ok=True)
    csv_path = out_dir / "viral_report.csv"
    json_path = out_dir / "viral_report.json"

    # 1. Write CSV
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow([
            "rank", "id", "score", "status", "start", "end", "duration",
            "encoder", "mode", "output_path", "hook_text", "error",
        ])
        for clip in clips:
            matching_res = next((r for r in results if r.clip_id == clip.id), None)
            status = "OK" if matching_res and matching_res.ok else "FAILED"
            path_str = str(matching_res.path) if matching_res and matching_res.path else ""
            enc_str = matching_res.encoder if matching_res else ""
            mode_str = matching_res.mode if matching_res else ""
            err_str = matching_res.error if matching_res and matching_res.error else ""

            writer.writerow([
                clip.rank,
                clip.id,
                clip.final_score,
                status,
                f"{clip.start:.2f}",
                f"{clip.end:.2f}",
                f"{clip.duration:.2f}",
                enc_str,
                mode_str,
                path_str,
                clip.hook_text,
                err_str,
            ])

    def _parse_size(r: ExportResult | None) -> tuple[int, int]:
        if not r or not r.notes:
            return 0, 0
        for n in reversed(r.notes):
            if "x" in n:
                parts = n.split("x")
                if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
                    return int(parts[0]), int(parts[1])
        return 0, 0

    # 2. Write JSON
    json_data = {
        "source": {
            "path": str(video.path),
            "duration": video.duration,
            "width": video.width,
            "height": video.height,
            "video_codec": video.video_codec,
            "audio_codec": video.audio_codec,
        },
        "clips": [
            {
                "id": c.id,
                "rank": c.rank,
                "score": c.final_score,
                "start": c.start,
                "end": c.end,
                "duration": c.duration,
                "text_score": c.text_score,
                "audio_score": c.audio_score,
                "visual_score": c.visual_score,
                "hook_text": c.hook_text,
                "width": _parse_size(r)[0] if (r := next((x for x in results if x.clip_id == c.id), None)) else 0,
                "height": _parse_size(r)[1] if r else 0,
                "result": asdict(r) if r else None,
            }
            for c in clips
        ],
    }
    def _json_serial(obj: Any) -> Any:
        if isinstance(obj, Path):
            return str(obj)
        raise TypeError(f"Type {type(obj)} not serializable")

    json_path.write_text(json.dumps(json_data, indent=2, default=_json_serial), encoding="utf-8")

    return csv_path, json_path


def export_clips(
    video: VideoInfo,
    clips: list[ScoredClip],
    settings: ExportSettings,
    transcript: Transcript | None,
    visual: VisualFeatures | None,
    hw: HardwareInfo,
    emit: Emitter,
    cancel: CancelToken,
    *,
    models_dir: Path | None = None,
    audio: AudioFeatures | None = None,
) -> list[ExportResult]:
    """Execute batch export of approved clips with automatic retry on hardware encoder failure."""
    cancel.raise_if_cancelled()

    if settings.output_dir is None:
        raise VVCError("Output directory is not specified in ExportSettings.")

    out_dir = settings.output_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    settings_dict = asdict(settings)
    if settings_dict.get("output_dir"):
        settings_dict["output_dir"] = str(settings_dict["output_dir"])
    logger.info("Starting batch export with effective settings: %s", settings_dict)
    emit.log(f"Export settings: {settings_dict}")

    approved = [c for c in clips if c.approved]
    if not approved:
        emit.log("No approved clips to export.")
        return []

    # Free disk space check
    total_export_seconds = sum(c.duration for c in approved)
    est_needed_bytes = max(
        20_000_000,
        int(video.size_bytes * (total_export_seconds / max(video.duration, 0.1)) * 1.5),
    )
    if free_disk_bytes(out_dir) < est_needed_bytes:
        raise VVCError(
            f"Not enough free disk space in output directory '{out_dir}'. "
            f"Required: ~{est_needed_bytes // (1024 * 1024)} MB."
        )

    results: list[ExportResult] = []
    total_clips = len(approved)
    t0_all = time.time()
    app_dirs = get_app_dirs()

    for idx, clip in enumerate(approved):
        cancel.raise_if_cancelled()
        final_path = build_output_path(out_dir, video.path, clip, settings.ext, settings.name_template)

        emit.item("clip_started", {
            "id": clip.id,
            "rank": clip.rank,
            "filename": final_path.name,
            "score": clip.final_score,
        })
        emit.log(f"[{idx + 1}/{total_clips}] Exporting clip #{clip.rank} ({clip.start:.1f}s -> {clip.end:.1f}s) to '{final_path.name}'...")

        clip_t0 = time.time()
        res_ok = False
        res_error: str | None = None
        notes: list[str] = []
        actual_mode = ""
        actual_encoder = ""

        # Use temporary directory under app_dirs.temp
        clip_workdir = Path(tempfile.mkdtemp(dir=app_dirs.temp, prefix=f"clip_{clip.id}_"))
        built: BuiltCommand | None = None

        try:
            # Build initial export command
            built = build_command(
                ffmpeg=hw.ffmpeg_path,
                info=video,
                clip=clip,
                settings=settings,
                hw=hw,
                transcript=transcript,
                visual=visual,
                final=final_path,
                workdir=clip_workdir,
            )
            actual_mode = built.mode
            actual_encoder = built.encoder
            notes.extend(built.notes)

            cmd_display = shlex.join(built.cmd)
            vf_chain = ""
            if "-vf" in built.cmd:
                vf_pos = built.cmd.index("-vf")
                if vf_pos + 1 < len(built.cmd):
                    vf_chain = built.cmd[vf_pos + 1]
            out_size_str = f"{built.out_w}x{built.out_h}"
            logger.info(
                "Exporting clip %d: cmd=%s | encoder=%s | filter_chain='%s' | size=%s",
                clip.id,
                cmd_display,
                actual_encoder,
                vf_chain,
                out_size_str,
            )
            notes.append(out_size_str)

            def make_on_frac(clip_index: int) -> Callable[[float], None]:
                def on_frac(local_frac: float) -> None:
                    overall = (clip_index + local_frac) / total_clips
                    elapsed = time.time() - t0_all
                    eta = (elapsed / overall) * (1.0 - overall) if overall > 0.05 else None
                    emit.progress("export", overall, f"Exporting clip {clip_index + 1}/{total_clips}", eta_s=eta)
                return on_frac

            use_subpixel_pipe = (
                not settings.fast_copy
                and settings.face_aware
                and settings.fit == "Crop to fill"
                and settings.aspect in {"9:16 Vertical", "4:5 Vertical", "1:1 Square"}
                and video.width > video.height
                and built.out_w > 0
                and built.out_h > 0
            )

            try:
                if use_subpixel_pipe:
                    fps = video.fps if video.fps > 0 else 30.0
                    segs = find_speech_segments(transcript, clip.start, clip.end)
                    join_cuts = [s for s, _ in segs[1:]]
                    path_arr: np.ndarray | None = None
                    if settings.speaker_focus:
                        eff_models_dir = models_dir if models_dir is not None else get_app_dirs().models

                        def _on_speaker_prog(frac: float, msg: str = "") -> None:
                            overall = (idx + frac * 0.25) / total_clips
                            label = msg or f"Focusing speaker on clip {idx + 1}/{total_clips}"
                            emit.progress("export", overall, label)

                        debug_path: Path | None = None
                        if os.environ.get("VVC_DEBUG_ASD") == "1":
                            debug_dir = Path(tempfile.gettempdir()) / "vvc_debug_asd"
                            debug_dir.mkdir(parents=True, exist_ok=True)
                            debug_path = debug_dir / f"{built.final.stem}_debug_asd.mp4"
                        path_arr = build_speaker_camera_path(
                            ffmpeg_path=hw.ffmpeg_path,
                            models_dir=eff_models_dir,
                            video=video,
                            t0=clip.start,
                            t1=clip.end,
                            aspect=settings.aspect,
                            fps=fps,
                            audio=audio,
                            cancel=cancel,
                            on_progress=_on_speaker_prog,
                            debug_dst=debug_path,
                        )
                    if path_arr is None:
                        path_arr = build_frame_camera_path(
                            video,
                            visual,
                            clip.start,
                            clip.end,
                            settings.aspect,
                            fps=fps,
                            extra_cut_times=join_cuts,
                        )

                    out_w, out_h = final_size(settings.aspect, settings.fit, video.width, video.height, settings.output_height)
                    encoders = available_encoders(hw.ffmpeg_path)
                    choice = select_video_encoder(settings.ext, hw, settings.use_hw_encoder, encoders)
                    actual_encoder = choice.name
                    v_args = video_args(choice, settings.quality, out_w, out_h, fps)
                    a_enc = pick_audio_encoder(settings.ext, encoders)
                    a_args = audio_args(a_enc)

                    vf_extra: list[str] = []
                    pipe_cwd: Path | None = None
                    if settings.captions and hw.has_subtitles_filter and transcript is not None and not transcript.is_empty:
                        ass_path = clip_workdir / "captions.ass"
                        ass_generated = build_ass(transcript, clip.start, clip.end, out_w, out_h, settings.caption_style, ass_path)
                        if ass_generated is not None:
                            pipe_cwd = clip_workdir
                            vf_extra.append(subtitles_filter(ass_path.name))
                    if choice.filter_suffix:
                        vf_extra.append(choice.filter_suffix)

                    on_clip_frac = make_on_frac(idx)
                    render_reframed(
                        ffmpeg_path=hw.ffmpeg_path,
                        src=video.path,
                        t0=clip.start,
                        t1=clip.end,
                        path=path_arr,
                        fps=fps,
                        src_w=video.width,
                        src_h=video.height,
                        out_w=out_w,
                        out_h=out_h,
                        enc_input_args=list(choice.input_args),
                        enc_args=v_args,
                        audio_args=a_args,
                        dst=built.partial,
                        vf_extra=vf_extra or None,
                        faststart=bool(FORMATS.get(settings.ext, {}).get("faststart", False)),
                        cwd=pipe_cwd,
                        on_frac=on_clip_frac,
                        cancel=cancel,
                    )
                    on_clip_frac(1.0)
                else:
                    run_ffmpeg(
                        cmd=built.cmd,
                        total_seconds=clip.duration,
                        on_frac=make_on_frac(idx),
                        cancel=cancel,
                        cwd=built.cwd,
                    )
            except (VVCError, RuntimeError) as run_err:
                # On hardware encoder or dynamic crop failure, retry ONCE with software / static crop
                cancel.raise_if_cancelled()
                emit.log(f"Encoding failed with {actual_encoder} ({run_err}). Retrying with software fallback...", level="warning")
                notes.append(f"Primary encode failed ({run_err}); retried with software fallback.")
                if built.partial.exists():
                    built.partial.unlink(missing_ok=True)

                built = build_command(
                    ffmpeg=hw.ffmpeg_path,
                    info=video,
                    clip=clip,
                    settings=settings,
                    hw=hw,
                    transcript=transcript,
                    visual=visual,
                    final=final_path,
                    workdir=clip_workdir,
                    force_software=True,
                    force_static_crop=True,
                )
                actual_mode = built.mode
                actual_encoder = built.encoder
                notes.extend(built.notes)

                cmd_display = shlex.join(built.cmd)
                vf_chain = ""
                if "-vf" in built.cmd:
                    vf_pos = built.cmd.index("-vf")
                    if vf_pos + 1 < len(built.cmd):
                        vf_chain = built.cmd[vf_pos + 1]
                out_size_str = f"{built.out_w}x{built.out_h}"
                logger.info(
                    "Exporting clip %d fallback: cmd=%s | encoder=%s | filter_chain='%s' | size=%s",
                    clip.id,
                    cmd_display,
                    actual_encoder,
                    vf_chain,
                    out_size_str,
                )
                notes.append(out_size_str)

                run_ffmpeg(
                    cmd=built.cmd,
                    total_seconds=clip.duration,
                    on_frac=make_on_frac(idx),
                    cancel=cancel,
                    cwd=built.cwd,
                )

            # Verification
            target_aspect_size = (built.out_w, built.out_h) if (settings.aspect != "Original" and built.out_w > 0 and built.out_h > 0) else None
            verify_output(
                ffprobe=hw.ffprobe_path,
                path=built.partial,
                ext=settings.ext,
                expected_duration=clip.duration,
                has_audio=video.has_audio,
                mode=actual_mode,
                expect_size=target_aspect_size,
            )

            # Move partial file to final target
            built.partial.replace(final_path)
            res_ok = True
            emit.log(f"Saved: {final_path.name} ({clip.duration:.1f}s)")
        except Cancelled:
            if built and built.partial.exists():
                built.partial.unlink(missing_ok=True)
            shutil.rmtree(clip_workdir, ignore_errors=True)
            raise
        except Exception as exc:
            res_error = str(exc)
            emit.log(f"Failed to export clip #{clip.rank}: {exc}", level="error")
            if built and built.partial.exists():
                built.partial.unlink(missing_ok=True)
        finally:
            shutil.rmtree(clip_workdir, ignore_errors=True)

        exp_result = ExportResult(
            clip_id=clip.id,
            ok=res_ok,
            path=final_path if res_ok else None,
            mode=actual_mode,
            encoder=actual_encoder,
            seconds=round(time.time() - clip_t0, 2),
            error=res_error,
            notes=notes,
        )
        results.append(exp_result)
        emit.item("clip_exported", exp_result)

    # Write summary reports
    csv_out, json_out = write_report(results, approved, video, out_dir)
    emit.progress("export", 1.0, f"Export complete ({len([r for r in results if r.ok])}/{total_clips} saved)")
    emit.log(f"All exports complete. Report written to '{csv_out.name}'. Output folder: {out_dir}")

    return results
