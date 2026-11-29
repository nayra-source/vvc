"""Clip List Panel (300px left column).

Displays scrollable, virtualized/capped clip cards with lazy background thumbnails,
ScoreRings, rank, start-end times, hook text preview, approval toggles, and warning chips.
Supports sorting, filtering, bulk actions, and arrow/A/R keyboard navigation.
"""
from __future__ import annotations

import hashlib
import threading
import tkinter as tk
from typing import Any
from collections.abc import Callable
import customtkinter as ctk
from PIL import Image

from vvc.gui.review_model import ReviewModel
from vvc.gui.state import AppState
from vvc.gui.theme import T, font
from vvc.gui.widgets import Button, Chip, ScoreRing, SegmentedControl
from vvc.media.preview import grab_pil
from vvc.models import ScoredClip
from vvc.platform_utils import fmt_duration, fmt_time


class ClipListPanel(ctk.CTkFrame):
    """Left column panel for browsing, filtering, and triaging viral clip candidates."""

    def __init__(
        self,
        master: Any,
        model: ReviewModel,
        state: AppState,
        on_request_focus: Callable[[], None] | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(master, fg_color=T.SURFACE, width=300, corner_radius=0, **kwargs)
        self.pack_propagate(False)
        self._model = model
        self._state = state
        self._on_request_focus = on_request_focus

        self._sort_mode: str = "Score"  # "Score" | "Time"
        self._filter_mode: str = "All"  # "All" | "Approved" | "Rejected"
        self._search_query: str = ""
        self._render_limit: int = 40  # Capped rendering for smooth 100+ clip lists

        # Thumbnails disk cache
        self._thumbs_dir = state.dirs.cache / "thumbs"
        self._thumbs_dir.mkdir(parents=True, exist_ok=True)
        self._thumb_cache: dict[int, ctk.CTkImage] = {}
        self._thumb_pending: set[int] = set()

        # UI elements
        self._card_widgets: dict[int, ctk.CTkFrame] = {}
        self._card_thumb_labels: dict[int, ctk.CTkLabel] = {}
        self._card_check_buttons: dict[int, ctk.CTkButton] = {}
        self._card_warning_frames: dict[int, ctk.CTkFrame] = {}

        self._build_ui()
        self._unsubscribe = self._model.subscribe(self._on_model_event)

    def destroy(self) -> None:
        if hasattr(self, "_unsubscribe") and self._unsubscribe:
            self._unsubscribe()
        super().destroy()

    def _build_ui(self) -> None:
        # Header Container
        header = ctk.CTkFrame(self, fg_color=T.RAISED, corner_radius=0, height=130)
        header.pack(fill="x", padx=0, pady=0)
        header.pack_propagate(False)

        # Row 1: Summary & Bulk Actions
        r1 = ctk.CTkFrame(header, fg_color="transparent")
        r1.pack(fill="x", padx=10, pady=(8, 4))

        self._lbl_summary = ctk.CTkLabel(
            r1,
            text="0 clips",
            font=font(size=12, weight="bold"),
            text_color=T.TEXT,
        )
        self._lbl_summary.pack(side="left")

        bulk_box = ctk.CTkFrame(r1, fg_color="transparent")
        bulk_box.pack(side="right")

        Button(
            bulk_box,
            text="All",
            variant="ghost",
            command=lambda: self._model.set_all_approved(True),
            width=36,
            height=22,
        ).pack(side="left", padx=1)
        Button(
            bulk_box,
            text="None",
            variant="ghost",
            command=lambda: self._model.set_all_approved(False),
            width=40,
            height=22,
        ).pack(side="left", padx=1)
        Button(
            bulk_box,
            text="Top 5",
            variant="ghost",
            command=lambda: self._model.set_top_n_approved(5),
            width=44,
            height=22,
        ).pack(side="left", padx=1)

        # Row 2: Filter Segmented
        r2 = ctk.CTkFrame(header, fg_color="transparent")
        r2.pack(fill="x", padx=10, pady=2)

        self._seg_filter = SegmentedControl(
            r2,
            values=["All", "Approved", "Rejected"],
            current="All",
            command=self._on_filter_changed,
            height=26,
            font=font(size=11),
        )
        self._seg_filter.pack(fill="x")

        # Row 3: Sort Segmented
        r3 = ctk.CTkFrame(header, fg_color="transparent")
        r3.pack(fill="x", padx=10, pady=(4, 8))

        ctk.CTkLabel(r3, text="Sort:", font=font(size=11), text_color=T.TEXT_DIM).pack(side="left", padx=(0, 6))
        self._seg_sort = SegmentedControl(
            r3,
            values=["Score", "Time"],
            current="Score",
            command=self._on_sort_changed,
            height=24,
            font=font(size=11),
        )
        self._seg_sort.pack(side="left", fill="x", expand=True)

        # Scrollable Cards Container
        self._scroll = ctk.CTkScrollableFrame(self, fg_color=T.BG, corner_radius=0)
        self._scroll.pack(fill="both", expand=True, padx=0, pady=0)

        # Setup keyboard shortcuts
        self.bind("<Up>", lambda e: self.navigate_selection(-1))
        self.bind("<Down>", lambda e: self.navigate_selection(1))
        self.bind("<a>", lambda e: self._shortcut_approve(True))
        self.bind("<A>", lambda e: self._shortcut_approve(True))
        self.bind("<r>", lambda e: self._shortcut_approve(False))
        self.bind("<R>", lambda e: self._shortcut_approve(False))

    def _on_filter_changed(self, val: str) -> None:
        self._filter_mode = val
        self.rebuild_cards()

    def _on_sort_changed(self, val: str) -> None:
        self._sort_mode = val
        self.rebuild_cards()

    def _get_visible_clips(self) -> list[ScoredClip]:
        clips = list(self._model.clips)
        # Filter
        if self._filter_mode == "Approved":
            clips = [c for c in clips if c.approved]
        elif self._filter_mode == "Rejected":
            clips = [c for c in clips if not c.approved]

        # Sort
        if self._sort_mode == "Score":
            clips.sort(key=lambda c: (c.final_score, -c.start), reverse=True)
        else:
            clips.sort(key=lambda c: c.start)

        return clips

    def rebuild_cards(self) -> None:
        """Re-render clip cards based on current sorting, filtering, and model data."""
        # Clear existing cards
        for widget in self._scroll.winfo_children():
            widget.destroy()
        self._card_widgets.clear()
        self._card_thumb_labels.clear()
        self._card_check_buttons.clear()
        self._card_warning_frames.clear()

        visible_clips = self._get_visible_clips()
        self._update_summary_label()

        if not visible_clips:
            empty_box = ctk.CTkFrame(self._scroll, fg_color="transparent")
            empty_box.pack(fill="x", pady=40, padx=20)
            ctk.CTkLabel(
                empty_box,
                text="No clips match filter",
                font=font(size=12, weight="bold"),
                text_color=T.TEXT_DIM,
            ).pack()
            return

        for clip in visible_clips[: self._render_limit]:
            self._create_card(clip)

        if len(visible_clips) > self._render_limit:
            more_box = ctk.CTkFrame(self._scroll, fg_color="transparent")
            more_box.pack(fill="x", pady=8, padx=12)
            rem = len(visible_clips) - self._render_limit
            Button(
                more_box,
                text=f"Load More Clips ({rem} remaining)",
                variant="secondary",
                command=self._load_more_cards,
                height=28,
            ).pack(fill="x")

        self._highlight_selected()

    def _load_more_cards(self) -> None:
        self._render_limit += 40
        self.rebuild_cards()

    def _create_card(self, clip: ScoredClip) -> None:
        is_sel = clip.id == self._model.selected_id
        border_col = T.ACCENT if is_sel else T.BORDER
        border_w = 2 if is_sel else 1
        bg_col = T.RAISED if is_sel else T.SURFACE

        card = ctk.CTkFrame(
            self._scroll,
            fg_color=bg_col,
            corner_radius=T.R_SM,
            border_width=border_w,
            border_color=border_col,
            height=90,
        )
        card.pack(fill="x", padx=8, pady=4)
        card.pack_propagate(False)
        self._card_widgets[clip.id] = card

        # Top row: Thumbnail + ScoreRing + Rank + Start/End + Checkbox
        top_row = ctk.CTkFrame(card, fg_color="transparent")
        top_row.pack(fill="x", padx=8, pady=(6, 2))

        # 1. Thumbnail
        thumb_lbl = ctk.CTkLabel(
            top_row,
            text="",
            width=54,
            height=32,
            fg_color=T.BG,
            corner_radius=3,
        )
        thumb_lbl.pack(side="left", padx=(0, 6))
        self._card_thumb_labels[clip.id] = thumb_lbl
        self._request_thumbnail(clip.id, clip.start)

        # 2. ScoreRing
        ring = ScoreRing(top_row, score=clip.final_score, size=32, thickness=3)
        ring.pack(side="left", padx=(0, 6))

        # 3. Meta (Rank & Time)
        meta_box = ctk.CTkFrame(top_row, fg_color="transparent")
        meta_box.pack(side="left", fill="both", expand=True)

        rank_lbl = ctk.CTkLabel(
            meta_box,
            text=f"#{clip.rank}  ·  {fmt_duration(clip.duration)}",
            font=font(size=11, weight="bold"),
            text_color=T.TEXT,
            anchor="w",
        )
        rank_lbl.pack(fill="x", anchor="w")

        time_lbl = ctk.CTkLabel(
            meta_box,
            text=f"{fmt_time(clip.start)} - {fmt_time(clip.end)}",
            font=font(size=10, mono=True),
            text_color=T.TEXT_DIM,
            anchor="w",
        )
        time_lbl.pack(fill="x", anchor="w")

        # 4. Checkbox / Approve Button
        app_btn = ctk.CTkButton(
            top_row,
            text="✓" if clip.approved else "✕",
            width=26,
            height=26,
            font=font(size=12, weight="bold"),
            fg_color=T.OK if clip.approved else T.BG,
            text_color=T.BG if clip.approved else T.TEXT_DIM,
            hover_color="#36E09D" if clip.approved else T.RAISED,
            corner_radius=T.R_SM,
            command=lambda cid=clip.id: self._model.toggle_approved(cid),
        )
        app_btn.pack(side="right")
        self._card_check_buttons[clip.id] = app_btn

        # Bottom row: Hook text preview & Warning chip if needed
        bot_row = ctk.CTkFrame(card, fg_color="transparent")
        bot_row.pack(fill="x", padx=8, pady=(0, 4))

        hook_snippet = (clip.hook_text or clip.text or "No speech text").strip().replace("\n", " ")
        if len(hook_snippet) > 42:
            hook_snippet = hook_snippet[:40] + "…"

        hook_lbl = ctk.CTkLabel(
            bot_row,
            text=hook_snippet,
            font=font(size=10),
            text_color=T.TEXT_DIM if clip.approved else T.TEXT_FAINT,
            anchor="w",
        )
        hook_lbl.pack(side="left", fill="x", expand=True)

        # Warning container
        warn_box = ctk.CTkFrame(bot_row, fg_color="transparent")
        warn_box.pack(side="right")
        self._card_warning_frames[clip.id] = warn_box
        self._update_card_warnings(clip.id)

        # Bind click selection across all card elements
        def on_click(e: tk.Event) -> None:
            self._model.select_clip(clip.id, seek_to_start=True)
            if self._on_request_focus:
                self._on_request_focus()

        for widget in (card, top_row, meta_box, rank_lbl, time_lbl, thumb_lbl, bot_row, hook_lbl):
            widget.bind("<Button-1>", on_click)

    def _update_card_warnings(self, clip_id: int) -> None:
        clip = self._model.get_clip(clip_id)
        warn_box = self._card_warning_frames.get(clip_id)
        if not clip or not warn_box:
            return

        for w in warn_box.winfo_children():
            w.destroy()

        # Check overlapping with other approved clips
        overlapping = self._model.find_overlapping_approved(clip)
        if overlapping:
            Chip(
                warn_box,
                text="Overlap",
                kind="warn",
                tooltip=f"Overlaps with clip #{overlapping[0]}",
            ).pack(side="right")
            return

        # Check length constraints
        is_warn, msg = self._model.check_duration_warning(clip)
        if is_warn:
            tag = "< min" if clip.duration < self._model.min_clip_s else "> max"
            Chip(warn_box, text=tag, kind="warn", tooltip=msg).pack(side="right")

    def _request_thumbnail(self, clip_id: int, t: float) -> None:
        """Fetch thumbnail from disk cache or generate in background thread."""
        if clip_id in self._thumb_cache:
            lbl = self._card_thumb_labels.get(clip_id)
            if lbl and lbl.winfo_exists():
                lbl.configure(image=self._thumb_cache[clip_id])
            return

        if not self._state.video or not self._state.video.path.exists():
            return

        vid_path = self._state.video.path
        hasher = hashlib.md5(f"{vid_path}_{t:.1f}".encode()).hexdigest()[:12]
        thumb_path = self._thumbs_dir / f"thumb_{hasher}.jpg"

        # Check if already on disk
        if thumb_path.is_file():
            try:
                img = Image.open(thumb_path)
                ctk_img = ctk.CTkImage(light_image=img, dark_image=img, size=(54, 32))
                self._thumb_cache[clip_id] = ctk_img
                lbl = self._card_thumb_labels.get(clip_id)
                if lbl and lbl.winfo_exists():
                    lbl.configure(image=ctk_img)
                return
            except Exception:
                pass

        if clip_id in self._thumb_pending:
            return
        self._thumb_pending.add(clip_id)

        # Worker thread for ffmpeg frame extraction
        def worker() -> None:
            try:
                pil_img = grab_pil(self._state.ffmpeg_bin, vid_path, t, max_width=120)
                if pil_img:
                    pil_img = pil_img.resize((54, 32), Image.Resampling.LANCZOS)
                    pil_img.save(thumb_path, format="JPEG", quality=80)

                    def apply_ui() -> None:
                        self._thumb_pending.discard(clip_id)
                        ctk_img = ctk.CTkImage(light_image=pil_img, dark_image=pil_img, size=(54, 32))
                        self._thumb_cache[clip_id] = ctk_img
                        lbl = self._card_thumb_labels.get(clip_id)
                        if lbl and lbl.winfo_exists():
                            lbl.configure(image=ctk_img)

                    self.after(0, apply_ui)
                else:
                    self._thumb_pending.discard(clip_id)
            except Exception:
                self._thumb_pending.discard(clip_id)

        threading.Thread(target=worker, daemon=True).start()

    def _update_summary_label(self) -> None:
        total = len(self._model.clips)
        approved = [c for c in self._model.clips if c.approved]
        total_time = sum(c.duration for c in approved)
        self._lbl_summary.configure(
            text=f"{len(approved)} of {total} approved · {fmt_duration(total_time)}"
        )

    def _highlight_selected(self) -> None:
        sel_id = self._model.selected_id
        for cid, card in self._card_widgets.items():
            if not card.winfo_exists():
                continue
            is_sel = cid == sel_id
            card.configure(
                border_color=T.ACCENT if is_sel else T.BORDER,
                border_width=2 if is_sel else 1,
                fg_color=T.RAISED if is_sel else T.SURFACE,
            )

    def navigate_selection(self, step: int) -> None:
        """Select next/previous visible clip card with keyboard arrows."""
        visible = self._get_visible_clips()
        if not visible:
            return
        cur_id = self._model.selected_id
        cur_idx = next((i for i, c in enumerate(visible) if c.id == cur_id), -1)
        new_idx = max(0, min(cur_idx + step, len(visible) - 1)) if cur_idx != -1 else 0
        self._model.select_clip(visible[new_idx].id, seek_to_start=True)

    def _shortcut_approve(self, approved: bool) -> None:
        if self._model.selected_id is not None:
            self._model.set_approved(self._model.selected_id, approved)

    def _on_model_event(self, event: str, data: Any) -> None:
        if event in ("clips", "all"):
            self.rebuild_cards()
        elif event == "select":
            self._highlight_selected()
        elif event == "edit":
            clip = data
            if isinstance(clip, ScoredClip):
                btn = self._card_check_buttons.get(clip.id)
                if btn and btn.winfo_exists():
                    btn.configure(
                        text="✓" if clip.approved else "✕",
                        fg_color=T.OK if clip.approved else T.BG,
                        text_color=T.BG if clip.approved else T.TEXT_DIM,
                    )
                self._update_card_warnings(clip.id)
                self._update_summary_label()
