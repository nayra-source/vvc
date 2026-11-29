from __future__ import annotations

from tkinter import colorchooser, filedialog
from pathlib import Path
from typing import Any
import customtkinter as ctk

from vvc.config import FORMATS
from vvc.core.events import (
    DoneEvent,
    ErrorEvent,
    Event,
    ItemEvent,
    ProgressEvent,
)
from vvc.core.pipeline import make_export_task
from vvc.gui.controllers import ExportController
from vvc.gui.state import AppState
from vvc.gui.theme import T, font
from vvc.gui.widgets import (
    Button,
    Card,
    Chip,
    Dialog,
    IconButton,
    PanelHost,
    SegmentedControl,
    Toggle,
)
from vvc.media.export import build_output_path
from vvc.media.preview import grab_pil
from vvc.media.reframe import final_size, preview_filter
from vvc.models import ExportResult, ScoredClip
from vvc.platform_utils import open_path

_FORMAT_DESCRIPTIONS: dict[str, str] = {
    ".mp4": "Best compatibility across social platforms, phones, and browsers.",
    ".mov": "Ideal for Apple devices and desktop video editors.",
    ".mkv": "Flexible container well suited for archiving.",
    ".avi": "Legacy format for older media players.",
    ".webm": "Open web format (exports more slowly).",
}


class ExportPanel(ctk.CTkFrame):
    """Studio export workspace with two-column layout, live rendered preview, framing cards, and queue."""

    def __init__(self, master: Any, state: AppState, host: PanelHost) -> None:
        super().__init__(master, fg_color="transparent")
        self._state = state
        self._host = host
        self._controller = ExportController(state=state, on_change=self._on_settings_mutated)

        # Selected clip index for previewing (0-indexed into approved clips or all clips)
        self._preview_clip_idx: int = 0
        self._debounce_preview_id: str | None = None

        # Queue tracking
        self._queue_rows: dict[str, dict[str, Any]] = {}

        self._build_ui()
        self.refresh()

    def _on_settings_mutated(self) -> None:
        self._host.save_settings()
        self._update_template_preview()
        self._schedule_preview_update()

    def _build_ui(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self._scroll = ctk.CTkScrollableFrame(self, fg_color="transparent")
        self._scroll.grid(row=0, column=0, sticky="nsew", padx=0, pady=0)
        self._scroll.grid_columnconfigure(0, weight=6, uniform="exp_cols")
        self._scroll.grid_columnconfigure(1, weight=5, uniform="exp_cols")

        # =====================================================================
        # LEFT COLUMN: Settings & Destination (ExportController)
        # =====================================================================
        left_col = ctk.CTkFrame(self._scroll, fg_color="transparent")
        left_col.grid(row=0, column=0, sticky="nsew", padx=(16, 8), pady=16)

        # ---------------------------------------------------- Card 1: Destination
        card_dest = Card(left_col, padding=16)
        card_dest.pack(fill="x", pady=(0, 12))

        ctk.CTkLabel(card_dest, text="Output Folder", font=font(size=14, weight="bold"), text_color=T.TEXT).pack(
            anchor="w", pady=(0, 6)
        )

        row_dest = ctk.CTkFrame(card_dest, fg_color="transparent")
        row_dest.pack(fill="x", pady=(0, 10))

        curr_out = str(self._state.output_dir()) if self._state.output_dir() else ""
        self._entry_dest = ctk.CTkEntry(
            row_dest,
            placeholder_text="Choose output folder...",
            height=34,
            font=font(size=12),
            fg_color=T.BG,
            border_color=T.BORDER,
            text_color=T.TEXT,
        )
        self._entry_dest.pack(side="left", fill="x", expand=True, padx=(0, 8))
        if curr_out:
            self._entry_dest.insert(0, curr_out)

        Button(
            row_dest,
            text="Browse...",
            variant="secondary",
            command=self._on_browse_dest,
            size="sm",
        ).pack(side="left", padx=(0, 6))

        Button(
            row_dest,
            text="Open",
            variant="ghost",
            command=self._open_export_dir,
            size="sm",
        ).pack(side="left")

        # File Naming Template & Example stacked cleanly
        row_tmpl = ctk.CTkFrame(card_dest, fg_color="transparent")
        row_tmpl.pack(fill="x", pady=(2, 0))

        ctk.CTkLabel(row_tmpl, text="File Naming:", font=font(size=11, weight="bold"), text_color=T.TEXT_DIM).pack(
            side="left", padx=(0, 8)
        )
        self._entry_tmpl = ctk.CTkEntry(
            row_tmpl,
            height=30,
            font=font(size=11, mono=True),
            fg_color=T.BG,
            border_color=T.BORDER,
            text_color=T.TEXT,
        )
        self._entry_tmpl.insert(0, self._controller.settings.name_template)
        self._entry_tmpl.pack(side="left", fill="x", expand=True)
        self._entry_tmpl.bind("<FocusOut>", self._on_tmpl_focus_out)

        self._lbl_tmpl_example = ctk.CTkLabel(
            card_dest,
            text="Preview: clip_01.mp4",
            font=font(size=11),
            text_color=T.TEXT_FAINT,
            anchor="w",
        )
        self._lbl_tmpl_example.pack(fill="x", pady=(4, 0))

        # ---------------------------------------------------- Card 2: Format & Quality
        card_fmt = Card(left_col, padding=16)
        card_fmt.pack(fill="x", pady=(0, 12))

        ctk.CTkLabel(card_fmt, text="Format & Quality", font=font(size=14, weight="bold"), text_color=T.TEXT).pack(
            anchor="w", pady=(0, 8)
        )

        row_fmt_chips = ctk.CTkFrame(card_fmt, fg_color="transparent")
        row_fmt_chips.pack(fill="x", pady=(0, 6))

        ext_list = [k.upper().lstrip(".") for k in FORMATS.keys()]
        curr_ext = self._controller.settings.ext.upper().lstrip(".")
        self._seg_format = SegmentedControl(
            row_fmt_chips,
            values=ext_list,
            current=curr_ext if curr_ext in ext_list else "MP4",
            command=self._on_format_changed,
            height=30,
        )
        self._seg_format.pack(side="left", fill="x", expand=True)

        self._lbl_fmt_desc = ctk.CTkLabel(
            card_fmt,
            text=_FORMAT_DESCRIPTIONS.get(self._controller.settings.ext, ""),
            font=font(size=11),
            text_color=T.TEXT_DIM,
            anchor="w",
            wraplength=400,
            justify="left",
        )
        self._lbl_fmt_desc.pack(fill="x", pady=(0, 10))

        # Quality Preset (Stacked for clean alignment)
        ctk.CTkLabel(card_fmt, text="Quality", font=font(size=11, weight="bold"), text_color=T.TEXT_DIM).pack(
            anchor="w", pady=(0, 4)
        )
        qual_names = ["Balanced", "High", "Maximum"]
        curr_qual_idx = max(0, min(2, int(self._controller.settings.quality)))
        self._seg_qual = SegmentedControl(
            card_fmt,
            values=qual_names,
            current=qual_names[curr_qual_idx],
            command=self._on_quality_changed,
            height=30,
        )
        self._seg_qual.pack(fill="x", pady=(0, 10))

        # Trim Mode (Stacked for full-width fit)
        ctk.CTkLabel(card_fmt, text="Export Mode", font=font(size=11, weight="bold"), text_color=T.TEXT_DIM).pack(
            anchor="w", pady=(0, 4)
        )
        self._seg_mode = SegmentedControl(
            card_fmt,
            values=["Precise (Re-encode)", "Fast Copy (Keyframes)"],
            current="Fast Copy (Keyframes)" if self._controller.settings.fast_copy else "Precise (Re-encode)",
            command=self._on_mode_changed,
            height=30,
        )
        self._seg_mode.pack(fill="x", pady=(0, 6))

        self._lbl_fast_copy_warning = ctk.CTkLabel(
            card_fmt,
            text="Fast Copy skips re-rendering. Custom aspect ratios and captions require Precise mode.",
            font=font(size=11),
            text_color=T.WARN,
            wraplength=380,
            justify="left",
        )

        # Hardware Encoder Acceleration Toggle
        self._toggle_hw = Toggle(
            card_fmt,
            label="Hardware Acceleration",
            helper="Use your GPU for faster video exports when available.",
            checked=self._controller.settings.use_hw_encoder,
            command=self._on_hw_toggled,
        )
        self._toggle_hw.pack(fill="x", pady=(6, 0))

        # ---------------------------------------------------- Card 3: Framing & Aspect Ratio
        card_frame = Card(left_col, padding=16)
        card_frame.pack(fill="x", pady=(0, 12))

        ctk.CTkLabel(card_frame, text="Framing & Aspect Ratio", font=font(size=14, weight="bold"), text_color=T.TEXT).pack(
            anchor="w", pady=(0, 8)
        )

        # Aspect preset buttons in uniform 5-column grid
        row_asp_cards = ctk.CTkFrame(card_frame, fg_color="transparent")
        row_asp_cards.pack(fill="x", pady=(0, 10))

        self._aspect_btns: dict[str, Button] = {}
        aspects = [
            ("Original", "Original", "Preserve source"),
            ("9:16 Vertical", "9:16", "TikTok/Reels"),
            ("4:5 Vertical", "4:5", "IG Feed"),
            ("1:1 Square", "1:1", "Square"),
            ("16:9 Landscape", "16:9", "YouTube"),
        ]
        for idx, (key, lbl, _hint) in enumerate(aspects):
            row_asp_cards.grid_columnconfigure(idx, weight=1, uniform="aspect_btns")
            btn = Button(
                row_asp_cards,
                text=lbl,
                variant="primary" if self._controller.settings.aspect == key else "secondary",
                size="sm",
                command=lambda k=key: self._on_aspect_clicked(k),
            )
            btn.grid(row=0, column=idx, sticky="ew", padx=(0 if idx == 0 else 3, 0 if idx == len(aspects) - 1 else 3))
            self._aspect_btns[key] = btn

        # Fit Mode (Stacked full-width)
        ctk.CTkLabel(card_frame, text="Fit Mode", font=font(size=11, weight="bold"), text_color=T.TEXT_DIM).pack(
            anchor="w", pady=(0, 4)
        )
        fit_modes = list(self._controller.fit_modes())
        self._seg_fit = SegmentedControl(
            card_frame,
            values=fit_modes,
            current=self._controller.settings.fit,
            command=self._on_fit_changed,
            height=30,
        )
        self._seg_fit.pack(fill="x", pady=(0, 10))

        # Output Resolution Chips (Stacked full-width)
        ctk.CTkLabel(card_frame, text="Resolution", font=font(size=11, weight="bold"), text_color=T.TEXT_DIM).pack(
            anchor="w", pady=(0, 4)
        )
        res_presets = self._controller.resolution_presets()
        res_labels = [p[0] for p in res_presets]
        curr_h = self._controller.settings.output_height
        matching_lbl = next((p[0] for p in res_presets if p[1] == curr_h), "Native")

        self._seg_res = SegmentedControl(
            card_frame,
            values=res_labels,
            current=matching_lbl,
            command=self._on_res_changed,
            height=30,
        )
        self._seg_res.pack(fill="x", pady=(0, 10))

        # Smart Face Tracking Toggle
        can_face = self._controller.can_enable_face_aware()
        face_reason = "" if can_face else "Available only for Crop to fill on vertical/square aspects."
        self._toggle_face = Toggle(
            card_frame,
            label="Smart Face Tracking",
            helper="Automatically keeps the speaker centered in vertical and square crops.",
            checked=self._controller.settings.face_aware,
            disabled_reason=face_reason,
            command=self._on_face_aware_toggled,
        )
        self._toggle_face.pack(fill="x", pady=(4, 0))
        self._toggle_face.set_enabled(can_face, reason=face_reason)

        # ---------------------------------------------------- Card 4: Captions
        card_captions = Card(left_col, padding=16)
        card_captions.pack(fill="x", pady=(0, 16))

        ctk.CTkLabel(card_captions, text="Captions", font=font(size=14, weight="bold"), text_color=T.TEXT).pack(
            anchor="w", pady=(0, 6)
        )

        has_sub_filter = self._state.hw.has_subtitles_filter if self._state.hw else True
        sub_reason = "" if has_sub_filter else "Captions require an FFmpeg build with subtitle support."

        self._toggle_captions = Toggle(
            card_captions,
            label="Burn Animated Captions",
            helper="Adds synchronized word-by-word captions directly onto exported clips.",
            checked=self._controller.settings.captions,
            disabled_reason=sub_reason,
            command=self._on_captions_toggled,
        )
        self._toggle_captions.pack(fill="x", pady=(0, 8))
        self._toggle_captions.set_enabled(has_sub_filter, reason=sub_reason)

        # Captions Sub-controls
        ctk.CTkLabel(card_captions, text="Position & Accent", font=font(size=11, weight="bold"), text_color=T.TEXT_DIM).pack(
            anchor="w", pady=(0, 4)
        )
        row_cap_style = ctk.CTkFrame(card_captions, fg_color="transparent")
        row_cap_style.pack(fill="x", pady=(0, 6))

        self._seg_cap_pos = SegmentedControl(
            row_cap_style,
            values=["Bottom", "Middle", "Top"],
            current=self._controller.settings.caption_style.position.capitalize(),
            command=self._on_caption_pos_changed,
            height=28,
        )
        self._seg_cap_pos.pack(side="left", fill="x", expand=True, padx=(0, 10))

        # Highlight Color Picker
        self._btn_color = Button(
            row_cap_style,
            text="Highlight Color",
            variant="secondary",
            size="sm",
            command=self._pick_caption_color,
        )
        self._btn_color.pack(side="right")

        # Live Caption Sample Card
        self._card_cap_sample = ctk.CTkFrame(card_captions, fg_color=T.SURFACE, corner_radius=T.R_SM)
        self._card_cap_sample.pack(fill="x", pady=(8, 0))

        row_sample = ctk.CTkFrame(self._card_cap_sample, fg_color="transparent")
        row_sample.pack(padx=12, pady=10)

        ctk.CTkLabel(row_sample, text="Preview:  ", font=font(size=11), text_color=T.TEXT_DIM).pack(side="left")
        self._lbl_cap_plain1 = ctk.CTkLabel(row_sample, text="THIS IS A ", font=font(size=12, weight="bold"), text_color=T.TEXT)
        self._lbl_cap_plain1.pack(side="left")
        self._lbl_cap_hl = ctk.CTkLabel(
            row_sample,
            text="VIRAL",
            font=font(size=12, weight="bold"),
            text_color=self._controller.settings.caption_style.highlight_color,
        )
        self._lbl_cap_hl.pack(side="left")
        self._lbl_cap_plain2 = ctk.CTkLabel(row_sample, text=" MOMENT", font=font(size=12, weight="bold"), text_color=T.TEXT)
        self._lbl_cap_plain2.pack(side="left")

        # =====================================================================
        # RIGHT COLUMN: Output Preview, Run Area, Summary, and Export Queue
        # =====================================================================
        right_col = ctk.CTkFrame(self._scroll, fg_color="transparent")
        right_col.grid(row=0, column=1, sticky="nsew", padx=(8, 16), pady=16)

        # ---------------------------------------------------- Card 5: Output Preview
        card_prev = Card(right_col, padding=16)
        card_prev.pack(fill="x", pady=(0, 12))

        row_prev_hdr = ctk.CTkFrame(card_prev, fg_color="transparent")
        row_prev_hdr.pack(fill="x", pady=(0, 8))

        ctk.CTkLabel(row_prev_hdr, text="Output Preview", font=font(size=14, weight="bold"), text_color=T.TEXT).pack(
            side="left"
        )

        # Clip selector: Prev / Next / Clip X of Y
        box_clip_nav = ctk.CTkFrame(row_prev_hdr, fg_color="transparent")
        box_clip_nav.pack(side="right")

        self._btn_prev_clip = IconButton(box_clip_nav, "chevron_left", command=self._prev_clip, size=26)
        self._btn_prev_clip.pack(side="left", padx=(0, 4))

        self._lbl_clip_num = ctk.CTkLabel(box_clip_nav, text="Clip 1 of 1", font=font(size=11), text_color=T.TEXT_DIM)
        self._lbl_clip_num.pack(side="left", padx=4)

        self._btn_next_clip = IconButton(box_clip_nav, "chevron_right", command=self._next_clip, size=26)
        self._btn_next_clip.pack(side="left", padx=(4, 0))

        # Output Specs Chip
        self._chip_output_spec = Chip(
            card_prev,
            text="1080×1920 · 9:16 Vertical · Crop to fill",
            kind="neutral",
        )
        self._chip_output_spec.pack(anchor="w", pady=(0, 10))

        # 3 Preview Frames Strip (Start, Middle, End)
        self._frame_strip = ctk.CTkFrame(card_prev, fg_color=T.SURFACE, corner_radius=T.R_SM)
        self._frame_strip.pack(fill="x", pady=(0, 4))
        self._frame_strip.grid_columnconfigure((0, 1, 2), weight=1, uniform="prev_frames")

        # Frame 1: Start
        col1 = ctk.CTkFrame(self._frame_strip, fg_color="transparent")
        col1.grid(row=0, column=0, padx=6, pady=8, sticky="nsew")
        ctk.CTkLabel(col1, text="Start", font=font(size=10, weight="bold"), text_color=T.TEXT_DIM).pack(pady=(0, 4))
        self._lbl_frame_start = ctk.CTkLabel(col1, text="—", height=110, fg_color=T.RAISED, corner_radius=4, text_color=T.TEXT_FAINT)
        self._lbl_frame_start.pack(fill="both", expand=True)

        # Frame 2: Middle
        col2 = ctk.CTkFrame(self._frame_strip, fg_color="transparent")
        col2.grid(row=0, column=1, padx=6, pady=8, sticky="nsew")
        ctk.CTkLabel(col2, text="Middle", font=font(size=10, weight="bold"), text_color=T.TEXT_DIM).pack(pady=(0, 4))
        self._lbl_frame_mid = ctk.CTkLabel(col2, text="—", height=110, fg_color=T.RAISED, corner_radius=4, text_color=T.TEXT_FAINT)
        self._lbl_frame_mid.pack(fill="both", expand=True)

        # Frame 3: End
        col3 = ctk.CTkFrame(self._frame_strip, fg_color="transparent")
        col3.grid(row=0, column=2, padx=6, pady=8, sticky="nsew")
        ctk.CTkLabel(col3, text="End", font=font(size=10, weight="bold"), text_color=T.TEXT_DIM).pack(pady=(0, 4))
        self._lbl_frame_end = ctk.CTkLabel(col3, text="—", height=110, fg_color=T.RAISED, corner_radius=4, text_color=T.TEXT_FAINT)
        self._lbl_frame_end.pack(fill="both", expand=True)

        # ---------------------------------------------------- Card 6: Run Area & Batch Actions
        card_run = Card(right_col, padding=16)
        card_run.pack(fill="x", pady=(0, 12))

        row_run_btns = ctk.CTkFrame(card_run, fg_color="transparent")
        row_run_btns.pack(fill="x")

        self._btn_export = Button(
            row_run_btns,
            text="Export 0 Approved Clip(s)",
            variant="primary",
            icon_name="download",
            size="lg",
            command=self._start_export,
        )
        self._btn_export.pack(side="left", padx=(0, 8))

        self._btn_cancel = Button(
            row_run_btns,
            text="Cancel",
            variant="secondary",
            size="lg",
            command=self._cancel_export,
        )
        self._btn_cancel.pack(side="left", padx=(0, 8))
        self._btn_cancel.configure(state="disabled")

        self._lbl_export_reason = ctk.CTkLabel(
            card_run,
            text="",
            font=font(size=11),
            text_color=T.WARN,
            justify="left",
        )

        # Overall Progress Bar & Readout
        row_exp_prog = ctk.CTkFrame(card_run, fg_color="transparent")
        row_exp_prog.pack(fill="x", pady=(10, 4))

        self._lbl_prog_status = ctk.CTkLabel(
            row_exp_prog, text="Ready", font=font(size=12, weight="bold"), text_color=T.TEXT
        )
        self._lbl_prog_status.pack(side="left")

        self._lbl_prog_eta = ctk.CTkLabel(
            row_exp_prog, text="", font=font(size=12, mono=True), text_color=T.TEXT_DIM
        )
        self._lbl_prog_eta.pack(side="right")

        self._prog_bar = ctk.CTkProgressBar(
            card_run,
            height=8,
            corner_radius=4,
            fg_color=T.RAISED,
            progress_color=T.ACCENT,
        )
        self._prog_bar.set(0.0)
        self._prog_bar.pack(fill="x", pady=(2, 0))

        # ---------------------------------------------------- Card 7: Completion Summary
        self._card_summary = Card(right_col, padding=16)
        # Packed only upon export completion

        ctk.CTkLabel(
            self._card_summary, text="Export Completed", font=font(size=15, weight="bold"), text_color=T.OK
        ).pack(anchor="w", pady=(0, 6))

        self._lbl_sum_details = ctk.CTkLabel(
            self._card_summary,
            text="",
            font=font(size=12),
            text_color=T.TEXT,
            justify="left",
            anchor="w",
        )
        self._lbl_sum_details.pack(fill="x", pady=(0, 10))

        row_c_sum_btns = ctk.CTkFrame(self._card_summary, fg_color="transparent")
        row_c_sum_btns.pack(fill="x")

        Button(
            row_c_sum_btns,
            text="Open Folder",
            variant="secondary",
            command=self._open_export_dir,
            size="sm",
        ).pack(side="left", padx=(0, 6))

        Button(
            row_c_sum_btns,
            text="Play First Clip",
            variant="secondary",
            command=self._play_first_exported,
            size="sm",
        ).pack(side="left", padx=(0, 6))

        Button(
            row_c_sum_btns,
            text="Open Report",
            variant="ghost",
            command=self._open_report,
            size="sm",
        ).pack(side="left")

        # ---------------------------------------------------- Card 8: Export Queue Rows
        card_queue = Card(right_col, padding=16)
        card_queue.pack(fill="both", expand=True, pady=(0, 16))

        ctk.CTkLabel(card_queue, text="Export Queue", font=font(size=14, weight="bold"), text_color=T.TEXT).pack(
            anchor="w", pady=(0, 8)
        )

        self._box_queue = ctk.CTkFrame(card_queue, fg_color="transparent")
        self._box_queue.pack(fill="both", expand=True)

    # ------------------------------------------------------------------------
    # Control Callbacks & Mutations
    # ------------------------------------------------------------------------
    def _on_browse_dest(self) -> None:
        init_dir = str(self._state.output_dir()) if self._state.output_dir() else str(Path.home())
        chosen = filedialog.askdirectory(initialdir=init_dir, title="Choose Export Output Folder")
        if chosen:
            p = Path(chosen)
            self._entry_dest.delete(0, "end")
            self._entry_dest.insert(0, str(p))
            self._controller.set_output_dir(p)
            self.refresh()

    def _on_tmpl_focus_out(self, _e: Any = None) -> None:
        val = self._entry_tmpl.get().strip()
        if val:
            self._controller.set_name_template(val)

    def _on_format_changed(self, val: str) -> None:
        ext = f".{val.lower()}"
        self._controller.set_format(ext)
        self._lbl_fmt_desc.configure(text=_FORMAT_DESCRIPTIONS.get(ext, ""))

    def _on_quality_changed(self, val: str) -> None:
        qual_map = {"Balanced": 0, "High": 1, "Maximum": 2}
        self._controller.settings.quality = qual_map.get(val, 1)
        self._controller._notify()

    def _on_mode_changed(self, val: str) -> None:
        self._controller.set_fast_copy(val.startswith("Fast Copy"))
        if self._controller.settings.fast_copy:
            self._lbl_fast_copy_warning.pack(fill="x", pady=(2, 6))
        else:
            self._lbl_fast_copy_warning.pack_forget()

    def _on_aspect_clicked(self, aspect_key: str) -> None:
        self._controller.settings.aspect = aspect_key
        self._controller._notify()

        # Update button visual styling
        for k, btn in self._aspect_btns.items():
            btn.configure(
                fg_color=T.ACCENT if k == aspect_key else "transparent",
                text_color=T.TEXT if k == aspect_key else T.TEXT_DIM,
            )

        can_face = self._controller.can_enable_face_aware()
        face_reason = "" if can_face else "Available only for Crop to fill on vertical/square aspects."
        self._toggle_face.set_enabled(can_face, reason=face_reason)

    def _on_fit_changed(self, val: str) -> None:
        self._controller.set_fit(val)
        can_face = self._controller.can_enable_face_aware()
        face_reason = "" if can_face else "Available only for Crop to fill on vertical/square aspects."
        self._toggle_face.set_enabled(can_face, reason=face_reason)

    def _on_res_changed(self, val: str) -> None:
        for lbl, h in self._controller.resolution_presets():
            if lbl == val:
                self._controller.set_output_height(h)
                break

    def _on_face_aware_toggled(self, checked: bool) -> None:
        self._controller.set_face_aware(checked)

    def _on_captions_toggled(self, checked: bool) -> None:
        self._controller.set_captions(checked)

    def _on_caption_pos_changed(self, val: str) -> None:
        self._controller.settings.caption_style.position = val.lower()
        self._controller._notify()

    def _pick_caption_color(self) -> None:
        res = colorchooser.askcolor(
            color=self._controller.settings.caption_style.highlight_color,
            title="Choose Subtitle Highlight Color",
        )
        if res and res[1]:
            self._controller.set_highlight_color(res[1])
            self._lbl_cap_hl.configure(text_color=res[1])

    def _on_hw_toggled(self, checked: bool) -> None:
        self._controller.set_hw_encoder(checked)

    def _update_template_preview(self) -> None:
        ext = self._controller.settings.ext
        out_dir = self._state.output_dir() or Path("/output")
        clips = self._state.approved_clips() or self._state.clips
        if clips:
            c = clips[0]
            src_path = self._state.video.path if self._state.video else Path("source.mp4")
            p = build_output_path(out_dir, src_path, c, ext, self._controller.settings.name_template)
            self._lbl_tmpl_example.configure(text=f"Preview: {p.name}")
        else:
            self._lbl_tmpl_example.configure(text=f"Preview: clip_01{ext}")

    # ------------------------------------------------------------------------
    # Live Preview Rendering & Debouncing
    # ------------------------------------------------------------------------
    def _prev_clip(self) -> None:
        clips = self._state.approved_clips() or self._state.clips
        if not clips:
            return
        self._preview_clip_idx = (self._preview_clip_idx - 1) % len(clips)
        self._update_preview()

    def _next_clip(self) -> None:
        clips = self._state.approved_clips() or self._state.clips
        if not clips:
            return
        self._preview_clip_idx = (self._preview_clip_idx + 1) % len(clips)
        self._update_preview()

    def _schedule_preview_update(self) -> None:
        if self._debounce_preview_id is not None:
            self.after_cancel(self._debounce_preview_id)
        self._debounce_preview_id = self.after(250, self._update_preview)

    def _update_preview(self) -> None:
        self._debounce_preview_id = None
        clips = self._state.approved_clips() or self._state.clips
        if not clips or self._state.video is None:
            self._lbl_clip_num.configure(text="No clips available")
            self._chip_output_spec.set_content("No clip selected", kind="neutral")
            return

        self._preview_clip_idx = max(0, min(len(clips) - 1, self._preview_clip_idx))
        clip = clips[self._preview_clip_idx]
        self._lbl_clip_num.configure(text=f"Clip {self._preview_clip_idx + 1} of {len(clips)}")

        # Calculate exact final dimensions
        src_w, src_h = self._state.video.width, self._state.video.height
        out_w, out_h = final_size(
            self._controller.settings.aspect,
            self._controller.settings.fit,
            src_w,
            src_h,
            self._controller.settings.output_height,
        )

        face_str = " · Face tracking" if self._controller.settings.face_aware and self._controller.can_enable_face_aware() else ""
        spec_text = (
            f"{out_w}×{out_h} · {self._controller.settings.aspect} · {self._controller.settings.fit}{face_str}"
        )
        self._chip_output_spec.set_content(spec_text, kind="accent")

        # Render 3 preview frames (start, middle, end)
        t_start = clip.start
        t_mid = (clip.start + clip.end) / 2.0
        t_end = max(clip.start, clip.end - 0.2)

        ffmpeg_bin = self._state.ffmpeg_bin
        visual = self._state.analysis.visual if self._state.analysis else None

        vf_str, _, _ = preview_filter(
            aspect=self._controller.settings.aspect,
            fit=self._controller.settings.fit,
            info=self._state.video,
            visual=visual,
            t0=clip.start,
            t1=clip.end,
            face_aware=self._controller.settings.face_aware,
        )

        # Render each frame in background/safely
        def _render_frame(t: float, target_lbl: ctk.CTkLabel) -> None:
            if not self._state.video or not self._state.video.path.exists():
                return
            img = grab_pil(
                ffmpeg=ffmpeg_bin,
                video=self._state.video.path,
                t=t,
                max_width=220,
                vf_prefix=vf_str,
            )
            if img:
                ctk_img = ctk.CTkImage(light_image=img, dark_image=img, size=(img.width, img.height))
                target_lbl.configure(image=ctk_img, text="")

        _render_frame(t_start, self._lbl_frame_start)
        _render_frame(t_mid, self._lbl_frame_mid)
        _render_frame(t_end, self._lbl_frame_end)

    # ------------------------------------------------------------------------
    # Export Execution & Queue Table
    # ------------------------------------------------------------------------
    def _start_export(self) -> None:
        if not self._state.output_dir():
            Dialog.show_error(self, "Output Required", "Please choose an Output Folder first.")
            return
        approved = self._state.approved_clips()
        if not approved:
            Dialog.show_error(self, "No Approved Clips", "Select at least one clip to export in Review.")
            return
        if self._state.analysis is None or self._state.hw is None:
            Dialog.show_error(self, "Analysis Required", "Please analyze your video before exporting.")
            return

        self._card_summary.pack_forget()
        self._prog_bar.set(0.0)
        self._lbl_prog_status.configure(text=f"Exporting {len(approved)} clip(s)...")

        # Build initial queue rows
        self._build_queue_rows(approved)

        task = make_export_task(
            analysis=self._state.analysis,
            clips=approved,
            settings=self._controller.snapshot_settings(),
            hw=self._state.hw,
        )
        self._host.start_task("export", task)
        self.refresh()

    def _cancel_export(self) -> None:
        self._host.cancel_task()

    def _build_queue_rows(self, clips: list[ScoredClip]) -> None:
        for w in self._box_queue.winfo_children():
            w.destroy()
        self._queue_rows.clear()

        out_dir = self._state.output_dir() or Path("/output")
        src_path = self._state.video.path if self._state.video else Path("source.mp4")
        ext = self._controller.settings.ext

        for c in clips:
            p = build_output_path(out_dir, src_path, c, ext, self._controller.settings.name_template)

            row = ctk.CTkFrame(self._box_queue, fg_color=T.SURFACE, corner_radius=T.R_SM, height=44)
            row.pack(fill="x", pady=2)
            row.pack_propagate(False)

            # State Chip
            chip = Chip(row, text="Pending", kind="neutral")
            chip.pack(side="left", padx=8, pady=8)

            # Name label
            lbl_name = ctk.CTkLabel(row, text=p.name, font=font(size=12, weight="bold"), text_color=T.TEXT)
            lbl_name.pack(side="left", padx=4)

            # Clip duration
            dur_text = f"{c.duration:.1f}s"
            ctk.CTkLabel(row, text=dur_text, font=font(size=11, mono=True), text_color=T.TEXT_DIM).pack(
                side="left", padx=8
            )

            # Notes / Encoder label
            lbl_notes = ctk.CTkLabel(row, text="", font=font(size=11), text_color=T.TEXT_FAINT)
            lbl_notes.pack(side="right", padx=12)

            self._queue_rows[str(c.id)] = {
                "chip": chip,
                "row": row,
                "notes": lbl_notes,
            }

    def _open_export_dir(self) -> None:
        out = self._state.output_dir()
        if out and out.is_dir():
            open_path(out)
        else:
            Dialog.show_error(self, "Folder Not Found", "Output folder has not been created yet.")

    def _play_first_exported(self) -> None:
        if self._state.results:
            first_ok = next((r for r in self._state.results if r.ok and r.path), None)
            if first_ok and first_ok.path and first_ok.path.is_file():
                open_path(first_ok.path)
                return
        Dialog.show_info(self, "Play Clip", "No successfully exported clip to play.")

    def _open_report(self) -> None:
        out = self._state.output_dir()
        if out:
            csv_path = out / "viral_report.csv"
            if csv_path.is_file():
                open_path(csv_path)
                return
        Dialog.show_info(self, "Report Not Found", "Export report (viral_report.csv) was not generated.")

    # ------------------------------------------------------------------------
    # Pipeline Event Handling
    # ------------------------------------------------------------------------
    def on_event(self, event: Event) -> None:
        if isinstance(event, ProgressEvent):
            self._prog_bar.set(max(0.0, min(1.0, event.fraction)))
            self._lbl_prog_status.configure(text=event.message)
            if event.eta_s is not None and event.eta_s > 0:
                m, s = divmod(int(round(event.eta_s)), 60)
                self._lbl_prog_eta.configure(text=f"ETA {m:02d}:{s:02d}")
            else:
                self._lbl_prog_eta.configure(text="")
        elif isinstance(event, ItemEvent):
            if event.name == "clip_started":
                cid = str(event.payload.get("clip_id") if isinstance(event.payload, dict) else event.payload)
                if cid in self._queue_rows:
                    self._queue_rows[cid]["chip"].set_content("Exporting...", kind="accent")
            elif event.name == "clip_exported" and isinstance(event.payload, ExportResult):
                r = event.payload
                cid = str(r.clip_id)
                if cid in self._queue_rows:
                    q = self._queue_rows[cid]
                    if r.ok:
                        q["chip"].set_content("Done ✓", kind="ok")
                        q["notes"].configure(text=f"Saved in {r.seconds:.1f}s")
                    else:
                        q["chip"].set_content("Failed ✗", kind="danger")
                        q["notes"].configure(text=r.error or "Export failed", text_color=T.DANGER)

        elif isinstance(event, DoneEvent) and event.kind == "export":
            if isinstance(event.payload, list):
                self._state.results = [r for r in event.payload if isinstance(r, ExportResult)]
                n_ok = sum(1 for r in self._state.results if r.ok)
                n_fail = len(self._state.results) - n_ok

                # Calculate total size on disk
                total_bytes = sum(
                    r.path.stat().st_size
                    for r in self._state.results
                    if r.ok and r.path and r.path.exists()
                )
                size_str = (
                    f"{total_bytes / (1024 * 1024):.1f} MB"
                    if total_bytes >= 1024 * 1024
                    else f"{total_bytes / 1024:.1f} KB"
                )

                fail_txt = f" ({n_fail} failed)" if n_fail else ""
                self._lbl_sum_details.configure(
                    text=f"Exported {n_ok} clip(s) · {size_str}{fail_txt}"
                )
                self._card_summary.pack(fill="x", pady=(0, 12))
            self.refresh()

        elif isinstance(event, ErrorEvent) and event.kind == "export":
            Dialog.show_error(self, "Export Failed", event.message)
            self.refresh()

    def refresh(self) -> None:
        busy = self._state.busy()
        n_approved = len(self._state.approved_clips())
        has_out = self._state.output_dir() is not None

        # Determine disable reason if button disabled
        reasons = []
        if n_approved == 0:
            reasons.append("Select and approve at least 1 clip in the Review tab.")
        if not has_out:
            reasons.append("Choose a Destination Folder above.")
        if busy:
            reasons.append("Task currently executing.")

        if reasons and not busy:
            self._lbl_export_reason.configure(text=f"* {reasons[0]}")
            self._lbl_export_reason.pack(fill="x", pady=(6, 0))
        else:
            self._lbl_export_reason.pack_forget()

        self._btn_export.configure(
            text=f"Export {n_approved} Approved Clip(s)",
            state="normal" if n_approved > 0 and has_out and not busy else "disabled",
        )
        self._btn_cancel.configure(state="normal" if busy else "disabled")

        self._update_template_preview()
        self._schedule_preview_update()
