"""Feedback components, progress docks, badges, drawers, toasts, and modals."""
from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from typing import Any, Literal
import customtkinter as ctk

from vvc.gui.icons import apply_window_icon, icon
from vvc.gui.theme import T, font, score_color
from vvc.gui.widgets.base import Button, IconButton


# --------------------------------------------------------------------------- #
# ScoreBadge / ScoreRing
# --------------------------------------------------------------------------- #
class ScoreBadge(ctk.CTkFrame):
    """Compact numeric score pill badge with color tiering."""

    def __init__(self, master: Any, score: float = 0.0, size: int = 28, **kwargs: Any) -> None:
        col = score_color(score)
        super().__init__(
            master=master,
            fg_color=T.RAISED,
            border_width=1,
            border_color=col,
            corner_radius=T.R_SM,
            height=size,
            **kwargs,
        )
        self.pack_propagate(False)
        self.lbl = ctk.CTkLabel(
            self,
            text=f"{int(round(score))}",
            font=font(size=12, weight="bold", mono=True),
            text_color=col,
        )
        self.lbl.pack(expand=True, padx=6)

    def set_score(self, score: float) -> None:
        col = score_color(score)
        self.configure(border_color=col)
        self.lbl.configure(text=f"{int(round(score))}", text_color=col)


class ScoreBar(ctk.CTkFrame):
    """0-100 colored progress score bar."""

    def __init__(self, master: Any, label: str, **kwargs: Any) -> None:
        super().__init__(master, fg_color="transparent", **kwargs)
        top = ctk.CTkFrame(self, fg_color="transparent")
        top.pack(fill="x")
        ctk.CTkLabel(top, text=label, font=font(size=11, weight="bold"), text_color=T.TEXT_DIM).pack(side="left")
        self._num = ctk.CTkLabel(top, text="0", font=font(size=11, weight="bold", mono=True), text_color=T.TEXT)
        self._num.pack(side="right")

        self._bar = ctk.CTkProgressBar(
            self,
            height=8,
            corner_radius=4,
            fg_color=T.BORDER,
            progress_color=T.ACCENT,
        )
        self._bar.set(0.0)
        self._bar.pack(fill="x", pady=(2, 0))

    def set(self, value: float) -> None:
        val = max(0.0, min(100.0, float(value)))
        self._num.configure(text=f"{val:.0f}")
        frac = val / 100.0
        self._bar.set(frac)
        col = score_color(val)
        self._bar.configure(progress_color=col)


class ScoreRing(tk.Canvas):
    """Tkinter Canvas circular arc gauge displaying 0..100 viral score."""

    def __init__(self, master: Any, score: float = 0, size: int = 48, thickness: int = 4, **kwargs: Any) -> None:
        super().__init__(
            master=master,
            width=size,
            height=size,
            background=T.SURFACE,
            highlightthickness=0,
            borderwidth=0,
            **kwargs,
        )
        self._size = size
        self._score = score
        self._thickness = thickness
        self.bind("<Configure>", lambda _: self.draw())
        self.draw()

    def set_score(self, score: float) -> None:
        self._score = score
        self.draw()

    def draw(self) -> None:
        self.delete("all")
        s = self._size
        pad = self._thickness
        extent = (self._score / 100.0) * 359.9
        col = score_color(self._score)

        # Background track
        self.create_oval(pad, pad, s - pad, s - pad, outline=T.RAISED, width=self._thickness)
        # Value arc
        if extent > 0:
            self.create_arc(pad, pad, s - pad, s - pad, start=90, extent=-extent, outline=col, width=self._thickness, style="arc")
        # Center text
        self.create_text(
            s / 2,
            s / 2,
            text=str(int(round(self._score))),
            fill=col,
            font=(font(size=11, mono=True).cget("family"), int(s * 0.26), "bold"),
        )


# --------------------------------------------------------------------------- #
# ProgressDock & LogDrawer
# --------------------------------------------------------------------------- #
class ProgressDock(ctk.CTkFrame):
    """Bottom docked status bar presenting active job, stage, progress, ETA, and cancel action."""

    def __init__(
        self,
        master: Any,
        on_cancel: Callable[[], None] | None = None,
        on_toggle_log: Callable[[], None] | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            master=master,
            fg_color=T.SURFACE,
            corner_radius=0,
            border_width=1,
            border_color=T.BORDER,
            height=44,
            **kwargs,
        )
        self.pack_propagate(False)

        left = ctk.CTkFrame(self, fg_color="transparent")
        left.pack(side="left", padx=16, fill="y")

        self.lbl_task = ctk.CTkLabel(left, text="Idle", font=font(size=12, weight="bold"), text_color=T.TEXT)
        self.lbl_task.pack(side="left", pady=10)

        self.lbl_stage = ctk.CTkLabel(left, text="", font=font(size=11), text_color=T.TEXT_DIM)
        self.lbl_stage.pack(side="left", padx=(8, 0), pady=10)

        mid = ctk.CTkFrame(self, fg_color="transparent")
        mid.pack(side="left", fill="both", expand=True, padx=20)

        self.bar = ctk.CTkProgressBar(
            mid,
            height=6,
            corner_radius=3,
            fg_color=T.RAISED,
            progress_color=T.ACCENT,
        )
        self.bar.set(0.0)
        self.bar.place(relx=0.0, rely=0.5, relwidth=1.0, anchor="w")

        right = ctk.CTkFrame(self, fg_color="transparent")
        right.pack(side="right", padx=16, fill="y")

        self.lbl_eta = ctk.CTkLabel(right, text="", font=font(size=11, mono=True), text_color=T.TEXT_DIM)
        self.lbl_eta.pack(side="left", padx=(0, 12), pady=10)

        self.btn_cancel = Button(
            right,
            text="Cancel",
            variant="ghost",
            command=on_cancel,
            width=64,
            height=28,
        )
        self.btn_cancel.pack(side="left", padx=(0, 8), pady=8)
        self.btn_cancel.configure(state="disabled")

        self.btn_log = IconButton(
            right,
            icon_name="chevron_down",
            command=on_toggle_log,
            size=28,
            tooltip="Activity Log",
        )
        self.btn_log.pack(side="left", pady=8)

    def set_progress(self, task: str, stage: str, frac: float, eta_s: float | None = None) -> None:
        self.lbl_task.configure(text=task)
        self.lbl_stage.configure(text=f"· {stage}" if stage else "")
        self.bar.set(max(0.0, min(1.0, frac)))

        if eta_s is not None and eta_s > 0:
            m, s = divmod(int(round(eta_s)), 60)
            self.lbl_eta.configure(text=f"ETA: {m:02d}:{s:02d}")
        else:
            self.lbl_eta.configure(text=f"{int(round(frac * 100))}%" if frac > 0 else "")

        self.btn_cancel.configure(state="normal" if frac < 1.0 and task != "Idle" else "disabled")

    def reset(self, message: str = "Idle") -> None:
        self.lbl_task.configure(text=message)
        self.lbl_stage.configure(text="")
        self.lbl_eta.configure(text="")
        self.bar.set(0.0)
        self.btn_cancel.configure(state="disabled")


class LogDrawer(ctk.CTkFrame):
    """Collapsible studio console drawer with level coloring, copy button, and 2,000 line cap."""

    def __init__(self, master: Any, height: int = 180, **kwargs: Any) -> None:
        super().__init__(
            master=master,
            fg_color=T.BG,
            corner_radius=0,
            border_width=1,
            border_color=T.BORDER,
            height=height,
            **kwargs,
        )
        self.pack_propagate(False)

        top = ctk.CTkFrame(self, fg_color=T.SURFACE, height=32)
        top.pack(fill="x")

        ctk.CTkLabel(top, text="Activity Log", font=font(size=11, weight="bold"), text_color=T.TEXT_DIM).pack(side="left", padx=12, pady=6)

        Button(top, text="Copy", variant="ghost", command=self.copy_all, width=64, height=22).pack(side="right", padx=8, pady=4)
        Button(top, text="Clear", variant="ghost", command=self.clear, width=56, height=22).pack(side="right", padx=(0, 4), pady=4)

        self._text = tk.Text(
            self,
            bg=T.BG,
            fg=T.TEXT,
            insertbackground=T.TEXT,
            selectbackground=T.OVERLAY,
            relief="flat",
            borderwidth=0,
            font=(font(size=11, mono=True).cget("family"), 10),
            padx=10,
            pady=8,
            wrap="char",
        )
        self._text.pack(fill="both", expand=True)

        self._text.tag_config("info", foreground=T.TEXT)
        self._text.tag_config("warning", foreground=T.WARN)
        self._text.tag_config("error", foreground=T.DANGER)
        self._text.tag_config("faint", foreground=T.TEXT_FAINT)
        self._line_count = 0

    def append(self, line: str, level: str = "info") -> None:
        self._text.configure(state="normal")
        tag = level.lower() if level.lower() in ("info", "warning", "error") else "info"
        self._text.insert("end", line + "\n", tag)
        self._line_count += 1

        if self._line_count > 2000:
            self._text.delete("1.0", "2.0")
            self._line_count -= 1

        self._text.see("end")
        self._text.configure(state="disabled")

    def clear(self) -> None:
        self._text.configure(state="normal")
        self._text.delete("1.0", "end")
        self._text.configure(state="disabled")
        self._line_count = 0

    def copy_all(self) -> None:
        txt = self._text.get("1.0", "end-1c")
        self.clipboard_clear()
        self.clipboard_append(txt)


# --------------------------------------------------------------------------- #
# Toasts & Modals
# --------------------------------------------------------------------------- #
class Toast(ctk.CTkFrame):
    """Non-blocking notification banner with auto-dismiss."""

    def __init__(
        self,
        master: Any,
        message: str,
        kind: Literal["ok", "warn", "error", "info"] = "info",
        on_close: Callable[[], None] | None = None,
        duration_ms: int = 4000,
        **kwargs: Any,
    ) -> None:
        col = {"ok": T.OK, "warn": T.WARN, "error": T.DANGER, "info": T.INFO}.get(kind, T.INFO)
        icon_name = {"ok": "check", "warn": "warning", "error": "cross", "info": "info"}.get(kind, "info")

        super().__init__(
            master=master,
            fg_color=T.OVERLAY,
            corner_radius=T.R_MD,
            border_width=1,
            border_color=col,
            **kwargs,
        )
        self._on_close = on_close

        ctk.CTkLabel(self, text="", image=icon(icon_name, size=16, color=col)).pack(side="left", padx=(12, 8), pady=10)
        ctk.CTkLabel(self, text=message, font=font(size=12), text_color=T.TEXT, wraplength=280, justify="left").pack(side="left", padx=(0, 10), pady=10)
        IconButton(self, "cross", command=self.dismiss, size=24, color=T.TEXT_DIM).pack(side="right", padx=(0, 8), pady=8)

        self.after(duration_ms, self.dismiss)

    def dismiss(self) -> None:
        if self._on_close:
            self._on_close()
        self.destroy()


class ToastManager:
    """Manages stacked notification toasts anchored in bottom-right."""

    def __init__(self, root: tk.Misc) -> None:
        self.root = root
        self._container: tk.Frame | None = None

    def _ensure_container(self) -> tk.Frame:
        if self._container is None or not self._container.winfo_exists():
            self._container = tk.Frame(self.root, bg=T.BG)
            self._container.place(relx=1.0, rely=1.0, anchor="se", x=-20, y=-60)
        return self._container

    def show(self, message: str, kind: Literal["ok", "warn", "error", "info"] = "info") -> None:
        c = self._ensure_container()
        toast = Toast(c, message=message, kind=kind)
        toast.pack(anchor="e", pady=4)


class EmptyState(ctk.CTkFrame):
    """Friendly empty workspace hero with emblem/icon, title, description, and primary action."""

    def __init__(
        self,
        master: Any,
        icon_name: str,
        title: str,
        message: str = "",
        action_text: str = "",
        action_command: Callable[[], None] | None = None,
        description: str = "",
        action_cmd: Callable[[], None] | None = None,
        image: ctk.CTkImage | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(master=master, fg_color="transparent", **kwargs)

        center = ctk.CTkFrame(self, fg_color="transparent")
        center.pack(expand=True, padx=28, pady=28)

        desc_text = message or description
        cmd = action_command or action_cmd

        hero_img = image if image is not None else icon(icon_name, size=48, color=T.TEXT_DIM)
        ctk.CTkLabel(center, text="", image=hero_img).pack(pady=(0, 14))
        ctk.CTkLabel(center, text=title, font=font(size=17, weight="bold"), text_color=T.TEXT).pack(pady=(0, 6))
        if desc_text:
            ctk.CTkLabel(
                center,
                text=desc_text,
                font=font(size=12),
                text_color=T.TEXT_DIM,
                wraplength=420,
                justify="center",
            ).pack(pady=(0, 18))

        if action_text and cmd:
            Button(center, text=action_text, variant="primary", command=cmd, width=170, height=38).pack()


class Dialog(ctk.CTkToplevel):
    """Themed modal dialog used strictly for destructive confirms, info, and fatal errors."""

    def __init__(
        self,
        parent: Any,
        title: str,
        message: str,
        kind: Literal["info", "error", "confirm"] = "info",
        ok_label: str = "OK",
        cancel_label: str = "Cancel",
    ) -> None:
        super().__init__(parent)
        self.title(title)
        self.configure(fg_color=T.SURFACE)
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()
        apply_window_icon(self)
        self.after(250, lambda: apply_window_icon(self))

        self.result = False

        card = ctk.CTkFrame(self, fg_color=T.SURFACE, corner_radius=T.R_MD, border_width=1, border_color=T.BORDER)
        card.pack(fill="both", expand=True, padx=16, pady=16)

        col = T.DANGER if kind == "error" else T.ACCENT
        icon_name = "warning" if kind == "error" else ("info" if kind == "info" else "gear")

        hdr = ctk.CTkFrame(card, fg_color="transparent")
        hdr.pack(fill="x", padx=16, pady=(16, 8))
        ctk.CTkLabel(hdr, text="", image=icon(icon_name, size=22, color=col)).pack(side="left", padx=(0, 10))
        ctk.CTkLabel(hdr, text=title, font=font(size=15, weight="bold"), text_color=T.TEXT).pack(side="left")

        lines = message.splitlines()
        if len(lines) > 10 or len(message) > 480:
            box = ctk.CTkTextbox(
                card,
                width=480,
                height=260,
                fg_color=T.BG,
                text_color=T.TEXT_DIM,
                border_width=1,
                border_color=T.BORDER,
                font=font(size=11, mono=True),
                wrap="word",
            )
            box.pack(fill="both", expand=True, padx=16, pady=(0, 16))
            box.insert("1.0", message)
            box.configure(state="disabled")
        else:
            ctk.CTkLabel(
                card,
                text=message,
                font=font(size=12),
                text_color=T.TEXT_DIM,
                wraplength=400,
                justify="left",
                anchor="w",
            ).pack(fill="x", padx=16, pady=(0, 16))

        actions = ctk.CTkFrame(card, fg_color="transparent")
        actions.pack(fill="x", padx=16, pady=(0, 16))

        if kind == "confirm":
            Button(actions, text=cancel_label, variant="secondary", command=self._cancel, width=90, height=32).pack(side="right", padx=(8, 0))
            Button(actions, text=ok_label, variant="danger" if "delete" in title.lower() or "cancel" in title.lower() else "primary", command=self._ok, width=90, height=32).pack(side="right")
        else:
            Button(actions, text=ok_label, variant="primary", command=self._ok, width=90, height=32).pack(side="right")

        self.update_idletasks()
        try:
            px = parent.winfo_rootx() + (parent.winfo_width() - self.winfo_width()) // 2
            py = parent.winfo_rooty() + (parent.winfo_height() - self.winfo_height()) // 2
            self.geometry(f"+{max(10, px)}+{max(10, py)}")
        except Exception:
            pass

        self.wait_window(self)

    def _ok(self) -> None:
        self.result = True
        self.destroy()

    def _cancel(self) -> None:
        self.result = False
        self.destroy()

    @classmethod
    def show_info(cls, parent: Any, title: str, message: str) -> None:
        cls(parent, title, message, kind="info")

    @classmethod
    def show_error(cls, parent: Any, title: str, message: str) -> None:
        cls(parent, title, message, kind="error")

    @classmethod
    def confirm(cls, parent: Any, title: str, message: str, ok_label: str = "Confirm") -> bool:
        dlg = cls(parent, title, message, kind="confirm", ok_label=ok_label)
        return dlg.result

    @classmethod
    def ask_yes_no(cls, parent: Any, title: str, message: str) -> bool:
        return cls.confirm(parent, title, message, ok_label="Yes")
