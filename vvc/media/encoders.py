from __future__ import annotations

import logging
import os
import re
import subprocess
from functools import lru_cache
from pathlib import Path

from vvc.config import (
    AUDIO_ARGS,
    FORMATS,
    HW_BPP,
    HW_H264_FORMATS,
    MPEG4_Q,
    VP9_CRF,
    X264_CRF,
)
from vvc.hardware import EncoderChoice, HardwareInfo
from vvc.models import VideoInfo, VVCError
from vvc.platform_utils import popen_kwargs

logger = logging.getLogger("vvc.media.encoders")


@lru_cache(maxsize=4)
def _cached_encoders(ffmpeg_str: str) -> frozenset[str]:
    try:
        proc = subprocess.run(
            [ffmpeg_str, "-hide_banner", "-encoders"],
            capture_output=True,
            text=True,
            timeout=30.0,
            **popen_kwargs(),
        )
        if proc.returncode != 0:
            return frozenset()
        return frozenset(
            m.group(1).lower()
            for m in re.finditer(r"^\s*[VAS][.FSXBD]{5}\s+(\S+)", proc.stdout, re.MULTILINE)
        )
    except Exception as exc:
        logger.warning(f"Failed to query ffmpeg encoders: {exc}")
        return frozenset()


def available_encoders(ffmpeg: Path) -> frozenset[str]:
    """Return available encoders for ffmpeg binary, cached per binary path."""
    return _cached_encoders(str(ffmpeg.resolve()))


def pick_audio_encoder(ext: str, encoders: frozenset[str]) -> str:
    """Return first supported audio encoder for given container extension."""
    spec = FORMATS.get(ext)
    if not spec:
        raise VVCError(f"Unsupported output container format: '{ext}'")

    candidates: list[str] = spec["aencs"]
    for cand in candidates:
        if cand in encoders:
            return cand

    raise VVCError(
        f"Your FFmpeg build does not have an audio encoder for {spec['label']} "
        f"({', '.join(candidates)}).\nPlease install a full FFmpeg build with audio codecs."
    )


def select_video_encoder(
    ext: str,
    hw: HardwareInfo,
    use_hw: bool,
    encoders: frozenset[str],
) -> EncoderChoice:
    """Select best video encoder choice for container, respecting hardware preferences."""
    if ext in HW_H264_FORMATS:
        if use_hw and hw.h264_encoder.hardware and (hw.h264_encoder.name in encoders):
            return hw.h264_encoder
        if "libx264" in encoders or hw.has_libx264:
            return EncoderChoice("libx264", hardware=False)
        raise VVCError("No usable H.264 video encoder found in FFmpeg (libx264 missing).")

    if ext == ".avi":
        if "mpeg4" in encoders:
            return EncoderChoice("mpeg4", hardware=False)
        raise VVCError("FFmpeg has no mpeg4 video encoder for AVI format.")

    if ext == ".webm":
        if "libvpx-vp9" in encoders:
            return EncoderChoice("libvpx-vp9", hardware=False)
        raise VVCError("FFmpeg has no libvpx-vp9 video encoder for WEBM format.")

    raise VVCError(f"Unsupported container format for video export: '{ext}'")


_VALID_X264_PRESETS = frozenset({
    "ultrafast",
    "superfast",
    "veryfast",
    "faster",
    "fast",
    "medium",
    "slow",
    "slower",
    "veryslow",
})


def video_args(
    choice: EncoderChoice,
    quality: int,
    out_w: int,
    out_h: int,
    fps: float,
) -> list[str]:
    """Build FFmpeg command line arguments for the chosen video encoder."""
    q = max(0, min(2, quality))
    enc = choice.name

    if enc == "libx264":
        env_preset = os.environ.get("VVC_X264_PRESET", "").strip().lower()
        preset = env_preset if env_preset in _VALID_X264_PRESETS else "medium"
        return [
            "-c:v", "libx264",
            "-preset", preset,
            "-crf", str(X264_CRF[q]),
            "-pix_fmt", "yuv420p",
        ]

    if enc == "libvpx-vp9":
        return [
            "-c:v", "libvpx-vp9",
            "-b:v", "0",
            "-crf", str(VP9_CRF[q]),
            "-row-mt", "1",
            "-deadline", "good",
            "-cpu-used", "2",
            "-pix_fmt", "yuv420p",
        ]

    if enc == "mpeg4":
        return [
            "-c:v", "mpeg4",
            "-q:v", str(MPEG4_Q[q]),
            "-vtag", "xvid",
            "-pix_fmt", "yuv420p",
        ]

    if enc == "h264_nvenc":
        # CQ: 23 Balanced, 19 High, 15 Maximum
        cq_val = (23, 19, 15)[q]
        return [
            "-c:v", "h264_nvenc",
            "-preset", "p5",
            "-rc", "vbr",
            "-cq", str(cq_val),
            "-b:v", "0",
            "-pix_fmt", "yuv420p",
        ]

    # Hardware rate-controlled encoders: videotoolbox, qsv, amf, vaapi
    bitrate = int(out_w * out_h * max(fps, 24.0) * HW_BPP[q])
    maxrate = int(bitrate * 1.5)

    if enc == "h264_vaapi":
        return [
            "-c:v", "h264_vaapi",
            "-b:v", str(bitrate),
            "-maxrate", str(maxrate),
        ]

    return [
        "-c:v", enc,
        "-b:v", str(bitrate),
        "-maxrate", str(maxrate),
        "-profile:v", "high",
        "-pix_fmt", "yuv420p",
    ]


def audio_args(encoder: str) -> list[str]:
    """Return FFmpeg audio arguments for specified audio encoder."""
    args = AUDIO_ARGS.get(encoder)
    if args:
        return list(args)
    return ["-c:a", encoder]


def copy_compatible(ext: str, info: VideoInfo) -> bool:
    """Return True if source video and audio streams can be losslessly copied into container."""
    spec = FORMATS.get(ext)
    if not spec:
        return False

    v_ok = info.video_codec in spec["copy_v"]
    a_ok = (not info.has_audio) or (info.audio_codec is not None and info.audio_codec in spec["copy_a"])
    return v_ok and a_ok
