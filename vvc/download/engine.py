from __future__ import annotations

import copy
import os
import re
import shutil
import time
import uuid
from dataclasses import asdict
from pathlib import Path
from typing import Any, cast

import yt_dlp
from yt_dlp.networking.exceptions import RequestError as YdlRequestError
from yt_dlp.utils import DownloadError as YdlDownloadError
from yt_dlp.utils import YoutubeDLError

from vvc.core.events import CancelToken, Emitter
from vvc.download.convert import (
    build_command,
    probe_stream_details,
    run_ffmpeg,
    verify_output,
)
from vvc.download.errors import friendly_error
from vvc.download.formats import (
    AAC_BITRATE,
    FORMAT_SORT,
    MODE_COPY,
    MOV_COPY_VIDEO,
    family_name,
    mode_ext,
    normalize_mode,
    sanitize_title,
    video_family,
)
from vvc.download.info import (
    YDLLogger,
    apply_js_runtime,
    fetch_stream_info,
    normalize_url,
    reselect,
)
from vvc.download.models import (
    DownloadError,
    DownloadProgress,
    DownloadRequest,
    DownloadResult,
    StreamInfo,
)
from vvc.download.plan import describe_plan, h264_choice, plan_download
from vvc.hardware import HardwareInfo
from vvc.media.probe import probe as vvc_probe
from vvc.models import Cancelled
from vvc.platform_utils import fmt_size, free_disk_bytes, unique_path


def resolve_destination(
    folder: Path,
    stem: str,
    ext: str,
    policy: str,
) -> tuple[Path, bool, bool]:
    """Return (target_path, will_replace, will_skip) for replace/keep_both/skip."""
    norm_ext = ext if ext.startswith(".") else f".{ext}"
    candidate = folder / f"{stem}{norm_ext}"
    if not candidate.exists():
        return candidate, False, False
    norm_policy = policy.strip().lower()
    if norm_policy == "skip":
        return candidate, False, True
    if norm_policy == "replace":
        return candidate, True, False
    return unique_path(candidate), False, False


def _download_streams(
    url: str,
    info: StreamInfo,
    tmp_dir: Path,
    ffmpeg: Path,
    emit: Emitter,
    cancel: CancelToken,
    dl_start: float,
    dl_end: float,
) -> Path:
    """Download video (+ best audio) into tmp_dir via yt-dlp."""
    files: dict[str, list[float]] = {}
    last_emit = [0.0]
    max_overall = [dl_start]

    def on_progress(d: dict[str, Any]) -> None:
        cancel.raise_if_cancelled()
        status = d.get("status")
        key = str(d.get("filename") or d.get("tmpfilename") or "?")
        if status == "downloading":
            done = float(d.get("downloaded_bytes") or 0)
            total = float(d.get("total_bytes") or d.get("total_bytes_estimate") or 0)
            files[key] = [done, max(total, done)]
        elif status == "finished":
            prev_done = files.get(key, [0.0, 0.0])[0]
            done = float(d.get("total_bytes") or d.get("downloaded_bytes") or prev_done)
            files[key] = [done, done]
        else:
            return

        now = time.monotonic()
        if status == "downloading" and (now - last_emit[0]) < 0.05:
            return
        last_emit[0] = now

        done_sum = sum(v[0] for v in files.values())
        seen_total = sum(v[1] for v in files.values())
        est = max(info.size, seen_total)
        if info.size <= 0 and len(files) < info.n_streams:
            est = seen_total * (1.0 + 0.1 * (info.n_streams - len(files)))
        frac = min(done_sum / est, 0.995) if est > 0 else 0.0
        speed_raw = d.get("speed")
        speed_bps = float(speed_raw) if speed_raw else None
        eta_s = ((est - done_sum) / speed_bps) if (speed_bps and est > done_sum) else None

        info_d = d.get("info_dict") or {}
        vcodec = str(info_d.get("vcodec") or "")
        acodec = str(info_d.get("acodec") or "")
        if vcodec == "none" and acodec and acodec != "none":
            dl_stage = "audio"
        elif acodec == "none" and vcodec and vcodec != "none":
            dl_stage = "video"
        else:
            dl_stage = "download"

        overall = max(max_overall[0], dl_start + frac * (dl_end - dl_start))
        max_overall[0] = overall
        emit.progress("download", overall, "Downloading video & audio...", eta_s=eta_s)
        emit.item("progress", asdict(DownloadProgress(
            stage=dl_stage, fraction=overall, downloaded_bytes=int(done_sum),
            total_bytes=int(est) if est > 0 else None, speed_bps=speed_bps, eta_s=eta_s,
        )))

    def on_post(d: dict[str, Any]) -> None:
        cancel.raise_if_cancelled()
        if d.get("status") == "started" and d.get("postprocessor") == "Merger":
            overall = max(max_overall[0], dl_end)
            max_overall[0] = overall
            emit.progress("download", overall, "Merging video and audio...")
            emit.item("progress", asdict(DownloadProgress(
                stage="merging", fraction=overall, downloaded_bytes=0,
                total_bytes=None, speed_bps=None, eta_s=None,
            )))

    opts: dict[str, Any] = apply_js_runtime({
        "format": info.selector,
        "format_sort": FORMAT_SORT,
        "noplaylist": True,
        "quiet": True,
        "no_color": True,
        "logger": YDLLogger(emit),
        "ffmpeg_location": str(ffmpeg),
        "merge_output_format": "mkv",
        "outtmpl": str(tmp_dir / "source.%(ext)s"),
        "retries": 8,
        "fragment_retries": 8,
        "extractor_retries": 3,
        "socket_timeout": 30,
        "concurrent_fragment_downloads": 8,
        "overwrites": True,
        "windowsfilenames": True,
        "progress_hooks": [on_progress],
        "postprocessor_hooks": [on_post],
    })

    result: dict[str, Any] | None = None
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:  # type: ignore[arg-type]
            if info.fresh(url) and info.raw is not None:
                try:
                    res = ydl.process_ie_result(copy.deepcopy(cast(Any, info.raw)), download=True)
                    result = cast(dict[str, Any] | None, res)
                except YdlDownloadError as exc:
                    cancel.raise_if_cancelled()
                    emit.log(f"Cached stream links failed ({exc}); fetching fresh info.")
            if result is None:
                res = ydl.extract_info(url, download=True)
                result = cast(dict[str, Any] | None, res)
    except Cancelled:
        raise
    except (YdlDownloadError, YoutubeDLError, YdlRequestError) as exc:
        ue = friendly_error(exc)
        raise DownloadError(ue.message, code=ue.code, hint=ue.hint, action=ue.action) from exc

    cancel.raise_if_cancelled()

    candidates: list[Path] = []
    for rd in (result or {}).get("requested_downloads") or []:
        fp = rd.get("filepath") or rd.get("_filename")
        if fp and Path(fp).is_file():
            candidates.append(Path(fp))
    if not candidates:
        skip_re = re.compile(r"^source\.f[\w-]+\.\w+$")
        candidates = [
            p
            for p in tmp_dir.glob("source.*")
            if p.is_file()
            and not skip_re.match(p.name)
            and not p.name.endswith((".part", ".ytdl", ".temp"))
        ]
    if not candidates:
        raise DownloadError("The download finished but no video file was found.")
    return max(candidates, key=lambda p: p.stat().st_size)


def download_video(
    request: DownloadRequest,
    hw: HardwareInfo,
    emit: Emitter,
    cancel: CancelToken,
    tmp_root: Path,
) -> DownloadResult:
    """Orchestrate fetch -> download -> remux/transcode -> verify -> atomic move."""
    t_start = time.monotonic()
    job_id = uuid.uuid4().hex[:10]
    tmp_dir = tmp_root / f"dl_{job_id}"
    partial_out: Path | None = None
    notes: list[str] = []

    try:
        norm_url = normalize_url(request.url)
        out_dir = request.out_dir
        out_dir.mkdir(parents=True, exist_ok=True)
        if not os.access(out_dir, os.W_OK):
            raise DownloadError(
                f"The output folder is not writable:\n{out_dir}",
                code="folder_not_writable",
                action="choose_folder",
            )

        cancel.raise_if_cancelled()
        info = fetch_stream_info(norm_url, request.cap, emit, cancel, cached=request.cached)
        if info.is_live:
            raise DownloadError(
                "This is a live stream that is still running. Download it after it ends.",
                code="live_stream",
            )
        if info.is_upcoming:
            raise DownloadError(
                "This video hasn't started yet.",
                code="not_started",
            )

        norm_mode = normalize_mode(request.mode)
        if norm_mode == MODE_COPY and info.vfamily not in MOV_COPY_VIDEO and info.vfamily != "unknown":
            if info.copy_height <= 0:
                raise DownloadError(
                    f"The best stream is {family_name(info.vfamily)}, and no H.264/HEVC stream "
                    "is offered for Stream Copy. Choose Compatible MOV or ProRes instead.",
                    code="conversion_failed",
                )
            notes.append(
                f"Stream Copy used {family_name(info.copy_family)} "
                f"({info.copy_width}x{info.copy_height}) instead of {family_name(info.vfamily)}."
            )
            info = reselect(info, request.cap, MODE_COPY)

        plan0 = plan_download(info, request, hw)
        summary0 = describe_plan(plan0, info, hw)
        needed = info.size * 1.25 + summary0.est_bytes * 1.1 + 50e6
        free = free_disk_bytes(out_dir)
        if free < needed:
            raise DownloadError(
                f"Not enough free disk space in the output folder. "
                f"Need about {fmt_size(needed)}, free {fmt_size(free)}.",
                code="disk_full",
                action="choose_folder",
            )

        base_stem = sanitize_title(request.file_stem or info.title, fallback=info.video_id or "video")
        # Early skip check when height suffix is disabled (or if exact path already exists)
        if not request.add_height_to_name:
            early_target, _, early_skip = resolve_destination(
                out_dir, base_stem, plan0.ext, request.conflict_policy
            )
            if early_skip:
                return DownloadResult(
                    path=early_target,
                    video_info=None,
                    plan_summary=summary0,
                    seconds=time.monotonic() - t_start,
                    replaced=False,
                    skipped=True,
                    notes=["Skipped · file already exists"],
                )

        tmp_dir.mkdir(parents=True, exist_ok=True)
        dl_end = 0.95 if plan0.video == "original_mkv" else 0.75
        emit.progress("download", 0.05, "Starting download...")
        src_path = _download_streams(
            norm_url, info, tmp_dir, hw.ffmpeg_path, emit, cancel, 0.05, dl_end
        )
        cancel.raise_if_cancelled()

        src_video = vvc_probe(hw.ffprobe_path, src_path)
        src_details = probe_stream_details(hw.ffprobe_path, src_path)
        plan = plan_download(
            StreamInfo(
                url=info.url,
                title=info.title,
                duration=src_video.duration,
                width=src_video.width,
                height=src_video.height,
                fps=src_video.fps,
                vfamily=video_family(src_video.video_codec),
                afamily=src_video.audio_codec or "",
                has_audio=src_video.has_audio,
                hdr=bool(src_details["hdr"]),
                size=float(src_video.size_bytes),
            ),
            request,
            hw,
        )
        summary = describe_plan(plan, info, hw)
        if plan.video == "copy" and video_family(src_video.video_codec) not in MOV_COPY_VIDEO:
            raise DownloadError(
                f"The downloaded video codec ({src_video.video_codec}) cannot be stored in "
                ".mov without re-encoding. Choose Compatible MOV or ProRes instead.",
                code="conversion_failed",
            )
        if plan.hdr_forced:
            notes.append("HDR source detected: ProRes 422 used to preserve 10-bit color.")
        if plan.audio == "aac":
            notes.append(f"Audio converted to AAC {AAC_BITRATE} for .mov compatibility.")

        actual_height = src_video.height or info.height
        final_stem = (
            f"{base_stem} [{actual_height}p]"
            if (request.add_height_to_name and actual_height > 0)
            else base_stem
        )
        ext = mode_ext(request.mode) if plan.video == "original_mkv" else plan.ext
        target_path, will_replace, will_skip = resolve_destination(
            out_dir, final_stem, ext, request.conflict_policy
        )
        if will_skip:
            return DownloadResult(
                path=target_path,
                video_info=None,
                plan_summary=summary,
                seconds=time.monotonic() - t_start,
                replaced=False,
                skipped=True,
                notes=["Skipped · file already exists"],
            )

        partial_out = tmp_dir / f"{final_stem}.part"
        if plan.video == "original_mkv":
            shutil.move(str(src_path), str(partial_out))
        else:
            emit.progress("convert", 0.75, "Converting to .mov...")
            emit.item("progress", asdict(DownloadProgress(
                stage="convert", fraction=0.75, downloaded_bytes=0,
                total_bytes=None, speed_bps=None, eta_s=None,
            )))
            last_conv_emit = [0.0]

            def on_conv_frac(f: float) -> None:
                now = time.monotonic()
                if f < 1.0 and (now - last_conv_emit[0]) < 0.05:
                    return
                last_conv_emit[0] = now
                overall = 0.75 + 0.22 * f
                emit.progress("convert", overall, "Converting to .mov...")
                emit.item("progress", asdict(DownloadProgress(
                    stage="convert", fraction=overall, downloaded_bytes=0,
                    total_bytes=None, speed_bps=None, eta_s=None,
                )))

            def encode(software_only: bool) -> None:
                cmd = build_command(
                    hw.ffmpeg_path,
                    src_path,
                    partial_out,  # type: ignore[arg-type]
                    plan,
                    src_video,
                    info.title,
                    hw,
                    software_only=software_only,
                )
                run_ffmpeg(cmd, src_video.duration, cancel, on_conv_frac)

            try:
                encode(False)
            except DownloadError:
                _, _, uses_hw = h264_choice(
                    plan.speed, hw, src_video.width, src_video.height, src_video.fps
                )
                if plan.video != "x264" or not uses_hw:
                    raise
                notes.append("Hardware encoder failed; retried with software libx264.")
                emit.log("Hardware encoder failed; retrying with software H.264 (libx264).", "warning")
                partial_out.unlink(missing_ok=True)
                encode(True)

        cancel.raise_if_cancelled()
        emit.progress("verify", 0.97, "Verifying output file...")
        emit.item("progress", asdict(DownloadProgress(
            stage="verify", fraction=0.97, downloaded_bytes=0,
            total_bytes=None, speed_bps=None, eta_s=None,
        )))
        out_video, warn_notes = verify_output(hw.ffprobe_path, partial_out, plan, src_video)
        notes.extend(warn_notes)

        # Atomic move into destination (same-fs os.replace when possible, else copy+replace).
        dest_tmp = out_dir / f".vvc_dl_{job_id}.part{ext}"
        try:
            shutil.move(str(partial_out), str(dest_tmp))
            partial_out = None
            os.replace(dest_tmp, target_path)
        finally:
            dest_tmp.unlink(missing_ok=True)

        emit.progress("verify", 1.0, "Complete")
        return DownloadResult(
            path=target_path,
            video_info=out_video,
            plan_summary=summary,
            seconds=time.monotonic() - t_start,
            replaced=will_replace,
            skipped=False,
            notes=notes,
        )
    finally:
        if partial_out is not None:
            partial_out.unlink(missing_ok=True)
        shutil.rmtree(tmp_dir, ignore_errors=True)
