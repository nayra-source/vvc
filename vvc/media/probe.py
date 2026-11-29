from __future__ import annotations

import json
import logging
import subprocess
from pathlib import Path
from typing import Any

from vvc.models import VideoInfo, VVCError
from vvc.platform_utils import popen_kwargs

logger = logging.getLogger("vvc.media.probe")


def _parse_fps(rate_str: str | None) -> float:
    if not rate_str or rate_str == "0/0":
        return 0.0
    try:
        if "/" in rate_str:
            num, den = rate_str.split("/", 1)
            f_num, f_den = float(num), float(den)
            return (f_num / f_den) if f_den != 0.0 else 0.0
        return float(rate_str)
    except (ValueError, TypeError):
        return 0.0


def _parse_num(val: object) -> float:
    try:
        return float(val)  # type: ignore[arg-type]
    except (ValueError, TypeError):
        return 0.0


def probe(ffprobe: Path, path: Path) -> VideoInfo:
    """Probe container and streams of a video file using ffprobe.

    Extracts dimensions (accounting for display rotation tags), duration, codecs, and framerate.
    Raises:
        VVCError: If ffprobe fails, or if video has no readable video stream or valid duration.
    """
    resolved = path.resolve()
    if not resolved.is_file():
        raise VVCError(f"Video file not found:\n{resolved}")

    cmd = [
        str(ffprobe),
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(resolved),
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
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout).strip()
            raise VVCError(f"ffprobe failed to inspect '{resolved.name}':\n{err}")

        data = json.loads(proc.stdout or "{}")
    except subprocess.TimeoutExpired as exc:
        raise VVCError(f"ffprobe timed out while inspecting '{resolved.name}'.") from exc
    except json.JSONDecodeError as exc:
        raise VVCError(f"ffprobe returned unreadable output for '{resolved.name}'.") from exc
    except Exception as exc:
        if isinstance(exc, VVCError):
            raise
        raise VVCError(f"Failed to probe '{resolved.name}': {exc}") from exc

    streams = data.get("streams", [])
    video_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)

    if not video_stream:
        raise VVCError(f"This file does not contain a readable video stream:\n{resolved.name}")

    width = int(video_stream.get("width") or 0)
    height = int(video_stream.get("height") or 0)

    # Rotation metadata (from tags or side data)
    rotation_val: Any = video_stream.get("tags", {}).get("rotate")
    for side in video_stream.get("side_data_list", []):
        if "rotation" in side:
            rotation_val = side["rotation"]

    rotation = 0
    if rotation_val is not None:
        try:
            rotation = int(float(rotation_val)) % 360
        except (ValueError, TypeError):
            rotation = 0

    # Swap dimensions for phone / rotated videos (±90 or 270 degrees)
    if abs(rotation) % 180 == 90:
        width, height = height, width

    fmt = data.get("format", {})
    duration = _parse_num(fmt.get("duration")) or _parse_num(video_stream.get("duration"))
    if duration <= 0:
        raise VVCError(f"Could not read video duration or video duration is zero:\n{resolved.name}")

    fps = _parse_fps(video_stream.get("avg_frame_rate")) or _parse_fps(video_stream.get("r_frame_rate"))
    if fps <= 0:
        fps = 30.0

    video_codec = str(video_stream.get("codec_name", ""))
    audio_codec = str(audio_stream.get("codec_name")) if audio_stream and audio_stream.get("codec_name") else None
    has_audio = audio_stream is not None

    size_bytes = int(fmt.get("size") or resolved.stat().st_size)
    bit_rate = int(_parse_num(fmt.get("bit_rate") or video_stream.get("bit_rate")))

    return VideoInfo(
        path=resolved,
        duration=duration,
        width=width,
        height=height,
        fps=fps,
        video_codec=video_codec,
        audio_codec=audio_codec,
        has_audio=has_audio,
        size_bytes=size_bytes,
        bit_rate=bit_rate,
        rotation=rotation,
    )
