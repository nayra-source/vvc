from __future__ import annotations

import json
import re
import subprocess
from collections import deque
from collections.abc import Callable
from pathlib import Path
from typing import Any

from vvc.core.events import CancelToken
from vvc.download.formats import AAC_BITRATE
from vvc.download.models import DownloadError, Plan
from vvc.download.plan import h264_choice
from vvc.hardware import HardwareInfo
from vvc.media.probe import probe as vvc_probe
from vvc.models import Cancelled, VideoInfo
from vvc.platform_utils import popen_kwargs


def probe_stream_details(ffprobe: Path, path: Path) -> dict[str, Any]:
    """Probe container format_name, color_transfer, and raw codec names via ffprobe."""
    cmd = [
        str(ffprobe),
        "-v", "error",
        "-show_streams",
        "-show_format",
        "-of", "json",
        str(path),
    ]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=60.0,
            encoding="utf-8",
            errors="replace",
            **popen_kwargs(),
        )
        data = json.loads(proc.stdout or "{}")
    except (subprocess.SubprocessError, OSError, ValueError) as exc:
        raise DownloadError(
            "Could not inspect the video file with ffprobe.",
            code="verification_failed",
        ) from exc

    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if not video:
        raise DownloadError(
            "The downloaded file does not contain a readable video stream.",
            code="verification_failed",
        )
    fmt = data.get("format", {})
    return {
        "width": int(video.get("width") or 0),
        "height": int(video.get("height") or 0),
        "video_codec": str(video.get("codec_name") or ""),
        "audio_codec": str((audio or {}).get("codec_name") or ""),
        "has_audio": audio is not None,
        "pix_fmt": str(video.get("pix_fmt") or ""),
        "hdr": video.get("color_transfer") in ("smpte2084", "arib-std-b67"),
        "format_name": str(fmt.get("format_name") or ""),
    }


def _require_encoder(name: str, hw: HardwareInfo, label: str) -> None:
    if name not in hw.encoders:
        raise DownloadError(
            f"Your FFmpeg build has no {label} encoder ({name}).",
            code="encoder_missing",
            action="open_setup",
        )


def build_command(
    ffmpeg: Path,
    src: Path,
    partial: Path,
    plan: Plan,
    src_info: VideoInfo,
    title: str,
    hw: HardwareInfo,
    software_only: bool = False,
) -> list[str]:
    """Build FFmpeg command for remuxing or transcoding into .mov."""
    cmd: list[str] = [
        str(ffmpeg),
        "-hide_banner",
        "-nostdin",
        "-loglevel", "error",
        "-progress", "pipe:1",
        "-nostats",
        "-y",
        "-i", str(src),
        "-map", "0:v:0",
        "-map", "0:a:0?",
        "-map_metadata", "0",
        "-map_chapters", "-1",
    ]
    vf: list[str] = []
    if plan.video == "copy":
        cmd += ["-c:v", "copy"]
        if src_info.video_codec == "hevc":
            cmd += ["-tag:v", "hvc1"]
    elif plan.video == "x264":
        _label, args, _hw = h264_choice(
            plan.speed,
            hw,
            src_info.width,
            src_info.height,
            src_info.fps,
            software_only=software_only,
        )
        if args[1] == "libx264":
            _require_encoder("libx264", hw, "H.264")
        cmd += args
        if src_info.width % 2 or src_info.height % 2:
            vf.append("scale=trunc(iw/2)*2:trunc(ih/2)*2")
    elif plan.video == "prores":
        _require_encoder("prores_ks", hw, "Apple ProRes")
        cmd += [
            "-c:v", "prores_ks",
            "-profile:v", str(plan.profile),
            "-vendor", "apl0",
            "-pix_fmt", "yuv422p10le",
        ]

    if vf:
        cmd += ["-vf", ",".join(vf)]

    if not src_info.has_audio or plan.audio == "none":
        cmd += ["-an"]
    elif plan.audio == "copy":
        cmd += ["-c:a", "copy"]
    elif plan.audio == "pcm":
        cmd += ["-c:a", "pcm_s24le"]
    else:
        cmd += ["-c:a", "aac", "-b:a", AAC_BITRATE]

    if title:
        cmd += ["-metadata", f"title={title}"]
    if plan.video != "prores":
        cmd += ["-movflags", "+faststart"]
    cmd += ["-f", "mov", str(partial)]
    return cmd


def run_ffmpeg(
    cmd: list[str],
    total_duration: float,
    cancel: CancelToken,
    on_frac: Callable[[float], None],
) -> None:
    """Run FFmpeg via Popen registered with CancelToken."""
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
        **popen_kwargs(),
    )
    cancel.register_process(proc)
    tail: deque[str] = deque(maxlen=12)
    try:
        assert proc.stdout is not None
        for raw_line in proc.stdout:
            cancel.raise_if_cancelled()
            line = raw_line.strip()
            if line.startswith(("out_time_us=", "out_time_ms=")):
                try:
                    us = max(int(line.split("=", 1)[1]), 0)
                    on_frac(min(us / 1_000_000.0 / max(total_duration, 0.1), 1.0))
                except ValueError:
                    pass
            elif line and not re.match(r"^[a-z_0-9]+=\S*$", line):
                tail.append(line)
        code = proc.wait()
        cancel.raise_if_cancelled()
        if code != 0:
            raise DownloadError(
                "FFmpeg reported an error:\n" + "\n".join(tail),
                code="conversion_failed",
                action="check_logs",
            )
    except Cancelled:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                proc.kill()
        raise
    finally:
        cancel.unregister_process(proc)


def container_signature_ok(path: Path, ext: str) -> bool:
    """Verify QuickTime .mov ('ftypqt  ') or Matroska .mkv EBML header."""
    try:
        with path.open("rb") as fh:
            head = fh.read(64)
    except OSError:
        return False
    if ext == ".mov":
        return len(head) >= 12 and head[4:8] == b"ftyp" and head[8:12] == b"qt  "
    if ext == ".mkv":
        return len(head) >= 4 and head[:4] == b"\x1a\x45\xdf\xa3"
    return len(head) > 0


def verify_output(
    ffprobe: Path,
    path: Path,
    plan: Plan,
    src: VideoInfo,
) -> tuple[VideoInfo, list[str]]:
    """Re-open finished file with ffprobe and validate streams, codec, and duration."""
    try:
        out_info = vvc_probe(ffprobe, path)
        details = probe_stream_details(ffprobe, path)
    except Exception as exc:
        if isinstance(exc, DownloadError):
            raise
        raise DownloadError(
            "The finished file could not be read back. Please try again.",
            code="verification_failed",
        ) from exc

    warnings: list[str] = []
    if plan.video != "original_mkv":
        expected = {
            "copy": {src.video_codec},
            "x264": {"h264"},
            "prores": {"prores"},
        }[plan.video]
        if details["video_codec"] not in expected:
            raise DownloadError(
                f"The video codec ({details['video_codec']}) does not match the plan.",
                code="verification_failed",
            )

    if not container_signature_ok(path, plan.ext):
        raise DownloadError(
            f"The output container ({details['format_name']}) failed signature verification.",
            code="verification_failed",
        )

    if src.has_audio and plan.audio != "none" and not out_info.has_audio:
        raise DownloadError(
            "The finished file has no audio track.",
            code="verification_failed",
        )
    if out_info.duration <= 0:
        raise DownloadError(
            "The finished file has no duration.",
            code="verification_failed",
        )
    if abs(out_info.width - src.width) > 1 or abs(out_info.height - src.height) > 1:
        raise DownloadError(
            f"Output dimensions ({out_info.width}x{out_info.height}) differ from source "
            f"({src.width}x{src.height}).",
            code="verification_failed",
        )
    if src.duration > 0:
        drift = abs(out_info.duration - src.duration)
        if drift > max(2.0, src.duration * 0.05):
            raise DownloadError(
                f"Output duration ({out_info.duration:.1f}s) differs from source ({src.duration:.1f}s).",
                code="verification_failed",
            )
        if drift > 0.5:
            warnings.append(f"Length differs by {drift:.2f}s from the source.")

    return out_info, warnings
