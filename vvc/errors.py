"""Central error codes and human-friendly exception mapping for VVC."""
from __future__ import annotations

import errno
import re
import socket
from dataclasses import dataclass
from typing import Any

from vvc.models import Cancelled, ToolMissingError, VVCError

ERROR_CODES: tuple[str, ...] = (
    "NETWORK_OFFLINE",
    "DISK_FULL",
    "FILE_NOT_FOUND",
    "FILE_UNREADABLE",
    "UNSUPPORTED_FORMAT",
    "PERMISSION_DENIED",
    "DOWNLOAD_FAILED",
    "DOWNLOAD_UNAVAILABLE",
    "ASSET_DOWNLOAD_FAILED",
    "OUT_OF_MEMORY",
    "FFMPEG_FAILED",
    "EXPORT_FAILED",
    "OLLAMA_UNAVAILABLE",
    "TRANSLATION_FAILED",
    "CANCELLED",
    "BACKEND_UNAVAILABLE",
    "INVALID_INPUT",
    "UNKNOWN",
)

_WINDOWS_PATH_RE = re.compile(r"[A-Za-z]:\\(?:[^\\\s\"']+\\)+([^\\\s\"']+)")
_POSIX_PATH_RE = re.compile(r"/(?:Users|home|tmp|var|opt|etc|Volumes|private)/[^\s\"']+?/([^/\s\"']+)")


def sanitize_technical_for_display(text: str) -> str:
    """Strip full directory prefixes if any path appears, leaving at most the filename."""
    cleaned = _WINDOWS_PATH_RE.sub(r"\1", text)
    cleaned = _POSIX_PATH_RE.sub(r"\1", cleaned)
    return cleaned.strip()


@dataclass(frozen=True)
class FriendlyError:
    """Structured, user-safe error payload alongside technical detail for logs."""

    code: str
    user_message: str
    user_hint: str
    technical_detail: str
    retryable: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "user_message": self.user_message,
            "user_hint": self.user_hint,
            "technical_detail": self.technical_detail,
            "retryable": bool(self.retryable),
        }


_MESSAGES: dict[str, tuple[str, str, bool]] = {
    "NETWORK_OFFLINE": (
        "We couldn't reach the internet.",
        "Please check your connection and try again.",
        True,
    ),
    "DISK_FULL": (
        "Your disk is almost full.",
        "Free up some space and try again.",
        True,
    ),
    "FILE_NOT_FOUND": (
        "We couldn't find that file.",
        "Check that the file still exists and wasn't moved, then try again.",
        True,
    ),
    "FILE_UNREADABLE": (
        "This file couldn't be read.",
        "Make sure the file isn't corrupted or in use by another app, then try again.",
        True,
    ),
    "UNSUPPORTED_FORMAT": (
        "This video file couldn't be opened.",
        "Try a different file or convert it to MP4.",
        False,
    ),
    "PERMISSION_DENIED": (
        "Permission was denied to access this file or folder.",
        "Choose a folder you have permission to write to, or check your system privacy settings.",
        True,
    ),
    "DOWNLOAD_FAILED": (
        "The video download didn't finish.",
        "Check the link and your internet connection, then try again.",
        True,
    ),
    "DOWNLOAD_UNAVAILABLE": (
        "This video isn't available to download.",
        "Make sure the video is public and the link is still active.",
        False,
    ),
    "ASSET_DOWNLOAD_FAILED": (
        "A required component couldn't be downloaded.",
        "Check your internet connection and click Retry to finish setup.",
        True,
    ),
    "OUT_OF_MEMORY": (
        "Your computer ran low on memory while processing.",
        "Close other heavy apps or choose a smaller Whisper model in Creating, then try again.",
        True,
    ),
    "FFMPEG_FAILED": (
        "Video processing ran into a snag.",
        "Try exporting again or check that the source video plays normally.",
        True,
    ),
    "EXPORT_FAILED": (
        "Your clip couldn't be exported.",
        "Check that the destination folder has space and try exporting again.",
        True,
    ),
    "OLLAMA_UNAVAILABLE": (
        "Ollama isn't responding on this computer.",
        "Start Ollama if you want local AI scoring, or continue without it.",
        True,
    ),
    "TRANSLATION_FAILED": (
        "Caption translation couldn't be completed.",
        "Keeping your original-language captions instead. You can still export normally.",
        True,
    ),
    "CANCELLED": (
        "This task was cancelled.",
        "You can start again whenever you're ready.",
        True,
    ),
    "BACKEND_UNAVAILABLE": (
        "A required background component isn't ready.",
        "Try restarting the app or running setup again.",
        True,
    ),
    "INVALID_INPUT": (
        "Something in that request wasn't valid.",
        "Check your selection or link and try again.",
        False,
    ),
    "UNKNOWN": (
        "Something went wrong on our side. Your video and clips are safe.",
        "Please try again.",
        True,
    ),
}


def make_friendly_error(code: str, technical_detail: str = "") -> FriendlyError:
    """Construct a FriendlyError for a known error code."""
    resolved_code = code if code in _MESSAGES else "UNKNOWN"
    msg, hint, retryable = _MESSAGES[resolved_code]
    return FriendlyError(
        code=resolved_code,
        user_message=msg,
        user_hint=hint,
        technical_detail=sanitize_technical_for_display(technical_detail),
        retryable=retryable,
    )


def map_exception(exc: BaseException, *, context: str = "") -> FriendlyError:
    """Map any Python exception to a structured, human-friendly FriendlyError."""
    tech = f"{type(exc).__name__}: {exc}"
    msg_lower = str(exc).lower()

    if isinstance(exc, Cancelled):
        return make_friendly_error("CANCELLED", tech)

    if isinstance(exc, MemoryError) or "out of memory" in msg_lower or "cuda error: out of memory" in msg_lower:
        return make_friendly_error("OUT_OF_MEMORY", tech)

    if isinstance(exc, OSError):
        err_no = getattr(exc, "errno", None)
        if err_no == errno.ENOSPC or "no space left" in msg_lower or "disk full" in msg_lower:
            return make_friendly_error("DISK_FULL", tech)
        if isinstance(exc, PermissionError) or err_no in (errno.EACCES, errno.EPERM):
            return make_friendly_error("PERMISSION_DENIED", tech)
        if isinstance(exc, FileNotFoundError) or err_no == errno.ENOENT:
            return make_friendly_error("FILE_NOT_FOUND", tech)

    if isinstance(exc, (TimeoutError, socket.gaierror)) or any(
        tok in msg_lower
        for tok in (
            "no internet",
            "offline",
            "connectionerror",
            "connection refused",
            "name resolution",
            "nodename nor servname",
            "failed to resolve",
            "timed out",
            "network is unreachable",
        )
    ):
        if context == "assets":
            return make_friendly_error("ASSET_DOWNLOAD_FAILED", tech)
        return make_friendly_error("NETWORK_OFFLINE", tech)

    if isinstance(exc, ToolMissingError):
        return make_friendly_error("BACKEND_UNAVAILABLE", tech)

    # Check known VVCError / runtime message patterns
    if any(tok in msg_lower for tok in ("no space left", "not enough free disk", "disk full")):
        return make_friendly_error("DISK_FULL", tech)
    if any(tok in msg_lower for tok in ("permission denied", "access is denied")):
        return make_friendly_error("PERMISSION_DENIED", tech)
    if any(tok in msg_lower for tok in ("does not exist", "file not found", "no such file")):
        return make_friendly_error("FILE_NOT_FOUND", tech)
    if any(
        tok in msg_lower
        for tok in (
            "unsupported",
            "moov atom",
            "invalid data found",
            "could not probe",
            "no video stream",
            "not a valid video",
        )
    ):
        return make_friendly_error("UNSUPPORTED_FORMAT", tech)
    if any(tok in msg_lower for tok in ("corrupt", "unreadable", "truncated")):
        return make_friendly_error("FILE_UNREADABLE", tech)
    if "ollama" in msg_lower:
        return make_friendly_error("OLLAMA_UNAVAILABLE", tech)
    if any(tok in msg_lower for tok in ("nllb", "translation failed")):
        return make_friendly_error("TRANSLATION_FAILED", tech)
    if any(tok in msg_lower for tok in ("private_or_removed", "unavailable", "http error 404", "video unavailable")):
        return make_friendly_error("DOWNLOAD_UNAVAILABLE", tech)
    if any(tok in msg_lower for tok in ("yt-dlp", "download failed", "could not fetch")) or context == "download":
        return make_friendly_error("DOWNLOAD_FAILED", tech)
    if any(tok in msg_lower for tok in ("could not download", "sha-256", "checksum")) or context == "assets":
        return make_friendly_error("ASSET_DOWNLOAD_FAILED", tech)
    if any(tok in msg_lower for tok in ("ffmpeg", "ffprobe", "libass", "encoder", "subtitles")):
        return make_friendly_error("FFMPEG_FAILED", tech)
    if context == "export":
        return make_friendly_error("EXPORT_FAILED", tech)
    if isinstance(exc, VVCError) and any(
        tok in msg_lower for tok in ("required", "invalid", "must be", "cannot be empty", "unknown")
    ):
        return make_friendly_error("INVALID_INPUT", tech)

    return make_friendly_error("UNKNOWN", tech)
