from __future__ import annotations

import re

from yt_dlp.utils import (
    ContentTooShortError,
    ExtractorError,
    GeoRestrictedError,
    PostProcessingError,
    UnavailableVideoError,
    UnsupportedError,
    YoutubeDLError,
)
from yt_dlp.utils import (
    DownloadError as YdlDownloadError,
)

from vvc.download.models import DownloadError, UserError
from vvc.models import Cancelled, ToolMissingError, VVCError

_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def _clean_msg(exc: BaseException) -> str:
    msg = _ANSI.sub("", str(exc)).strip()
    return re.sub(r"^ERROR:\s*", "", msg).strip()


def friendly_error(exc: BaseException) -> UserError:
    """Map any downloader, yt-dlp, FFmpeg, or OS exception to a structured UserError."""
    if isinstance(exc, Cancelled):
        return UserError(
            code="cancelled",
            message="Download cancelled.",
            hint="Temporary files were removed.",
            action="",
        )
    if isinstance(exc, DownloadError):
        return exc.to_user_error()
    if isinstance(exc, ToolMissingError):
        return UserError(
            code="ffmpeg_missing",
            message=str(exc),
            hint="Install FFmpeg and ffprobe, then check System Setup.",
            action="open_setup",
        )
    if isinstance(exc, PermissionError):
        return UserError(
            code="folder_not_writable",
            message="The chosen folder is not writable.",
            hint=str(exc),
            action="choose_folder",
        )
    if isinstance(exc, TimeoutError):
        return UserError(
            code="timeout",
            message="The connection timed out while contacting the site.",
            hint="Check your internet connection and try again.",
            action="retry",
        )
    if isinstance(exc, GeoRestrictedError):
        return UserError(
            code="geo_blocked",
            message="This video is not available in your region.",
            hint="",
            action="",
        )
    if isinstance(exc, UnsupportedError):
        return UserError(
            code="unsupported_site",
            message="This site is not supported by the downloader.",
            hint="Check the link or update the downloader engine.",
            action="update_engine",
        )
    if isinstance(exc, UnavailableVideoError):
        return UserError(
            code="private_or_removed",
            message="This video is private, removed, or unavailable.",
            hint="",
            action="",
        )
    if isinstance(exc, ContentTooShortError):
        return UserError(
            code="timeout",
            message="The download ended before the full file arrived.",
            hint="Check your connection and retry.",
            action="retry",
        )
    if isinstance(exc, PostProcessingError):
        return UserError(
            code="conversion_failed",
            message="Post-processing failed while preparing the video.",
            hint=_clean_msg(exc),
            action="check_logs",
        )

    msg = _clean_msg(exc)
    low = msg.lower()

    if isinstance(exc, (YdlDownloadError, ExtractorError, YoutubeDLError)) or "yt-dlp" in low:
        if any(k in low for k in ("this live event will begin", "premieres in", "upcoming")):
            return UserError(
                code="not_started",
                message="This video hasn't started yet.",
                hint="Wait until the stream or premiere begins.",
                action="",
            )
        if any(k in low for k in ("post-live", "being processed", "live stream recording is not available")):
            return UserError(
                code="post_live_processing",
                message="This finished live stream is still being processed. Try again later.",
                hint="",
                action="retry_later",
            )
        if "drm" in low or "widevine" in low or "fairplay" in low:
            return UserError(
                code="drm_protected",
                message="This video is DRM-protected and cannot be downloaded.",
                hint="",
                action="",
            )
        if any(k in low for k in ("geo", "not available in your country", "blocked in your country")):
            return UserError(
                code="geo_blocked",
                message="This video is not available in your region.",
                hint="",
                action="",
            )
        if any(k in low for k in (
            "sign in", "confirm your age", "age-restricted", "not a bot", "members-only",
            "login required", "cookies", "authentication",
        )):
            return UserError(
                code="auth_or_bot_check",
                message="This video requires sign-in, age verification, or a bot check. Public videos only.",
                hint="",
                action="",
            )
        if any(k in low for k in ("private video", "video unavailable", "has been removed", "404", "not found")):
            return UserError(
                code="private_or_removed",
                message="This video is private, removed, or unavailable.",
                hint="",
                action="",
            )
        if any(k in low for k in ("429", "too many requests", "rate limit")):
            return UserError(
                code="rate_limited",
                message="Too many requests to this site. Wait a moment and try again.",
                hint="",
                action="retry_later",
            )
        if any(k in low for k in (
            "timed out", "timeout", "read timed out",
        )):
            return UserError(
                code="timeout",
                message="The connection timed out while contacting the site.",
                hint="Check your internet connection and try again.",
                action="retry",
            )
        if any(k in low for k in (
            "getaddrinfo", "nodename nor servname", "name resolution", "network is unreachable",
            "connection refused", "connection reset", "urlopen error", "failed to resolve",
        )):
            return UserError(
                code="no_internet",
                message="No internet connection or site unreachable.",
                hint="Check your internet connection and try again.",
                action="retry",
            )
        if any(k in low for k in ("unsupported url", "no suitable extractor")):
            return UserError(
                code="unsupported_site",
                message="This site is not supported by the downloader.",
                hint="Check the link or update the downloader engine.",
                action="update_engine",
            )
        if any(k in low for k in ("requested format is not available", "403", "unable to extract", "extractor")):
            return UserError(
                code="extractor_broken",
                message="Could not extract video streams. The site may have changed.",
                hint="Try updating the downloader engine in Settings.",
                action="update_engine",
            )

    if "no space left" in low or "not enough free disk space" in low:
        return UserError(
            code="disk_full",
            message=msg or "Not enough free disk space in the chosen folder.",
            hint="Choose a folder on a drive with more free space.",
            action="choose_folder",
        )
    if isinstance(exc, VVCError):
        return UserError(code="download_error", message=msg, hint="", action="")

    return UserError(
        code="download_error",
        message=msg or "An unexpected download error occurred.",
        hint="",
        action="check_logs",
    )
