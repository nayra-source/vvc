"""Studio design system widget exports and backwards compatibility shims."""
from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from typing import Any
import customtkinter as ctk

from vvc.core.events import ProgressEvent
from vvc.gui.theme import F, T, font, score_color
from vvc.gui.widgets.base import (
    Button,
    Card,
    Chip,
    IconButton,
    PanelHost,
    Section,
    Tooltip,
    safe_callback,
    set_global_ui_error_handler,
    setup_mousewheel_scrolling,
)
from vvc.gui.widgets.feedback import (
    Dialog,
    EmptyState,
    LogDrawer,
    ProgressDock,
    ScoreBadge,
    ScoreBar,
    ScoreRing,
    Toast,
    ToastManager,
)
from vvc.gui.widgets.inputs import (
    FolderPicker,
    LabeledField,
    SegmentedControl,
    Slider,
    Stepper,
    Toggle,
)

# --------------------------------------------------------------------------- #
# Backwards-compatibility aliases for existing panels (Phases 1-2)
# --------------------------------------------------------------------------- #
def primary_button(
    master: Any,
    text: str,
    command: Callable[..., Any] | None = None,
    width: int = 140,
    height: int = 36,
    icon: Any = None,
    **kwargs: Any,
) -> ctk.CTkButton:
    return Button(master, text=text, variant="primary", command=command, width=width, height=height, **kwargs)


def secondary_button(
    master: Any,
    text: str,
    command: Callable[..., Any] | None = None,
    width: int = 110,
    height: int = 34,
    icon: Any = None,
    **kwargs: Any,
) -> ctk.CTkButton:
    return Button(master, text=text, variant="secondary", command=command, width=width, height=height, **kwargs)


def text_entry(
    master: Any,
    placeholder: str = "",
    var: tk.StringVar | None = None,
    width: int = 240,
    height: int = 34,
    **kwargs: Any,
) -> ctk.CTkEntry:
    return ctk.CTkEntry(
        master,
        textvariable=var,
        placeholder_text=placeholder,
        width=width,
        height=height,
        corner_radius=T.R_SM,
        font=font(size=12),
        fg_color=T.BG,
        border_color=T.BORDER,
        text_color=T.TEXT,
        **kwargs,
    )


class Segmented(SegmentedControl):
    """Alias for SegmentedControl."""
    pass


class LabeledSlider(Slider):
    """Alias for Slider."""
    pass


class LogBox(ctk.CTkFrame):
    """Adapter wrapping modern text log for panels."""

    def __init__(self, master: Any, height: int = 140, **kwargs: Any) -> None:
        super().__init__(master, fg_color=T.BG, corner_radius=T.R_SM, border_width=1, border_color=T.BORDER, height=height, **kwargs)
        self.pack_propagate(False)
        self._text = tk.Text(
            self,
            bg=T.BG,
            fg=T.TEXT,
            insertbackground=T.TEXT,
            selectbackground=T.OVERLAY,
            relief="flat",
            borderwidth=0,
            font=(font(size=11, mono=True).cget("family"), 10),
            padx=8,
            pady=8,
            wrap="char",
        )
        self._text.pack(fill="both", expand=True)
        self._text.tag_config("info", foreground=T.TEXT)
        self._text.tag_config("warning", foreground=T.WARN)
        self._text.tag_config("error", foreground=T.DANGER)

    def append(self, text: str, level: str = "info") -> None:
        self._text.configure(state="normal")
        tag = level.lower() if level.lower() in ("info", "warning", "error") else "info"
        self._text.insert("end", text + "\n", tag)
        self._text.see("end")
        self._text.configure(state="disabled")

    def clear(self) -> None:
        self._text.configure(state="normal")
        self._text.delete("1.0", "end")
        self._text.configure(state="disabled")


class ProgressBlock(ctk.CTkFrame):
    """Adapter wrapping ProgressBlock for existing panels."""

    def __init__(self, master: Any, **kwargs: Any) -> None:
        super().__init__(master, fg_color="transparent", **kwargs)
        self.lbl = ctk.CTkLabel(self, text="Ready", font=font(size=12, weight="bold"), text_color=T.TEXT)
        self.lbl.pack(anchor="w", pady=(0, 4))
        self.bar = ctk.CTkProgressBar(self, height=8, corner_radius=4, fg_color=T.RAISED, progress_color=T.ACCENT)
        self.bar.set(0.0)
        self.bar.pack(fill="x")

    def update_progress(self, event: ProgressEvent) -> None:
        self.bar.set(event.fraction)
        eta_txt = f" (ETA: {int(event.eta_s)}s)" if event.eta_s else ""
        self.lbl.configure(text=f"{event.message}{eta_txt}")

    def reset(self, message: str = "Ready") -> None:
        self.bar.set(0.0)
        self.lbl.configure(text=message)


__all__ = [
    "Button",
    "Card",
    "Chip",
    "Dialog",
    "EmptyState",
    "F",
    "FolderPicker",
    "IconButton",
    "LabeledField",
    "LabeledSlider",
    "LogBox",
    "LogDrawer",
    "PanelHost",
    "ProgressBlock",
    "ProgressDock",
    "ScoreBadge",
    "ScoreBar",
    "ScoreRing",
    "Section",
    "Segmented",
    "SegmentedControl",
    "Slider",
    "Stepper",
    "T",
    "Toast",
    "ToastManager",
    "Toggle",
    "Tooltip",
    "font",
    "primary_button",
    "safe_callback",
    "score_color",
    "secondary_button",
    "set_global_ui_error_handler",
    "setup_mousewheel_scrolling",
    "text_entry",
]
