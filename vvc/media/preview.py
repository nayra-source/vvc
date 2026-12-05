from __future__ import annotations

import io
import logging
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

from vvc.core.events import CancelToken
from vvc.platform_utils import popen_kwargs, resolve_tool

if TYPE_CHECKING:
    import PIL.Image

logger = logging.getLogger("vvc.media.preview")


def grab_frame(
    ffmpeg: Path,
    video: Path,
    t: float,
    max_width: int = 640,
    vf_prefix: str = "",
    width: int | None = None,
) -> bytes | None:
    """Extract a single video frame as PNG bytes using image2pipe."""
    if width is not None:
        max_width = width
    scale_filter = f"scale={max_width}:-2:force_original_aspect_ratio=decrease"
    if vf_prefix:
        vf = f"{vf_prefix},{scale_filter}"
    else:
        vf = scale_filter

    for back in (0.0, 0.6, 1.6):
        at = max(t - back, 0.0)
        cmd = [
            str(ffmpeg),
            "-hide_banner",
            "-loglevel",
            "error",
            "-nostdin",
            "-ss",
            f"{at:.3f}",
            "-i",
            str(video),
            "-an",
            "-vf",
            vf,
            "-frames:v",
            "1",
            "-f",
            "image2pipe",
            "-c:v",
            "png",
            "-",
        ]
        try:
            res = subprocess.run(
                cmd,
                capture_output=True,
                timeout=15.0,
                **popen_kwargs(),
            )
            if res.returncode == 0 and res.stdout and len(res.stdout) > 200:
                return res.stdout
        except Exception:
            pass

    return None


def grab_pil(
    ffmpeg: Path,
    video: Path,
    t: float,
    max_width: int = 640,
    vf_prefix: str = "",
) -> PIL.Image.Image | None:
    """Extract a single video frame as a PIL Image."""
    raw_bytes = grab_frame(ffmpeg, video, t, max_width=max_width, vf_prefix=vf_prefix)
    if not raw_bytes:
        return None

    try:
        from PIL import Image

        return Image.open(io.BytesIO(raw_bytes))
    except Exception as exc:
        logger.warning(f"Failed to decode PNG frame to PIL Image: {exc}")
        return None


def render_preview_clip(
    ffmpeg: Path,
    video: Path,
    start: float,
    end: float,
    out_path: Path,
    cancel: CancelToken | None = None,
    max_height: int = 480,
    vf_prefix: str = "",
) -> Path:
    """Render a lightweight, fast preview video file (ultrafast libx264/aac)."""
    if cancel is not None:
        cancel.raise_if_cancelled()
    dur = max(0.1, end - start)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    scale_filter = f"scale=-2:{max_height}"
    vf = f"{vf_prefix},{scale_filter}" if vf_prefix else scale_filter

    cmd = [
        str(ffmpeg),
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-ss",
        f"{start:.3f}",
        "-i",
        str(video),
        "-t",
        f"{dur:.3f}",
        "-vf",
        vf,
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-crf",
        "30",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "96k",
        "-movflags",
        "+faststart",
        str(out_path),
    ]

    proc: subprocess.Popen[Any] | None = None
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, **popen_kwargs())
        if cancel is not None:
            cancel.register_process(proc)
        _, stderr = proc.communicate()
        if cancel is not None:
            cancel.unregister_process(proc)

        if cancel is not None:
            cancel.raise_if_cancelled()
        if proc.returncode != 0:
            err = stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"Preview render failed: {err}")
        return out_path
    finally:
        if proc is not None and cancel is not None:
            cancel.unregister_process(proc)


def find_ffplay(ffmpeg: Path | None = None) -> Path | None:
    """Find ffplay binary as a sibling of ffmpeg or in system search paths."""
    ext = ".exe" if sys.platform.startswith("win") else ""
    if ffmpeg is not None:
        sibling = ffmpeg.with_name(f"ffplay{ext}")
        if sibling.is_file():
            return sibling.resolve()

    found = resolve_tool("ffplay")
    return found.resolve() if found else None


def play_segment(ffplay: Path, video: Path, start: float, end: float) -> subprocess.Popen:
    """Launch ffplay subprocess to playback segment [start, end] non-blockingly."""
    dur = max(0.1, end - start)
    cmd = [
        str(ffplay),
        "-ss",
        f"{start:.3f}",
        "-t",
        f"{dur:.3f}",
        "-autoexit",
        "-window_title",
        f"Preview: {video.name} [{start:.1f}s - {end:.1f}s]",
        str(video),
    ]
    return subprocess.Popen(cmd, **popen_kwargs())
