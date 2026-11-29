"""GUI controllers managing application mutations, validation, and persistence."""
from __future__ import annotations

import copy
from collections.abc import Callable
from pathlib import Path

from vvc.config import (
    ASPECT_PRESETS,
    FIT_CROP,
    FIT_MODES,
    FORMATS,
    RESOLUTION_PRESETS,
    AspectPreset,
)
from vvc.gui.state import AppState
from vvc.models import ExportSettings, VVCError


class ExportController:
    """Controller coordinating export configuration mutations, UI validation, and option mapping."""

    def __init__(self, state: AppState, on_change: Callable[[], None] | None = None) -> None:
        self._state = state
        self._on_change = on_change

    @property
    def settings(self) -> ExportSettings:
        """Direct access to current export settings."""
        return self._state.settings.export

    def _notify(self) -> None:
        if self._on_change is not None:
            self._on_change()

    # --- Aspect ratio & fit mode options ---
    @staticmethod
    def aspect_presets() -> tuple[AspectPreset, ...]:
        return ASPECT_PRESETS

    @staticmethod
    def fit_modes() -> tuple[str, ...]:
        return FIT_MODES

    @staticmethod
    def resolution_presets() -> tuple[tuple[str, int], ...]:
        return RESOLUTION_PRESETS

    def aspect_labels(self) -> list[str]:
        return [p.label for p in ASPECT_PRESETS]

    def current_aspect_label(self) -> str:
        for p in ASPECT_PRESETS:
            if p.key == self.settings.aspect:
                return p.label
        return "Original"

    def set_aspect_by_label(self, label: str) -> None:
        for p in ASPECT_PRESETS:
            if p.label == label or p.key == label:
                self.settings.aspect = p.key
                self._notify()
                return
        # Fallback
        self.settings.aspect = "Original"
        self._notify()

    def set_fit(self, fit: str) -> None:
        if fit in FIT_MODES:
            self.settings.fit = fit
        else:
            self.settings.fit = FIT_CROP
        self._notify()

    def set_face_aware(self, enabled: bool) -> None:
        self.settings.face_aware = bool(enabled)
        self._notify()

    def can_enable_face_aware(self) -> bool:
        """Face-aware crop is eligible only when cropping to vertical or square formats."""
        is_vert_or_sq = self.settings.aspect in ("9:16 Vertical", "4:5 Vertical", "1:1 Square")
        is_crop = self.settings.fit == FIT_CROP
        return is_vert_or_sq and is_crop

    def set_output_height(self, height: int) -> None:
        self.settings.output_height = max(0, int(height))
        self._notify()

    def set_format(self, ext: str) -> None:
        normalized = ext if ext.startswith(".") else f".{ext.lower()}"
        if normalized not in FORMATS:
            raise VVCError(f"Unsupported format '{ext}'")
        self.settings.ext = normalized
        self._notify()

    def set_fast_copy(self, fast_copy: bool) -> None:
        self.settings.fast_copy = bool(fast_copy)
        self._notify()

    def set_captions(self, enabled: bool) -> None:
        self.settings.captions = bool(enabled)
        self._notify()

    def set_highlight_color(self, hex_color: str) -> None:
        self.settings.caption_style.highlight_color = hex_color
        self._notify()

    def set_hw_encoder(self, enabled: bool) -> None:
        self.settings.use_hw_encoder = bool(enabled)
        self._notify()

    def set_name_template(self, tmpl: str) -> None:
        val = tmpl.strip()
        if val:
            self.settings.name_template = val
            self._notify()

    def set_output_dir(self, path: Path | None) -> None:
        self.settings.output_dir = path
        self._notify()

    def snapshot_settings(self) -> ExportSettings:
        """Create an isolated, validated snapshot of export settings for a background job."""
        return copy.deepcopy(self.settings)
