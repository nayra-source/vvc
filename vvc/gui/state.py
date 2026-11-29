from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from vvc.config import AppSettings
from vvc.core.cache import AnalysisCache
from vvc.core.workers import BackgroundTask, UiBridge
from vvc.hardware import HardwareInfo
from vvc.models import (
    AnalysisResult,
    ExportResult,
    ScoredClip,
    VideoInfo,
)
from vvc.platform_utils import AppDirs


@dataclass
class AppState:
    """Central non-widget application state for Viral Video Clipper."""

    settings: AppSettings
    hw: HardwareInfo | None
    dirs: AppDirs
    cache: AnalysisCache
    bridge: UiBridge
    video: VideoInfo | None = None
    analysis: AnalysisResult | None = None
    clips: list[ScoredClip] = field(default_factory=list)
    task: BackgroundTask | None = None
    results: list[ExportResult] = field(default_factory=list)

    def busy(self) -> bool:
        """Return True if a background task is currently active."""
        return self.task is not None and self.task.running

    def output_dir(self) -> Path | None:
        """Return the user configured export output directory."""
        return self.settings.export.output_dir

    def approved_clips(self) -> list[ScoredClip]:
        """Return all clips marked as approved by the user."""
        return [c for c in self.clips if c.approved]

    @property
    def ffmpeg_bin(self) -> Path:
        """Return resolved path to ffmpeg executable."""
        if self.hw and self.hw.ffmpeg_path:
            return self.hw.ffmpeg_path
        from vvc.platform_utils import resolve_tool
        return resolve_tool("ffmpeg") or Path("ffmpeg")
