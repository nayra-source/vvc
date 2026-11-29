"""Base components, buttons, chips, and cards for the studio design system."""
from __future__ import annotations

import functools
import sys
import tkinter as tk
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal, Protocol
import customtkinter as ctk

from vvc.gui.icons import icon
from vvc.gui.theme import T, font


class PanelHost(Protocol):
    """Host interface exposed by App to individual workspaces and panels."""

    def start_task(
        self,
        kind: str,
        target: Callable[..., Any],
    ) -> None: ...

    def cancel_task(self) -> None: ...

    def show_tab(self, name: str) -> None: ...

    def show_error(self, title: str, message: str) -> None: ...

    def set_status(self, text: str) -> None: ...

    def save_settings(self) -> None: ...

    def request_probe(self, path: Path) -> None: ...

    def report_ui_error(self, context: str, exc: BaseException) -> None: ...


_global_ui_error_handler: Callable[[str, BaseException], None] | None = None


def set_global_ui_error_handler(handler: Callable[[str, BaseException], None]) -> None:
    """Register application-level error handler for safe_callback."""
    global _global_ui_error_handler
    _global_ui_error_handler = handler


def safe_callback(fn: Callable[..., Any]) -> Callable[..., Any]:
    """Decorator routing uncaught UI callback exceptions to report_ui_error."""
    @functools.wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        try:
            return fn(*args, **kwargs)
        except Exception as exc:
            context = getattr(fn, "__qualname__", str(fn))
            host = None
            if args:
                first = args[0]
                if hasattr(first, "report_ui_error"):
                    host = first
                elif hasattr(first, "_host") and hasattr(first._host, "report_ui_error"):
                    host = first._host
            if host is not None:
                host.report_ui_error(context, exc)
            elif _global_ui_error_handler is not None:
                _global_ui_error_handler(context, exc)
            else:
                import logging
                logging.getLogger("vvc.gui").error(f"Uncaught UI exception in {context}: {exc}", exc_info=True)
    return wrapper


def setup_mousewheel_scrolling(canvas_or_widget: Any) -> None:
    """Bind cross-platform mouse wheel scrolling (macOS/Windows/Linux Button-4/5)."""
    def _on_mousewheel(event: Any) -> None:
        if sys.platform == "darwin":
            delta = -1 * int(event.delta)
        elif sys.platform.startswith("win"):
            delta = -1 * int(event.delta / 120)
        else:
            if event.num == 4:
                delta = -1
            elif event.num == 5:
                delta = 1
            else:
                delta = 0
        try:
            canvas_or_widget.yview_scroll(delta, "units")
        except Exception:
            pass

    canvas_or_widget.bind("<MouseWheel>", _on_mousewheel)
    if not sys.platform.startswith(("darwin", "win")):
        canvas_or_widget.bind("<Button-4>", _on_mousewheel)
        canvas_or_widget.bind("<Button-5>", _on_mousewheel)


# --------------------------------------------------------------------------- #
# Tooltip
# --------------------------------------------------------------------------- #
class Tooltip:
    """Modern studio tooltip with 400ms delay, dark theme border, and screen boundary checks."""

    def __init__(self, widget: tk.Misc, text: str, delay_ms: int = 400) -> None:
        self.widget = widget
        self.text = text
        self.delay_ms = delay_ms
        self._after_id: str | None = None
        self._tip_window: tk.Toplevel | None = None

        self.widget.bind("<Enter>", self._on_enter, add="+")
        self.widget.bind("<Leave>", self._on_leave, add="+")
        self.widget.bind("<ButtonPress>", self._on_leave, add="+")

    def _on_enter(self, _e: Any = None) -> None:
        self._schedule()

    def _on_leave(self, _e: Any = None) -> None:
        self._cancel()
        self.hide()

    def _schedule(self) -> None:
        self._cancel()
        if self.text.strip():
            self._after_id = self.widget.after(self.delay_ms, self.show)

    def _cancel(self) -> None:
        if self._after_id:
            try:
                self.widget.after_cancel(self._after_id)
            except Exception:
                pass
            self._after_id = None

    def show(self) -> None:
        if not self.text.strip() or self._tip_window is not None:
            return

        try:
            x = self.widget.winfo_rootx() + 10
            y = self.widget.winfo_rooty() + self.widget.winfo_height() + 6
            screen_w = self.widget.winfo_screenwidth()
            screen_h = self.widget.winfo_screenheight()
        except Exception:
            return

        self._tip_window = tw = tk.Toplevel(self.widget)
        tw.wm_overrideredirect(True)
        tw.attributes("-topmost", True)

        frame = tk.Frame(tw, background=T.BORDER_STRONG, padx=1, pady=1)
        frame.pack(fill="both", expand=True)

        inner = tk.Frame(frame, background=T.OVERLAY, padx=8, pady=4)
        inner.pack(fill="both", expand=True)

        lbl = tk.Label(
            inner,
            text=self.text,
            background=T.OVERLAY,
            foreground=T.TEXT,
            font=(font(size=11).cget("family"), 10),
            justify="left",
            wraplength=320,
        )
        lbl.pack()

        tw.update_idletasks()
        w = tw.winfo_width()
        h = tw.winfo_height()

        if x + w > screen_w - 12:
            x = max(12, screen_w - w - 12)
        if y + h > screen_h - 20:
            y = max(12, self.widget.winfo_rooty() - h - 6)

        tw.wm_geometry(f"+{x}+{y}")

    def hide(self) -> None:
        if self._tip_window is not None:
            try:
                self._tip_window.destroy()
            except Exception:
                pass
            self._tip_window = None

    def update_text(self, text: str) -> None:
        self.text = text


# --------------------------------------------------------------------------- #
# Buttons & Cards
# --------------------------------------------------------------------------- #
class Button(ctk.CTkButton):
    """Button supporting primary, secondary, ghost, and danger variants with disabled tooltips."""

    def __init__(
        self,
        master: Any,
        text: str = "",
        variant: Literal["primary", "secondary", "ghost", "danger"] = "primary",
        icon_name: str | None = None,
        shortcut: str | None = None,
        tooltip: str | None = None,
        command: Callable[..., Any] | None = None,
        disabled_reason: str = "",
        width: int | None = None,
        height: int = 34,
        size: Literal["sm", "md", "lg"] | None = None,
        **kwargs: Any,
    ) -> None:
        if size == "sm":
            height = 28
            resolved_width = width if width is not None else 0
        elif size == "lg":
            height = 40
            resolved_width = max(width if width is not None else 0, 140)
        else:
            resolved_width = width if width is not None else 0
        self._variant = variant
        self._disabled_reason = disabled_reason
        self._tooltip: Tooltip | None = None

        fg, hover, text_col = self._get_variant_colors(variant)
        ctk_icon = icon(icon_name, size=16, color=text_col) if icon_name else None

        btn_text = f"{text} ({shortcut})" if shortcut else text
        btn_font = kwargs.pop("font", None) or font(size=12, weight="bold")

        super().__init__(
            master=master,
            text=btn_text,
            command=command,
            width=resolved_width,
            height=height,
            corner_radius=T.R_SM,
            font=btn_font,
            fg_color=fg,
            hover_color=hover,
            text_color=text_col,
            image=ctk_icon,
            compound="left",
            border_width=1 if variant == "secondary" else 0,
            border_color=T.BORDER if variant == "secondary" else T.SURFACE,
            **kwargs,
        )

        tt_text = tooltip or disabled_reason
        if tt_text:
            self._tooltip = Tooltip(self, tt_text)

    def _get_variant_colors(self, variant: str) -> tuple[str, str, str]:
        if variant == "primary":
            return (T.ACCENT, T.ACCENT_HOVER, "#FFFFFF")
        if variant == "secondary":
            return (T.RAISED, T.OVERLAY, T.TEXT)
        if variant == "ghost":
            return ("transparent", T.RAISED, T.TEXT_DIM)
        if variant == "danger":
            return (T.DANGER, "#FF6B70", "#FFFFFF")
        return (T.ACCENT, T.ACCENT_HOVER, "#FFFFFF")

    def set_disabled_reason(self, reason: str) -> None:
        self._disabled_reason = reason
        if reason:
            if self._tooltip:
                self._tooltip.update_text(reason)
            else:
                self._tooltip = Tooltip(self, reason)
        elif self._tooltip:
            self._tooltip.update_text("")


class IconButton(ctk.CTkButton):
    """Compact square icon button for toolbars and actions."""

    def __init__(
        self,
        master: Any,
        icon_name: str,
        command: Callable[..., Any] | None = None,
        size: int = 32,
        icon_size: int | None = None,
        tooltip: str = "",
        color: str = T.TEXT_DIM,
        hover_color: str = T.RAISED,
        **kwargs: Any,
    ) -> None:
        self._size = size
        self._icon_size = icon_size or max(10, size - 14)
        self._icon_color = color
        ctk_icon = icon(icon_name, size=self._icon_size, color=color)
        super().__init__(
            master=master,
            text="",
            image=ctk_icon,
            command=command,
            width=size,
            height=size,
            corner_radius=T.R_SM,
            fg_color="transparent",
            hover_color=hover_color,
            **kwargs,
        )
        if tooltip:
            Tooltip(self, tooltip)

    def set_icon(self, name: str, color: str | None = None) -> None:
        col = color or self._icon_color
        self.configure(image=icon(name, size=self._icon_size, color=col))

    def configure(self, require_redraw: bool = False, **kwargs: Any) -> Any:
        if "icon_name" in kwargs:
            name = kwargs.pop("icon_name")
            kwargs["image"] = icon(name, size=self._icon_size, color=self._icon_color)
        return super().configure(require_redraw=require_redraw, **kwargs)


class Card(ctk.CTkFrame):
    """Studio surface container with optional header and border."""

    def __init__(
        self,
        master: Any,
        title: str | None = None,
        subtitle: str | None = None,
        padding: int = 16,
        border: bool = True,
        corner_radius: int = T.R_MD,
        **kwargs: Any,
    ) -> None:
        self.padding = padding
        super().__init__(
            master=master,
            fg_color=T.SURFACE,
            corner_radius=corner_radius,
            border_width=1 if border else 0,
            border_color=T.BORDER if border else T.SURFACE,
            **kwargs,
        )
        if title:
            header = ctk.CTkFrame(self, fg_color="transparent")
            header.pack(fill="x", padx=16, pady=(14, 8))
            ctk.CTkLabel(
                header,
                text=title,
                font=font(size=14, weight="bold"),
                text_color=T.TEXT,
            ).pack(side="left")
            if subtitle:
                ctk.CTkLabel(
                    header,
                    text=subtitle,
                    font=font(size=12),
                    text_color=T.TEXT_DIM,
                ).pack(side="left", padx=(8, 0))


class Section(ctk.CTkFrame):
    """Collapsible section card with header toggle chevron."""

    def __init__(
        self,
        master: Any,
        title: str,
        expanded: bool = True,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            master=master,
            fg_color=T.SURFACE,
            corner_radius=T.R_MD,
            border_width=1,
            border_color=T.BORDER,
            **kwargs,
        )
        self._title = title
        self._expanded = expanded

        self._hdr = ctk.CTkFrame(self, fg_color="transparent", cursor="hand2")
        self._hdr.pack(fill="x", padx=14, pady=10)
        self._hdr.bind("<Button-1>", self._toggle)

        self._lbl_chevron = ctk.CTkLabel(
            self._hdr,
            text="",
            image=icon("chevron_down" if expanded else "chevron_right", size=14, color=T.TEXT_DIM),
            cursor="hand2",
        )
        self._lbl_chevron.pack(side="left", padx=(0, 8))
        self._lbl_chevron.bind("<Button-1>", self._toggle)

        self._lbl_title = ctk.CTkLabel(
            self._hdr,
            text=title,
            font=font(size=13, weight="bold"),
            text_color=T.TEXT,
            cursor="hand2",
        )
        self._lbl_title.pack(side="left")
        self._lbl_title.bind("<Button-1>", self._toggle)

        self.body = ctk.CTkFrame(self, fg_color="transparent")
        if self._expanded:
            self.body.pack(fill="both", expand=True, padx=14, pady=(0, 12))

    def _toggle(self, _e: Any = None) -> None:
        self._expanded = not self._expanded
        if self._expanded:
            self._lbl_chevron.configure(image=icon("chevron_down", size=14, color=T.TEXT_DIM))
            self.body.pack(fill="both", expand=True, padx=14, pady=(0, 12))
        else:
            self._lbl_chevron.configure(image=icon("chevron_right", size=14, color=T.TEXT_DIM))
            self.body.pack_forget()


class Chip(ctk.CTkFrame):
    """Badge pill indicator showing status or contextual hardware metadata."""

    def __init__(
        self,
        master: Any,
        text: str,
        kind: Literal["neutral", "ok", "warn", "danger", "accent"] = "neutral",
        icon_name: str | None = None,
        tooltip: str = "",
        **kwargs: Any,
    ) -> None:
        bg_col, text_col = self._colors_for_kind(kind)
        border_width = 1 if kind == "neutral" else 0
        border_col = T.BORDER_STRONG if kind == "neutral" else bg_col
        super().__init__(
            master=master,
            fg_color=bg_col,
            corner_radius=T.R_SM,
            border_width=border_width,
            border_color=border_col,
            height=26,
            **kwargs,
        )

        inner = ctk.CTkFrame(self, fg_color="transparent")
        inner.pack(padx=9, pady=4)

        if icon_name:
            ctk.CTkLabel(inner, text="", image=icon(icon_name, size=12, color=text_col), height=18).pack(side="left", padx=(0, 5))

        self.lbl = ctk.CTkLabel(inner, text=text, font=font(size=11, weight="bold"), text_color=text_col, height=18)
        self.lbl.pack(side="left")

        if tooltip:
            Tooltip(self, tooltip)
            Tooltip(self.lbl, tooltip)

    def _colors_for_kind(self, kind: str) -> tuple[str, str]:
        if kind == "ok":
            return ("#133327", T.OK)
        if kind == "warn":
            return ("#332712", T.WARN)
        if kind == "danger":
            return ("#381719", T.DANGER)
        if kind == "accent":
            return (T.ACCENT_SOFT, T.ACCENT_HOVER)
        return (T.RAISED, T.TEXT_DIM)

    def set_content(self, text: str, kind: Literal["neutral", "ok", "warn", "danger", "accent"] = "neutral") -> None:
        bg_col, text_col = self._colors_for_kind(kind)
        border_width = 1 if kind == "neutral" else 0
        border_col = T.BORDER_STRONG if kind == "neutral" else bg_col
        self.configure(fg_color=bg_col, border_width=border_width, border_color=border_col)
        self.lbl.configure(text=text, text_color=text_col)
