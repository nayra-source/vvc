"""Workspace views wrapping panels for the studio application shell."""
from __future__ import annotations

from typing import Any
import customtkinter as ctk

from vvc.core.events import Event
from vvc.gui.panels.analysis_panel import AnalysisPanel
from vvc.gui.panels.export_panel import ExportPanel
from vvc.gui.panels.review_panel import ReviewPanel
from vvc.gui.panels.source_panel import SourcePanel
from vvc.gui.state import AppState
from vvc.gui.theme import T
from vvc.gui.widgets import PanelHost


class SourceWorkspace(ctk.CTkFrame):
    """Step 1: Source video selection and inspection workspace."""

    def __init__(self, master: Any, state: AppState, host: PanelHost) -> None:
        super().__init__(master, fg_color=T.BG)
        self.panel = SourcePanel(self, state=state, host=host)
        self.panel.pack(fill="both", expand=True)

    def refresh(self) -> None:
        self.panel.refresh()

    def on_event(self, event: Event) -> None:
        self.panel.on_event(event)


class AnalyzeWorkspace(ctk.CTkFrame):
    """Step 2: AI Multi-modal analysis, transcription, and scoring workspace."""

    def __init__(self, master: Any, state: AppState, host: PanelHost) -> None:
        super().__init__(master, fg_color=T.BG)
        self.panel = AnalysisPanel(self, state=state, host=host)
        self.panel.pack(fill="both", expand=True)

    def refresh(self) -> None:
        self.panel.refresh()

    def on_event(self, event: Event) -> None:
        self.panel.on_event(event)


class ReviewWorkspace(ctk.CTkFrame):
    """Step 3: Viral candidate review, fine-trimming, and approval workspace."""

    def __init__(self, master: Any, state: AppState, host: PanelHost) -> None:
        super().__init__(master, fg_color=T.BG)
        self.panel = ReviewPanel(self, state=state, host=host)
        self.panel.pack(fill="both", expand=True)

    def refresh(self) -> None:
        self.panel.refresh()

    def on_event(self, event: Event) -> None:
        self.panel.on_event(event)


class ExportWorkspace(ctk.CTkFrame):
    """Step 4: Smart reframe, captions, and batch export workspace."""

    def __init__(self, master: Any, state: AppState, host: PanelHost) -> None:
        super().__init__(master, fg_color=T.BG)
        self.panel = ExportPanel(self, state=state, host=host)
        self.panel.pack(fill="both", expand=True)

    def refresh(self) -> None:
        self.panel.refresh()

    def on_event(self, event: Event) -> None:
        self.panel.on_event(event)


__all__ = [
    "AnalyzeWorkspace",
    "ExportWorkspace",
    "ReviewWorkspace",
    "SourceWorkspace",
]
