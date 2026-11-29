"""Review Workspace Panel.

Assembles the 3-column + bottom timeline video editing studio:
- Left: ClipListPanel (300px) - Filterable, sortable, virtualized clip card list with thumbnails.
- Center: MonitorPanel (flex) - Video viewport, WYSIWYG crop guides, safe zones, stream playback.
- Right: InspectorPanel (340px) - Viral score breakdown, word-by-word transcript, trim nudging.
- Bottom: TimelinePanel - Multi-track canvas with RMS audio waveform, cuts, speech, clip bands.

Coordinates data flow bidirectionally through AppState and ReviewModel.
"""
from __future__ import annotations

from typing import Any
import customtkinter as ctk

from vvc.core.events import Event
from vvc.gui.panels.review.clip_list import ClipListPanel
from vvc.gui.panels.review.inspector import InspectorPanel
from vvc.gui.panels.review.monitor import MonitorPanel
from vvc.gui.panels.review.timeline import TimelinePanel
from vvc.gui.review_model import ReviewModel
from vvc.gui.state import AppState
from vvc.gui.theme import T
from vvc.gui.widgets import PanelHost
from vvc.models import AnalysisResult


class ReviewPanel(ctk.CTkFrame):
    """NLE-style Review Studio with clip triage, monitor overlays, inspector, and interactive timeline."""

    def __init__(self, master: Any, state: AppState, host: PanelHost, **kwargs: Any) -> None:
        super().__init__(master, fg_color=T.BG, corner_radius=0, **kwargs)
        self._state = state
        self._host = host

        # Single observable ReviewModel
        self.model = ReviewModel()

        self._build_layout()
        self._unsubscribe = self.model.subscribe(self._on_model_event)

    def destroy(self) -> None:
        if hasattr(self, "_unsubscribe") and self._unsubscribe:
            self._unsubscribe()
        super().destroy()

    def _build_layout(self) -> None:
        # Vertical split: Top (3 columns) + Bottom (Timeline)
        self.grid_rowconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=0)
        self.grid_columnconfigure(0, weight=1)

        # 1. Top Three-Column Container
        top_container = ctk.CTkFrame(self, fg_color=T.BG, corner_radius=0)
        top_container.grid(row=0, column=0, sticky="nsew", padx=0, pady=0)

        top_container.grid_rowconfigure(0, weight=1)
        top_container.grid_columnconfigure(0, weight=0)  # Left: fixed 300px
        top_container.grid_columnconfigure(1, weight=1)  # Center: flex
        top_container.grid_columnconfigure(2, weight=0)  # Right: fixed 340px

        # Left Column: Clip List
        self.clip_list = ClipListPanel(
            top_container,
            model=self.model,
            state=self._state,
            on_request_focus=lambda: self.focus_set(),
        )
        self.clip_list.grid(row=0, column=0, sticky="nsew", padx=(0, 1), pady=0)

        # Center Column: Monitor
        self.monitor = MonitorPanel(
            top_container,
            model=self.model,
            state=self._state,
        )
        self.monitor.grid(row=0, column=1, sticky="nsew", padx=0, pady=0)

        # Right Column: Inspector
        self.inspector = InspectorPanel(
            top_container,
            model=self.model,
            state=self._state,
        )
        self.inspector.grid(row=0, column=2, sticky="nsew", padx=(1, 0), pady=0)

        # 2. Bottom Timeline Container
        self.timeline = TimelinePanel(
            self,
            model=self.model,
            state=self._state,
        )
        self.timeline.grid(row=1, column=0, sticky="ew", padx=0, pady=(1, 0))

        # Setup top-level studio keyboard shortcuts
        self._bind_studio_shortcuts()

    def _bind_studio_shortcuts(self) -> None:
        try:
            top = self.winfo_toplevel()
            top.bind("<space>", lambda _: self.monitor.toggle_playback())
            top.bind("<Home>", lambda _: self.model.set_playhead(self.model.selected_clip.start if self.model.selected_clip else 0.0))
            top.bind("<End>", lambda _: self.model.set_playhead(self.model.selected_clip.end if self.model.selected_clip else self.model.duration))
            top.bind("<Up>", lambda _: self.clip_list.navigate_selection(-1))
            top.bind("<Down>", lambda _: self.clip_list.navigate_selection(1))
            top.bind("<a>", lambda _: self._shortcut_approve(True))
            top.bind("<A>", lambda _: self._shortcut_approve(True))
            top.bind("<r>", lambda _: self._shortcut_approve(False))
            top.bind("<R>", lambda _: self._shortcut_approve(False))
        except Exception:
            pass

    def _shortcut_approve(self, approved: bool) -> None:
        if self.model.selected_id is not None:
            self.model.set_approved(self.model.selected_id, approved)

    def refresh(self) -> None:
        """Sync model data with current AppState."""
        clips = list(self._state.clips)
        duration = 0.0
        if self._state.video:
            duration = self._state.video.duration
        elif clips:
            duration = max(c.end for c in clips)

        transcript = None
        cuts = None
        analysis = self._state.analysis
        if isinstance(analysis, AnalysisResult):
            transcript = analysis.transcript
            if analysis.visual:
                cuts = analysis.visual.cuts

        min_clip_s = self._state.settings.analysis.min_duration if hasattr(self._state.settings, "analysis") else 15.0
        max_clip_s = self._state.settings.analysis.max_duration if hasattr(self._state.settings, "analysis") else 60.0

        self.model.set_data(
            clips=clips,
            duration=duration,
            transcript=transcript,
            cuts=cuts,
            min_clip_s=min_clip_s,
            max_clip_s=max_clip_s,
        )

        self.clip_list.rebuild_cards()
        self.inspector.refresh()
        self.timeline.redraw_all()
        self.monitor.request_frame_update()

    def on_event(self, event: Event) -> None:
        """Handle background events from the application pipeline."""
        pass

    def _on_model_event(self, event: str, data: Any) -> None:
        """Sync edits back to AppState."""
        if event in ("edit", "clips", "all"):
            self._state.clips = list(self.model.clips)
