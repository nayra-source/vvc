"""Inspector Panel (340px right column).

Detailed inspector for the currently selected clip:
- Scores: Large ScoreRing, Text/Audio/Visual ScoreBars, and one-line qualitative rationale.
- Transcript: Word-level speech transcript with live playhead highlighting, click-to-seek,
  and "Snap start to this word" / "Snap end to this word" context buttons.
- Trim: Start/End time entries with parse_time validation, ±0.5s nudge steppers,
  "Snap to sentence", live duration display with min/max constraint chip, and "Revert to detected".
- Captions Preview: Real-time visual rendering of active CaptionStyle over a dark card.
"""
from __future__ import annotations

import tkinter as tk
from typing import Any
import customtkinter as ctk

from vvc.gui.review_model import ReviewModel
from vvc.gui.state import AppState
from vvc.gui.theme import T, UI_FONT, font
from vvc.gui.widgets import Button, Card, Chip, LabeledField, ScoreBar, ScoreRing, Section
from vvc.models import ScoredClip, Word
from vvc.platform_utils import fmt_duration, fmt_time, parse_time


class InspectorPanel(ctk.CTkFrame):
    """Right column inspector for scores, interactive transcript, trim controls, and captions."""

    def __init__(
        self,
        master: Any,
        model: ReviewModel,
        state: AppState,
        **kwargs: Any,
    ) -> None:
        super().__init__(master, fg_color=T.SURFACE, width=340, corner_radius=0, **kwargs)
        self.pack_propagate(False)
        self._model = model
        self._state = state

        self._active_word: Word | None = None
        self._word_buttons: list[tuple[Word, tk.Label]] = []

        self._build_ui()
        self._unsubscribe = self._model.subscribe(self._on_model_event)

    def destroy(self) -> None:
        if hasattr(self, "_unsubscribe") and self._unsubscribe:
            self._unsubscribe()
        super().destroy()

    def _build_ui(self) -> None:
        # Header / Title Bar
        header = ctk.CTkFrame(self, fg_color=T.RAISED, height=44, corner_radius=0)
        header.pack(fill="x", padx=0, pady=0)
        header.pack_propagate(False)

        self._lbl_header = ctk.CTkLabel(
            header,
            text="Inspector",
            font=font(size=13, weight="bold"),
            text_color=T.TEXT,
        )
        self._lbl_header.pack(side="left", padx=14, pady=10)

        self._chip_status = Chip(header, text="No Clip", kind="neutral")
        self._chip_status.pack(side="right", padx=14, pady=8)

        # Scrollable container for inspector sections
        self._scroll = ctk.CTkScrollableFrame(self, fg_color=T.BG, corner_radius=0)
        self._scroll.pack(fill="both", expand=True, padx=0, pady=0)

        # ---------------------------------------------------- 1. Scores Section
        sec_scores = Section(self._scroll, title="SCORE BREAKDOWN")
        sec_scores.pack(fill="x", padx=8, pady=(8, 4))
        card_scores = Card(sec_scores.body, padding=10, border=False)
        card_scores.pack(fill="x")

        top_score_row = ctk.CTkFrame(card_scores, fg_color="transparent")
        top_score_row.pack(fill="x", pady=(0, 8))

        self._ring_overall = ScoreRing(top_score_row, score=0, size=52, thickness=5)
        self._ring_overall.pack(side="left", padx=(4, 12))

        score_meta = ctk.CTkFrame(top_score_row, fg_color="transparent")
        score_meta.pack(side="left", fill="both", expand=True)

        self._lbl_score_tier = ctk.CTkLabel(
            score_meta,
            text="Clip Score",
            font=font(size=12, weight="bold"),
            text_color=T.TEXT,
            anchor="w",
        )
        self._lbl_score_tier.pack(fill="x")

        self._lbl_score_why = ctk.CTkLabel(
            score_meta,
            text="Select a clip to view details",
            font=font(size=10),
            text_color=T.TEXT_DIM,
            anchor="w",
            wraplength=180,
            justify="left",
        )
        self._lbl_score_why.pack(fill="x", pady=(2, 0))

        # Text, Audio, Visual bars
        self._bar_text = ScoreBar(card_scores, label="Hook & Script")
        self._bar_text.pack(fill="x", pady=3)

        self._bar_audio = ScoreBar(card_scores, label="Audio Energy")
        self._bar_audio.pack(fill="x", pady=3)

        self._bar_visual = ScoreBar(card_scores, label="Visual Motion")
        self._bar_visual.pack(fill="x", pady=3)

        # ---------------------------------------------------- 2. Transcript Section
        sec_trans = Section(self._scroll, title="TRANSCRIPT")
        sec_trans.pack(fill="x", padx=8, pady=4)
        card_trans = Card(sec_trans.body, padding=8, border=False)
        card_trans.pack(fill="x")

        # Word buttons flow container
        self._trans_box = tk.Text(
            card_trans,
            bg=T.BG,
            fg=T.TEXT,
            font=(UI_FONT, 11),
            wrap="word",
            height=7,
            borderwidth=0,
            highlightthickness=0,
            padx=6,
            pady=6,
        )
        self._trans_box.pack(fill="both", expand=True)
        self._trans_box.tag_config("active_word", background=T.ACCENT_SOFT, foreground=T.ACCENT_HOVER)
        self._trans_box.tag_config("word", foreground=T.TEXT)

        # Word Action Buttons
        word_acts = ctk.CTkFrame(card_trans, fg_color="transparent")
        word_acts.pack(fill="x", pady=(8, 0))

        Button(
            word_acts,
            text="Set Start",
            variant="secondary",
            tooltip="Snap clip start to selected word",
            command=self._snap_start_to_active_word,
            height=26,
            font=font(size=11),
        ).pack(side="left", fill="x", expand=True, padx=(0, 4))

        Button(
            word_acts,
            text="Set End",
            variant="secondary",
            tooltip="Snap clip end to selected word",
            command=self._snap_end_to_active_word,
            height=26,
            font=font(size=11),
        ).pack(side="left", fill="x", expand=True, padx=(4, 0))

        # ---------------------------------------------------- 3. Trim Section
        sec_trim = Section(self._scroll, title="TRIM CLIP")
        sec_trim.pack(fill="x", padx=8, pady=4)
        card_trim = Card(sec_trim.body, padding=8, border=False)
        card_trim.pack(fill="x")

        # Start Time Field + Nudge
        self._fld_start = LabeledField(card_trim, label="Start Time")
        self._fld_start.pack(fill="x", pady=(0, 4))
        self._fld_start.entry.bind("<FocusOut>", lambda _: self._apply_time_entries())
        self._fld_start.entry.bind("<Return>", lambda _: self._apply_time_entries())

        start_nudge = ctk.CTkFrame(card_trim, fg_color="transparent")
        start_nudge.pack(fill="x", pady=(0, 8))
        Button(
            start_nudge,
            text="-0.5s",
            variant="ghost",
            command=lambda: self._model.nudge_start(-0.5),
            width=48,
            height=24,
        ).pack(side="left", padx=(0, 4))
        Button(
            start_nudge,
            text="+0.5s",
            variant="ghost",
            command=lambda: self._model.nudge_start(0.5),
            width=48,
            height=24,
        ).pack(side="left", padx=4)
        Button(
            start_nudge,
            text="Snap Sentence",
            variant="ghost",
            command=self._snap_sentence_start,
            height=24,
        ).pack(side="right")

        # End Time Field + Nudge
        self._fld_end = LabeledField(card_trim, label="End Time")
        self._fld_end.pack(fill="x", pady=(0, 4))
        self._fld_end.entry.bind("<FocusOut>", lambda _: self._apply_time_entries())
        self._fld_end.entry.bind("<Return>", lambda _: self._apply_time_entries())

        end_nudge = ctk.CTkFrame(card_trim, fg_color="transparent")
        end_nudge.pack(fill="x", pady=(0, 8))
        Button(
            end_nudge,
            text="-0.5s",
            variant="ghost",
            command=lambda: self._model.nudge_end(-0.5),
            width=48,
            height=24,
        ).pack(side="left", padx=(0, 4))
        Button(
            end_nudge,
            text="+0.5s",
            variant="ghost",
            command=lambda: self._model.nudge_end(0.5),
            width=48,
            height=24,
        ).pack(side="left", padx=4)
        Button(
            end_nudge,
            text="Snap Sentence",
            variant="ghost",
            command=self._snap_sentence_end,
            height=24,
        ).pack(side="right")

        # Duration & Revert Row
        dur_row = ctk.CTkFrame(card_trim, fg_color="transparent")
        dur_row.pack(fill="x", pady=(4, 0))

        self._lbl_duration = ctk.CTkLabel(
            dur_row,
            text="Length: 0:00",
            font=font(size=11, weight="bold"),
            text_color=T.TEXT,
        )
        self._lbl_duration.pack(side="left")

        self._chip_dur_status = Chip(dur_row, text="OK", kind="ok")
        self._chip_dur_status.pack(side="left", padx=8)

        Button(
            dur_row,
            text="Reset",
            variant="ghost",
            icon_name="refresh",
            tooltip="Reset to detected clip bounds",
            command=self._revert_clip,
            height=24,
        ).pack(side="right")

        # ---------------------------------------------------- 4. Captions Preview Section
        sec_cap = Section(self._scroll, title="CAPTION PREVIEW")
        sec_cap.pack(fill="x", padx=8, pady=(4, 12))
        card_cap = Card(sec_cap.body, padding=8, border=False)
        card_cap.pack(fill="x")

        # Simulated 9:16 caption preview container
        cap_bg = ctk.CTkFrame(card_cap, fg_color="#08090C", corner_radius=T.R_SM, height=64)
        cap_bg.pack(fill="x")
        cap_bg.pack_propagate(False)

        cap_inner = ctk.CTkFrame(cap_bg, fg_color="transparent")
        cap_inner.pack(expand=True)

        self._lbl_cap_prev = ctk.CTkLabel(
            cap_inner,
            text="THIS IS",
            font=font(size=13, weight="bold"),
            text_color="#FFFFFF",
        )
        self._lbl_cap_prev.pack(side="left", padx=2)

        self._lbl_cap_active = ctk.CTkLabel(
            cap_inner,
            text="VIRAL",
            font=font(size=13, weight="bold"),
            text_color="#FFD400",
        )
        self._lbl_cap_active.pack(side="left", padx=2)

        self._lbl_cap_next = ctk.CTkLabel(
            cap_inner,
            text="PACING",
            font=font(size=13, weight="bold"),
            text_color="#FFFFFF",
        )
        self._lbl_cap_next.pack(side="left", padx=2)

    def refresh(self) -> None:
        """Update all sections according to the currently selected clip."""
        clip = self._model.selected_clip
        if not clip:
            self._lbl_header.configure(text="Inspector")
            self._chip_status.set_content("No Selection", kind="neutral")
            self._ring_overall.set_score(0)
            self._bar_text.set(0)
            self._bar_audio.set(0)
            self._bar_visual.set(0)
            self._lbl_score_why.configure(text="No clip selected.")
            self._trans_box.delete("1.0", "end")
            self._fld_start.set_value("")
            self._fld_end.set_value("")
            self._lbl_duration.configure(text="Duration: 0.0s")
            self._chip_dur_status.set_content("N/A", kind="neutral")
            return

        # 1. Header
        self._lbl_header.configure(text=f"Clip #{clip.rank} (ID: {clip.id})")
        self._chip_status.set_content(
            "Approved" if clip.approved else "Rejected",
            kind="ok" if clip.approved else "neutral",
        )

        # 2. Scores
        self._ring_overall.set_score(clip.final_score)
        self._bar_text.set(clip.text_score * 100.0)
        self._bar_audio.set(clip.audio_score * 100.0)
        self._bar_visual.set(clip.visual_score * 100.0)

        # Qualitative explanation
        reasons: list[str] = []
        if clip.text_score >= 0.8:
            reasons.append("Strong hook")
        elif clip.text_score < 0.5:
            reasons.append("Subtle hook")

        if clip.wpm >= 150.0:
            reasons.append(f"Fast pace ({clip.wpm:.0f} WPM)")
        elif clip.wpm <= 120.0:
            reasons.append(f"Calm pace ({clip.wpm:.0f} WPM)")

        if clip.audio_score >= 0.8:
            reasons.append("Strong audio peaks")

        if clip.visual_score >= 0.8:
            reasons.append("Dynamic visuals")

        why_text = " · ".join(reasons) if reasons else "Balanced pacing and energy"
        self._lbl_score_why.configure(text=why_text)

        # 3. Transcript
        self._populate_transcript(clip)

        # 4. Trim Fields
        self._fld_start.set_value(fmt_time(clip.start))
        self._fld_end.set_value(fmt_time(clip.end))
        self._lbl_duration.configure(text=f"Length: {fmt_duration(clip.duration)}")

        is_warn, warn_msg = self._model.check_duration_warning(clip)
        if is_warn:
            self._chip_dur_status.set_content(warn_msg.split()[0], kind="warn")
        else:
            self._chip_dur_status.set_content("Optimal", kind="ok")

        # 5. Captions Preview styling
        cap_style = self._state.settings.export.caption_style
        if cap_style:
            self._lbl_cap_active.configure(text_color=cap_style.highlight_color)
            self._lbl_cap_prev.configure(text_color=cap_style.primary_color)
            self._lbl_cap_next.configure(text_color=cap_style.primary_color)

    def _populate_transcript(self, clip: ScoredClip) -> None:
        self._trans_box.delete("1.0", "end")
        self._word_buttons.clear()

        transcript = self._model.transcript
        if not transcript or transcript.is_empty:
            raw_text = clip.text or clip.hook_text or "No speech detected in this clip."
            self._trans_box.insert("end", raw_text)
            return

        words = transcript.words_between(clip.start, clip.end)
        if not words:
            self._trans_box.insert("end", clip.text or "No words in range.")
            return

        for w in words:
            start_index = self._trans_box.index("insert")
            self._trans_box.insert("end", w.text + " ")
            end_index = self._trans_box.index("insert - 1 c")

            tag_name = f"w_{w.start:.2f}"
            self._trans_box.tag_add(tag_name, start_index, end_index)
            self._trans_box.tag_bind(tag_name, "<Button-1>", lambda _, word=w: self._on_word_clicked(word))

        self._highlight_active_word(self._model.playhead)

    def _on_word_clicked(self, word: Word) -> None:
        self._active_word = word
        self._model.set_playhead(word.start, source="transcript")

    def _highlight_active_word(self, playhead: float) -> None:
        transcript = self._model.transcript
        clip = self._model.selected_clip
        if not transcript or not clip:
            return

        words = transcript.words_between(clip.start, clip.end)
        found_word: Word | None = None
        for w in words:
            if w.start <= playhead <= w.end:
                found_word = w
                break

        if found_word != self._active_word:
            self._active_word = found_word
            self._trans_box.tag_remove("active_word", "1.0", "end")
            if found_word:
                tag_name = f"w_{found_word.start:.2f}"
                self._trans_box.tag_add("active_word", f"{tag_name}.first", f"{tag_name}.last")

    def _snap_start_to_active_word(self) -> None:
        clip = self._model.selected_clip
        if clip and self._active_word:
            self._model.update_clip_trim(clip.id, self._active_word.start, clip.end)

    def _snap_end_to_active_word(self) -> None:
        clip = self._model.selected_clip
        if clip and self._active_word:
            self._model.update_clip_trim(clip.id, clip.start, self._active_word.end)

    def _snap_sentence_start(self) -> None:
        clip = self._model.selected_clip
        if clip:
            snapped = self._model.snap_to_sentence(clip.start, is_end=False)
            self._model.update_clip_trim(clip.id, snapped, clip.end)

    def _snap_sentence_end(self) -> None:
        clip = self._model.selected_clip
        if clip:
            snapped = self._model.snap_to_sentence(clip.end, is_end=True)
            self._model.update_clip_trim(clip.id, clip.start, snapped)

    def _apply_time_entries(self) -> None:
        clip = self._model.selected_clip
        if not clip:
            return
        s_txt = self._fld_start.get_value().strip()
        e_txt = self._fld_end.get_value().strip()

        s_val = parse_time(s_txt)
        e_val = parse_time(e_txt)

        if s_val is None or s_val < 0:
            self._fld_start.set_error("Invalid timestamp")
            return
        else:
            self._fld_start.set_error(None)

        if e_val is None or e_val <= s_val:
            self._fld_end.set_error("End must be after start")
            return
        else:
            self._fld_end.set_error(None)

        self._model.update_clip_trim(clip.id, s_val, e_val)

    def _revert_clip(self) -> None:
        clip = self._model.selected_clip
        if clip:
            self._model.revert_clip(clip.id)

    def _on_model_event(self, event: str, data: Any) -> None:
        if event in ("select", "clips", "all"):
            self.refresh()
        elif event == "edit":
            self.refresh()
        elif event == "playhead":
            t = data.get("t", self._model.playhead) if isinstance(data, dict) else self._model.playhead
            self._highlight_active_word(t)
