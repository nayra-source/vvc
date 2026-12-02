from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Literal

OSKind = Literal["macos", "windows", "linux"]


def normalize_os(platform_name: str | None = None) -> OSKind:
    """Normalize sys.platform or OS string to 'macos', 'windows', or 'linux'."""
    raw = (platform_name if platform_name is not None else sys.platform).strip().lower()
    if raw in ("darwin", "macos", "mac"):
        return "macos"
    if raw in ("win32", "windows", "win"):
        return "windows"
    return "linux"


def default_export_ext(platform_name: str | None = None) -> str:
    """Return the default export container extension for the given OS."""
    os_kind = normalize_os(platform_name)
    if os_kind == "macos":
        return ".mov"
    return ".mp4"


def preferred_hw_encoders(platform_name: str | None = None) -> tuple[str, ...]:
    """Return ordered hardware H.264 encoder names for the given OS."""
    os_kind = normalize_os(platform_name)
    if os_kind == "macos":
        return ("h264_videotoolbox",)
    if os_kind == "windows":
        return ("h264_nvenc", "h264_qsv", "h264_amf")
    return ("h264_nvenc", "h264_qsv", "h264_vaapi")


def modifier_key_label(platform_name: str | None = None) -> str:
    """Return the primary shortcut modifier key label ('Cmd' or 'Ctrl')."""
    return "Cmd" if normalize_os(platform_name) == "macos" else "Ctrl"


def default_videos_dir(platform_name: str | None = None, home: Path | None = None) -> Path:
    """Return the OS-appropriate Videos directory path."""
    os_kind = normalize_os(platform_name)
    base = home if home is not None else Path.home()
    if os_kind == "macos":
        return base / "Movies"
    if os_kind == "windows":
        return base / "Videos"
    xdg_videos = os.environ.get("XDG_VIDEOS_DIR", "").strip()
    if xdg_videos:
        return Path(xdg_videos)
    return base / "Videos"
