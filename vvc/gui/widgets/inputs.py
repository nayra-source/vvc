"""Form controls, inputs, steppers, and segmented selectors for the studio design system."""
from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from pathlib import Path
from tkinter import filedialog
from typing import Any
import customtkinter as ctk

from vvc.gui.theme import T, font
from vvc.gui.widgets.base import Button, IconButton, Tooltip


class SegmentedControl(ctk.CTkFrame):
    """Crisp, animation-free segmented tab/mode selector matching studio tokens."""

    def __init__(
        self,
        master: Any,
        values: list[str],
        current: str | None = None,
        command: Callable[[str], None] | None = None,
        height: int = 32,
        button_font: Any = None,
        **kwargs: Any,
    ) -> None:
        kwargs_font = kwargs.pop("font", None)
        super().__init__(
            master=master,
            fg_color=T.BG,
            corner_radius=T.R_SM,
            border_width=1,
            border_color=T.BORDER,
            height=height,
            **kwargs,
        )
        self._values = list(values)
        self._command = command
        self._current: str = current if current and current in values else (values[0] if values else "")
        self._buttons: dict[str, ctk.CTkButton] = {}
        use_font = button_font or kwargs_font or font(size=12, weight="normal")

        for val in values:
            btn = ctk.CTkButton(
                self,
                text=val,
                command=lambda v=val: self.set(v, trigger_callback=True),
                height=height - 6,
                corner_radius=T.R_SM - 2,
                font=use_font,
                fg_color="transparent",
                hover_color=T.RAISED,
                text_color=T.TEXT_DIM,
            )
            btn.pack(side="left", padx=3, pady=3, expand=True, fill="both")
            self._buttons[val] = btn

        self._refresh()

    def get(self) -> str:
        return self._current

    def set(self, val: str, trigger_callback: bool = False, notify: bool = False) -> None:
        if val in self._buttons:
            self._current = val
            self._refresh()
            if (trigger_callback or notify) and self._command:
                self._command(val)

    def set_enabled(self, enabled: bool) -> None:
        for btn in self._buttons.values():
            btn.configure(state="normal" if enabled else "disabled")

    def _refresh(self) -> None:
        for val, btn in self._buttons.items():
            if val == self._current:
                btn.configure(
                    fg_color=T.RAISED,
                    text_color=T.TEXT,
                    font=font(size=12, weight="bold"),
                )
            else:
                btn.configure(
                    fg_color="transparent",
                    text_color=T.TEXT_DIM,
                    font=font(size=12, weight="normal"),
                )


class Toggle(ctk.CTkFrame):
    """Toggle switch row with label, helper text, and disabled-reason line."""

    def __init__(
        self,
        master: Any,
        label: str,
        helper: str = "",
        checked: bool = False,
        variable: tk.BooleanVar | None = None,
        command: Callable[[bool], None] | None = None,
        disabled_reason: str = "",
        **kwargs: Any,
    ) -> None:
        super().__init__(master=master, fg_color="transparent", **kwargs)
        self._var = variable if variable is not None else tk.BooleanVar(value=checked)
        self._command = command
        self._disabled_reason = disabled_reason

        self.grid_columnconfigure(0, weight=1)

        left = ctk.CTkFrame(self, fg_color="transparent")
        left.grid(row=0, column=0, sticky="ew", pady=4)

        self.lbl_title = ctk.CTkLabel(left, text=label, font=font(size=13, weight="bold"), text_color=T.TEXT, anchor="w")
        self.lbl_title.pack(anchor="w")

        if helper:
            self.lbl_help = ctk.CTkLabel(
                left,
                text=helper,
                font=font(size=11),
                text_color=T.TEXT_DIM,
                wraplength=340,
                justify="left",
                anchor="w",
            )
            self.lbl_help.pack(anchor="w", pady=(1, 0))

        self.lbl_reason = ctk.CTkLabel(
            left,
            text=disabled_reason,
            font=font(size=11),
            text_color=T.WARN,
            wraplength=340,
            justify="left",
            anchor="w",
        )
        if disabled_reason:
            self.lbl_reason.pack(anchor="w", pady=(1, 0))

        self.switch = ctk.CTkSwitch(
            self,
            text="",
            variable=self._var,
            command=self._on_toggled,
            width=46,
            height=24,
            switch_width=42,
            switch_height=22,
            progress_color=T.ACCENT,
            fg_color=T.RAISED,
            button_color="#FFFFFF",
            button_hover_color=T.TEXT_DIM,
        )
        self.switch.grid(row=0, column=1, sticky="e", padx=(12, 0), pady=4)

        if disabled_reason:
            Tooltip(self.switch, disabled_reason)

    def _on_toggled(self) -> None:
        if self._command:
            self._command(self._var.get())

    def get(self) -> bool:
        return self._var.get()

    def set(self, val: bool) -> None:
        self._var.set(val)

    def set_enabled(self, enabled: bool, reason: str = "") -> None:
        self.switch.configure(state="normal" if enabled else "disabled")
        if not enabled and reason:
            self.lbl_reason.configure(text=reason)
            self.lbl_reason.pack(anchor="w", pady=(1, 0))
        else:
            self.lbl_reason.pack_forget()


class LabeledField(ctk.CTkFrame):
    """Input row with label, entry field, optional unit suffix, and inline error text."""

    def __init__(
        self,
        master: Any,
        label: str,
        value: str = "",
        variable: tk.StringVar | None = None,
        unit: str = "",
        placeholder: str = "",
        error_text: str = "",
        width: int = 200,
        **kwargs: Any,
    ) -> None:
        super().__init__(master=master, fg_color="transparent", **kwargs)
        self._var = variable if variable is not None else tk.StringVar(value=value)

        self.lbl_title = ctk.CTkLabel(self, text=label, font=font(size=12, weight="bold"), text_color=T.TEXT_DIM)
        self.lbl_title.pack(anchor="w", pady=(0, 3))

        input_row = ctk.CTkFrame(self, fg_color="transparent")
        input_row.pack(fill="x")

        self.entry = ctk.CTkEntry(
            input_row,
            textvariable=self._var,
            placeholder_text=placeholder,
            width=width,
            height=32,
            corner_radius=T.R_SM,
            font=font(size=12),
            fg_color=T.BG,
            border_color=T.BORDER,
            text_color=T.TEXT,
        )
        self.entry.pack(side="left")

        if unit:
            ctk.CTkLabel(input_row, text=unit, font=font(size=12), text_color=T.TEXT_DIM).pack(side="left", padx=(8, 0))

        self.lbl_err = ctk.CTkLabel(self, text=error_text, font=font(size=11), text_color=T.DANGER)
        if error_text:
            self.lbl_err.pack(anchor="w", pady=(2, 0))

    def get_value(self) -> str:
        return self._var.get()

    def set_value(self, val: str) -> None:
        self._var.set(val)

    def set_error(self, err: str | None) -> None:
        msg = err or ""
        self.lbl_err.configure(text=msg)
        if msg:
            self.entry.configure(border_color=T.DANGER)
            self.lbl_err.pack(anchor="w", pady=(2, 0))
        else:
            self.entry.configure(border_color=T.BORDER)
            self.lbl_err.pack_forget()


class Stepper(ctk.CTkFrame):
    """Integer number field with decrement (-) and increment (+) buttons."""

    def __init__(
        self,
        master: Any,
        value: int = 1,
        min_val: int = 0,
        max_val: int = 100,
        step: int = 1,
        command: Callable[[int], None] | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            master=master,
            fg_color=T.BG,
            corner_radius=T.R_SM,
            border_width=1,
            border_color=T.BORDER,
            **kwargs,
        )
        self._val = value
        self._min = min_val
        self._max = max_val
        self._step = step
        self._command = command

        IconButton(self, "minus", command=self._dec, size=28, color=T.TEXT_DIM).pack(side="left", padx=2, pady=2)

        self._lbl = ctk.CTkLabel(self, text=str(value), width=36, font=font(size=12, mono=True), text_color=T.TEXT)
        self._lbl.pack(side="left", padx=4)

        IconButton(self, "plus", command=self._inc, size=28, color=T.TEXT_DIM).pack(side="left", padx=2, pady=2)

    def _dec(self) -> None:
        new_v = max(self._min, self._val - self._step)
        self.set(new_v, trigger=True)

    def _inc(self) -> None:
        new_v = min(self._max, self._val + self._step)
        self.set(new_v, trigger=True)

    def get(self) -> int:
        return self._val

    def set(self, val: int, trigger: bool = False) -> None:
        self._val = max(self._min, min(self._max, val))
        self._lbl.configure(text=str(self._val))
        if trigger and self._command:
            self._command(self._val)


class Slider(ctk.CTkFrame):
    """Slider row with label, value read-out badge, and step/range binding."""

    def __init__(
        self,
        master: Any,
        label: str,
        from_: float,
        to: float,
        value: float = 0.0,
        steps: int | None = None,
        unit: str = "",
        fmt: str = "{:.0f}",
        command: Callable[[float], None] | None = None,
        default: float | None = None,
        on_change: Callable[[float], None] | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(master=master, fg_color="transparent", **kwargs)
        self._fmt = fmt
        self._unit = unit
        self._command = command or on_change
        init_val = default if default is not None else value

        hdr = ctk.CTkFrame(self, fg_color="transparent")
        hdr.pack(fill="x", pady=(0, 4))

        ctk.CTkLabel(hdr, text=label, font=font(size=12, weight="bold"), text_color=T.TEXT_DIM).pack(side="left")

        val_text = f"{self._fmt.format(init_val)}{self._unit}".strip()
        self.lbl_val = ctk.CTkLabel(hdr, text=val_text, font=font(size=12, mono=True), text_color=T.TEXT)
        self.lbl_val.pack(side="right")

        self.slider = ctk.CTkSlider(
            self,
            from_=int(round(from_)),
            to=int(round(to)),
            number_of_steps=steps,
            command=self._on_slide,
            fg_color=T.RAISED,
            progress_color=T.ACCENT,
            button_color=T.ACCENT,
            button_hover_color=T.ACCENT_HOVER,
            height=16,
        )
        self.slider.set(init_val)
        self.slider.pack(fill="x")

    def _on_slide(self, val: float) -> None:
        val_text = f"{self._fmt.format(val)}{self._unit}".strip()
        self.lbl_val.configure(text=val_text)
        if self._command:
            self._command(val)

    def get(self) -> float:
        return float(self.slider.get())

    def set(self, val: float) -> None:
        self.slider.set(val)
        val_text = f"{self._fmt.format(val)}{self._unit}".strip()
        self.lbl_val.configure(text=val_text)


class FolderPicker(ctk.CTkFrame):
    """Folder selection row with path entry, browse button, and validation."""

    def __init__(
        self,
        master: Any,
        label: str = "Folder",
        initial_path: Path | None = None,
        on_change: Callable[[Path], None] | None = None,
        placeholder: str = "Select directory...",
        **kwargs: Any,
    ) -> None:
        super().__init__(master=master, fg_color="transparent", **kwargs)
        self._on_change = on_change
        self._path: Path | None = initial_path

        if label:
            ctk.CTkLabel(self, text=label, font=font(size=12, weight="bold"), text_color=T.TEXT_DIM).pack(anchor="w", pady=(0, 4))

        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(fill="x")

        self._entry_var = tk.StringVar(value=str(initial_path) if initial_path else "")
        self.entry = ctk.CTkEntry(
            row,
            textvariable=self._entry_var,
            placeholder_text=placeholder,
            height=34,
            corner_radius=T.R_SM,
            font=font(size=12),
            fg_color=T.BG,
            border_color=T.BORDER,
            text_color=T.TEXT,
        )
        self.entry.pack(side="left", fill="x", expand=True, padx=(0, 8))

        Button(row, text="Browse...", variant="secondary", icon_name="folder", command=self._browse, width=95, height=34).pack(side="right")

    def _browse(self) -> None:
        d = filedialog.askdirectory(initialdir=str(self._path) if self._path else None)
        if d:
            p = Path(d)
            self.set(p)

    def set(self, path: Path | None) -> None:
        self._path = path
        val = str(path) if path else ""
        self._entry_var.set(val)
        if path and self._on_change:
            self._on_change(path)

    def get_path(self) -> Path | None:
        txt = self._entry_var.get().strip()
        return Path(txt) if txt else None
