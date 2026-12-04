from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from vvc.download.formats import FORMAT_SELECTOR

from vvc.models import VideoInfo, VVCError

INFO_MAX_AGE = 3 * 3600


@dataclass(frozen=True)
class UserError:
    """Structured user-facing error mapped from domain or yt-dlp failures."""

    code: str
    message: str
    hint: str = ""
    action: str = ""


class DownloadError(VVCError):
    """User-presentable downloader error with optional structured UserError."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "download_error",
        hint: str = "",
        action: str = "",
    ) -> None:
        super().__init__(message)
        self.code = code
        self.hint = hint
        self.action = action

    def to_user_error(self) -> UserError:
        return UserError(
            code=self.code,
            message=str(self),
            hint=self.hint,
            action=self.action,
        )


@dataclass(frozen=True)
class DownloadProgress:
    """Typed progress payload for download/convert stages (UI formats strings)."""

    stage: str
    fraction: float
    downloaded_bytes: int = 0
    total_bytes: int | None = None
    speed_bps: float | None = None
    eta_s: float | None = None


@dataclass
class StreamInfo:
    """Analyzed stream metadata from yt-dlp (raw dict stays backend-only)."""

    url: str = ""
    video_id: str = ""
    title: str = ""
    channel: str = ""
    site: str = ""
    live_status: str = ""
    is_live: bool = False
    is_upcoming: bool = False
    duration: float = 0.0
    width: int = 0
    height: int = 0
    fps: float = 0.0
    vcodec_raw: str = ""
    vfamily: str = ""
    acodec_raw: str = ""
    afamily: str = ""
    has_audio: bool = True
    hdr: bool = False
    size: float = 0.0
    size_exact: bool = False
    max_width: int = 0
    max_height: int = 0
    n_streams: int = 1
    selector: str = FORMAT_SELECTOR
    copy_width: int = 0
    copy_height: int = 0
    copy_family: str = ""
    cap: int | None = None
    available: tuple[tuple[int, float], ...] = ()
    thumbnail_url: str = ""
    thumbnail_path: Path | None = None
    formats_summary: str = ""
    raw: dict[str, Any] | None = field(default=None, repr=False, compare=False)
    fetched_at: float = 0.0

    @property
    def is_4k(self) -> bool:
        return self.height >= 2160 or self.width >= 3840

    def fresh(self, url: str) -> bool:
        """True when the cached yt-dlp result can be reused for this link."""
        return (
            bool(self.raw)
            and self.url == url
            and (time.time() - self.fetched_at) < INFO_MAX_AGE
        )


@dataclass(frozen=True)
class DownloadRequest:
    """Input configuration for a single video download job."""

    url: str
    out_dir: Path
    file_stem: str = ""
    mode: str = "auto"
    profile: int = 3
    cap: int | None = None
    speed: str = "fast"
    conflict_policy: str = "keep_both"
    add_height_to_name: bool = True
    cached: StreamInfo | None = None


@dataclass(frozen=True)
class Plan:
    """Concrete remux/transcode execution plan."""

    video: str  # "copy" | "x264" | "prores" | "original_mkv"
    audio: str  # "copy" | "aac" | "pcm" | "none" | "original"
    profile: int = 3
    hdr_forced: bool = False
    speed: str = "fast"
    ext: str = ".mov"


@dataclass(frozen=True)
class PlanSummary:
    """Structured plan description for UI & DownloadResult."""

    video_action: str
    audio_action: str
    est_bytes: float
    est_seconds: float
    warnings: tuple[str, ...] = ()
    mode: str = "auto"
    ext: str = ".mov"


@dataclass(frozen=True)
class DownloadResult:
    """Terminal result of download_video."""

    path: Path
    video_info: VideoInfo | None
    plan_summary: PlanSummary
    seconds: float
    replaced: bool = False
    skipped: bool = False
    notes: list[str] = field(default_factory=list)
