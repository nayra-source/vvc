from __future__ import annotations

from typing import Any
import customtkinter as ctk

from vvc.analysis.text import OllamaClient
from vvc.core.events import (
    DoneEvent,
    ErrorEvent,
    Event,
    ProgressEvent,
)
from vvc.core.pipeline import make_analysis_task, make_rank_task
from vvc.gui.state import AppState
from vvc.gui.theme import T, font
from vvc.gui.widgets import (
    Button,
    Card,
    Chip,
    Dialog,
    LabeledField,
    PanelHost,
    SegmentedControl,
    Slider,
    Stepper,
    Toggle,
)
from vvc.models import AnalysisResult, ScoredClip


class AnalysisPanel(ctk.CTkFrame):
    """Viral clip detection, multi-modal scoring, and candidate ranking workspace."""

    def __init__(self, master: Any, state: AppState, host: PanelHost) -> None:
        super().__init__(master, fg_color="transparent")
        self._state = state
        self._host = host

        # Track settings snapshot for detecting changes needing re-rank
        self._last_ranked_settings: tuple[float, float, int, int] | None = None

        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)

        # Main scrollable canvas container
        self._scroll = ctk.CTkScrollableFrame(self, fg_color="transparent")
        self._scroll.grid(row=0, column=0, sticky="nsew", padx=0, pady=0)
        self._scroll.grid_columnconfigure((0, 1), weight=1, uniform="analysis_cols")

        # =====================================================================
        # LEFT COLUMN: Grouped Settings Cards
        # =====================================================================
        left_col = ctk.CTkFrame(self._scroll, fg_color="transparent")
        left_col.grid(row=0, column=0, sticky="nsew", padx=(16, 8), pady=16)

        # ---------------------------------------------------- Card 1: Clip Length
        card_dur = Card(left_col, padding=16)
        card_dur.pack(fill="x", pady=(0, 12))

        ctk.CTkLabel(
            card_dur,
            text="Clip Length",
            font=font(size=14, weight="bold"),
            text_color=T.TEXT,
        ).pack(anchor="w", pady=(0, 4))
        ctk.CTkLabel(
            card_dur,
            text="Choose how long each generated clip should be.",
            font=font(size=11),
            text_color=T.TEXT_DIM,
        ).pack(anchor="w", pady=(0, 10))

        # Preset Chips Row (even 5-column responsive grid)
        row_presets = ctk.CTkFrame(card_dur, fg_color="transparent")
        row_presets.pack(fill="x", pady=(0, 12))

        presets = [
            ("15–30s", 15, 30),
            ("20–30s", 20, 30),
            ("30–50s", 30, 50),
            ("45–60s", 45, 60),
            ("60–90s", 60, 90),
        ]
        for idx, (label, mn, mx) in enumerate(presets):
            row_presets.grid_columnconfigure(idx, weight=1, uniform="dur_presets")
            Button(
                row_presets,
                text=label,
                variant="secondary",
                size="sm",
                command=lambda mn=mn, mx=mx: self._apply_duration_preset(mn, mx),
            ).grid(row=0, column=idx, sticky="ew", padx=(0 if idx == 0 else 3, 0 if idx == len(presets) - 1 else 3))

        # Steppers Row: Min & Max
        row_steppers = ctk.CTkFrame(card_dur, fg_color="transparent")
        row_steppers.pack(fill="x")

        box_min = ctk.CTkFrame(row_steppers, fg_color="transparent")
        box_min.pack(side="left", fill="x", expand=True, padx=(0, 6))
        ctk.CTkLabel(box_min, text="Min Length (sec)", font=font(size=11, weight="bold"), text_color=T.TEXT_DIM).pack(
            anchor="w", pady=(0, 4)
        )
        self._stepper_min = Stepper(
            box_min,
            value=int(self._state.settings.analysis.min_duration),
            min_val=5,
            max_val=180,
            step=5,
            command=self._on_min_duration_changed,
        )
        self._stepper_min.pack(fill="x")

        box_max = ctk.CTkFrame(row_steppers, fg_color="transparent")
        box_max.pack(side="left", fill="x", expand=True, padx=(6, 0))
        ctk.CTkLabel(box_max, text="Max Length (sec)", font=font(size=11, weight="bold"), text_color=T.TEXT_DIM).pack(
            anchor="w", pady=(0, 4)
        )
        self._stepper_max = Stepper(
            box_max,
            value=int(self._state.settings.analysis.max_duration),
            min_val=10,
            max_val=300,
            step=5,
            command=self._on_max_duration_changed,
        )
        self._stepper_max.pack(fill="x")

        # ---------------------------------------------------- Card 2: Selection & Ranking
        card_sel = Card(left_col, padding=16)
        card_sel.pack(fill="x", pady=(0, 12))

        ctk.CTkLabel(
            card_sel,
            text="Clip Selection",
            font=font(size=14, weight="bold"),
            text_color=T.TEXT,
        ).pack(anchor="w", pady=(0, 4))
        ctk.CTkLabel(
            card_sel,
            text="Choose how many top clips to keep and the minimum score.",
            font=font(size=11),
            text_color=T.TEXT_DIM,
        ).pack(anchor="w", pady=(0, 10))

        # Top N Stepper
        row_topn = ctk.CTkFrame(card_sel, fg_color="transparent")
        row_topn.pack(fill="x", pady=(0, 10))
        ctk.CTkLabel(row_topn, text="Max Clips", font=font(size=12, weight="bold"), text_color=T.TEXT).pack(
            side="left"
        )
        self._stepper_topn = Stepper(
            row_topn,
            value=int(self._state.settings.analysis.top_n),
            min_val=1,
            max_val=100,
            step=5,
            command=self._on_topn_changed,
        )
        self._stepper_topn.pack(side="right")

        # Minimum Score Slider
        self._slider_score = Slider(
            card_sel,
            label="Minimum Score",
            from_=0,
            to=100,
            value=float(self._state.settings.analysis.min_score),
            steps=100,
            unit=" / 100",
            fmt="{:.0f}",
            command=self._on_min_score_changed,
        )
        self._slider_score.pack(fill="x", pady=(4, 0))

        ctk.CTkLabel(
            card_sel,
            text="Clips below this score are hidden.",
            font=font(size=11),
            text_color=T.TEXT_FAINT,
        ).pack(anchor="w", pady=(4, 0))

        # ---------------------------------------------------- Card 3: Speech & Captions
        card_trans = Card(left_col, padding=16)
        card_trans.pack(fill="x", pady=(0, 12))

        ctk.CTkLabel(
            card_trans,
            text="Speech & Captions",
            font=font(size=14, weight="bold"),
            text_color=T.TEXT,
        ).pack(anchor="w", pady=(0, 4))
        ctk.CTkLabel(
            card_trans,
            text="Finds spoken hooks and creates accurate caption timing.",
            font=font(size=11),
            text_color=T.TEXT_DIM,
        ).pack(anchor="w", pady=(0, 10))

        # Model selector chips
        ctk.CTkLabel(card_trans, text="Recognition Quality", font=font(size=11, weight="bold"), text_color=T.TEXT_DIM).pack(
            anchor="w", pady=(0, 4)
        )
        self._seg_whisper = SegmentedControl(
            card_trans,
            values=["tiny", "base", "small", "medium", "large-v3"],
            current=self._state.settings.analysis.whisper_model,
            command=self._on_whisper_changed,
            height=30,
        )
        self._seg_whisper.pack(fill="x", pady=(0, 6))

        whisper_hints = {
            "tiny": "Fastest · Best for quick previews.",
            "base": "Balanced speed and accuracy (Recommended).",
            "small": "High accuracy · Great for varied accents.",
            "medium": "Very high accuracy · Uses more memory.",
            "large-v3": "Highest accuracy · Slowest processing.",
        }
        self._lbl_whisper_hint = ctk.CTkLabel(
            card_trans,
            text=whisper_hints.get(self._state.settings.analysis.whisper_model, ""),
            font=font(size=11),
            text_color=T.TEXT_DIM,
            wraplength=380,
            justify="left",
        )
        self._lbl_whisper_hint.pack(anchor="w", pady=(0, 10))

        # Language Selector
        row_lang = ctk.CTkFrame(card_trans, fg_color="transparent")
        row_lang.pack(fill="x", pady=(0, 4))
        ctk.CTkLabel(row_lang, text="Language", font=font(size=12, weight="bold"), text_color=T.TEXT).pack(
            anchor="w", pady=(0, 4)
        )
        self._seg_lang = SegmentedControl(
            row_lang,
            values=["auto", "en", "es", "fr", "de", "hi"],
            current=self._state.settings.analysis.language or "auto",
            command=self._on_lang_changed,
            height=28,
        )
        self._seg_lang.pack(fill="x")

        # ---------------------------------------------------- Card 4: Smart Hook AI (Optional)
        card_ollama = Card(left_col, padding=16)
        card_ollama.pack(fill="x", pady=(0, 12))

        ctk.CTkLabel(
            card_ollama,
            text="Smart Hook AI (Optional)",
            font=font(size=14, weight="bold"),
            text_color=T.TEXT,
        ).pack(anchor="w", pady=(0, 4))

        self._toggle_ollama = Toggle(
            card_ollama,
            label="Use Local AI Assistant (Ollama)",
            helper="Optional: connect a local Ollama model to evaluate spoken hooks.",
            checked=self._state.settings.analysis.use_llm,
            command=self._on_ollama_toggled,
        )
        self._toggle_ollama.pack(fill="x", pady=(0, 8))

        # Model and URL fields
        self._field_ollama_model = LabeledField(
            card_ollama,
            label="Model",
            value=self._state.settings.analysis.ollama_model,
            placeholder="llama3, mistral, or phi3...",
        )
        self._field_ollama_model.pack(fill="x", pady=(0, 8))
        self._field_ollama_model.entry.bind("<FocusOut>", self._on_ollama_fields_changed)

        row_ol_url = ctk.CTkFrame(card_ollama, fg_color="transparent")
        row_ol_url.pack(fill="x", pady=(0, 8))

        self._field_ollama_url = LabeledField(
            row_ol_url,
            label="Server URL",
            value=self._state.settings.analysis.ollama_url,
            placeholder="http://localhost:11434",
            width=220,
        )
        self._field_ollama_url.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self._field_ollama_url.entry.bind("<FocusOut>", self._on_ollama_fields_changed)

        btn_test_ol = Button(
            row_ol_url,
            text="Test Connection",
            variant="secondary",
            size="sm",
            command=self._test_ollama_connection,
        )
        btn_test_ol.pack(side="right", pady=(20, 0))

        self._chip_ollama_status = Chip(card_ollama, text="Not tested", kind="neutral")
        self._chip_ollama_status.pack(anchor="w", pady=(2, 0))

        # ---------------------------------------------------- Card 5: Saved Scan Cache
        card_cache = Card(left_col, padding=16)
        card_cache.pack(fill="x", pady=(0, 16))

        row_c_hdr = ctk.CTkFrame(card_cache, fg_color="transparent")
        row_c_hdr.pack(fill="x")
        ctk.CTkLabel(row_c_hdr, text="Saved Scan Data", font=font(size=14, weight="bold"), text_color=T.TEXT).pack(
            side="left"
        )
        self._lbl_cache_size = ctk.CTkLabel(
            row_c_hdr,
            text=self._format_cache_size(),
            font=font(size=12, mono=True),
            text_color=T.TEXT_DIM,
        )
        self._lbl_cache_size.pack(side="right")

        ctk.CTkLabel(
            card_cache,
            text="Keeps scanned speech and visual data locally so re-ranking is instant.",
            font=font(size=11),
            text_color=T.TEXT_DIM,
            wraplength=380,
            justify="left",
        ).pack(anchor="w", pady=(4, 10))

        Button(
            card_cache,
            text="Clear Saved Data",
            variant="ghost",
            icon_name="trash",
            command=self._clear_cache,
            size="sm",
        ).pack(anchor="w")

        # =====================================================================
        # RIGHT COLUMN: Run Area, Progress, Summary & Highlights
        # =====================================================================
        right_col = ctk.CTkFrame(self._scroll, fg_color="transparent")
        right_col.grid(row=0, column=1, sticky="nsew", padx=(8, 16), pady=16)

        # ---------------------------------------------------- Action Bar & Re-rank Notification
        card_actions = Card(right_col, padding=16)
        card_actions.pack(fill="x", pady=(0, 12))

        row_main_btns = ctk.CTkFrame(card_actions, fg_color="transparent")
        row_main_btns.pack(fill="x")

        self._btn_analyze = Button(
            row_main_btns,
            text="Find Clips",
            variant="primary",
            icon_name="wand",
            size="lg",
            command=self._start_analysis,
        )
        self._btn_analyze.pack(side="left", padx=(0, 8))

        self._btn_cancel = Button(
            row_main_btns,
            text="Cancel",
            variant="secondary",
            size="lg",
            command=self._cancel,
        )
        self._btn_cancel.pack(side="left", padx=(0, 8))
        self._btn_cancel.configure(state="disabled")

        # Amber Re-rank notification bar
        self._frame_rerank = ctk.CTkFrame(card_actions, fg_color="transparent")
        chip_changed = Chip(self._frame_rerank, text="Settings Changed", kind="warn", icon_name="warning")
        chip_changed.pack(side="left", padx=(0, 8))

        self._btn_rerank = Button(
            self._frame_rerank,
            text="Update Clip Ranking",
            variant="secondary",
            icon_name="refresh",
            size="sm",
            command=self._rerank,
        )
        self._btn_rerank.pack(side="left")

        # ---------------------------------------------------- Multi-stage Progress Stepper
        card_stages = Card(right_col, padding=16)
        card_stages.pack(fill="x", pady=(0, 12))

        ctk.CTkLabel(card_stages, text="Scan Progress", font=font(size=14, weight="bold"), text_color=T.TEXT).pack(
            anchor="w", pady=(0, 10)
        )

        # 5 Pipeline Stages laid out cleanly across 2 rows to prevent horizontal clipping
        self._stage_names = [
            ("probe", "1. Read Video"),
            ("audio_extract", "2. Audio"),
            ("transcribe", "3. Speech & Faces"),
            ("audio_features", "4. Energy"),
            ("rank", "5. Rank Clips"),
        ]
        self._stage_chips: dict[str, Chip] = {}

        row_chips_top = ctk.CTkFrame(card_stages, fg_color="transparent")
        row_chips_top.pack(fill="x", pady=(0, 6))
        row_chips_bot = ctk.CTkFrame(card_stages, fg_color="transparent")
        row_chips_bot.pack(fill="x", pady=(0, 12))

        for idx, (key, title) in enumerate(self._stage_names):
            target_row = row_chips_top if idx < 3 else row_chips_bot
            chip = Chip(target_row, text=title, kind="neutral")
            chip.pack(side="left", padx=(0, 6))
            self._stage_chips[key] = chip

        # Overall Progress Bar and ETA Readout
        row_prog = ctk.CTkFrame(card_stages, fg_color="transparent")
        row_prog.pack(fill="x", pady=(0, 4))

        self._lbl_status = ctk.CTkLabel(
            row_prog,
            text="Ready to analyze",
            font=font(size=12, weight="bold"),
            text_color=T.TEXT,
        )
        self._lbl_status.pack(side="left")

        self._lbl_eta = ctk.CTkLabel(
            row_prog,
            text="",
            font=font(size=12, mono=True),
            text_color=T.TEXT_DIM,
        )
        self._lbl_eta.pack(side="right")

        self._prog_bar = ctk.CTkProgressBar(
            card_stages,
            height=8,
            corner_radius=4,
            fg_color=T.RAISED,
            progress_color=T.ACCENT,
        )
        self._prog_bar.set(0.0)
        self._prog_bar.pack(fill="x", pady=(4, 0))

        # ---------------------------------------------------- Highlights Counters
        card_findings = Card(right_col, padding=16)
        card_findings.pack(fill="x", pady=(0, 12))

        ctk.CTkLabel(card_findings, text="Detected Highlights", font=font(size=14, weight="bold"), text_color=T.TEXT).pack(
            anchor="w", pady=(0, 10)
        )

        row_counts = ctk.CTkFrame(card_findings, fg_color="transparent")
        row_counts.pack(fill="x")

        # Metric 1: Words
        box_words = ctk.CTkFrame(row_counts, fg_color=T.RAISED, corner_radius=T.R_SM)
        box_words.pack(side="left", fill="x", expand=True, padx=(0, 6), pady=4)
        self._lbl_count_words = ctk.CTkLabel(
            box_words, text="—", font=font(size=20, weight="bold", mono=True), text_color=T.TEXT
        )
        self._lbl_count_words.pack(pady=(10, 2))
        ctk.CTkLabel(box_words, text="Words", font=font(size=11), text_color=T.TEXT_DIM).pack(pady=(0, 10))

        # Metric 2: Audio Peaks
        box_cuts = ctk.CTkFrame(row_counts, fg_color=T.RAISED, corner_radius=T.R_SM)
        box_cuts.pack(side="left", fill="x", expand=True, padx=3, pady=4)
        self._lbl_count_cuts = ctk.CTkLabel(
            box_cuts, text="—", font=font(size=20, weight="bold", mono=True), text_color=T.TEXT
        )
        self._lbl_count_cuts.pack(pady=(10, 2))
        ctk.CTkLabel(box_cuts, text="Audio Peaks", font=font(size=11), text_color=T.TEXT_DIM).pack(pady=(0, 10))

        # Metric 3: Faces
        box_faces = ctk.CTkFrame(row_counts, fg_color=T.RAISED, corner_radius=T.R_SM)
        box_faces.pack(side="left", fill="x", expand=True, padx=(6, 0), pady=4)
        self._lbl_count_faces = ctk.CTkLabel(
            box_faces, text="—", font=font(size=20, weight="bold", mono=True), text_color=T.TEXT
        )
        self._lbl_count_faces.pack(pady=(10, 2))
        ctk.CTkLabel(box_faces, text="Faces Detected", font=font(size=11), text_color=T.TEXT_DIM).pack(pady=(0, 10))

        # ---------------------------------------------------- Completion Summary Card
        self._card_summary = Card(right_col, padding=16)
        # Hidden initially until completion

        row_sum_hdr = ctk.CTkFrame(self._card_summary, fg_color="transparent")
        row_sum_hdr.pack(fill="x", pady=(0, 8))

        ctk.CTkLabel(
            row_sum_hdr,
            text="Clips Ready",
            font=font(size=15, weight="bold"),
            text_color=T.OK,
        ).pack(side="left")

        self._btn_open_review = Button(
            row_sum_hdr,
            text="Review Clips →",
            variant="primary",
            command=lambda: self._host.show_tab("3 · Review"),
            size="md",
        )
        self._btn_open_review.pack(side="right")

        self._lbl_summary_desc = ctk.CTkLabel(
            self._card_summary,
            text="",
            font=font(size=12),
            text_color=T.TEXT,
            justify="left",
        )
        self._lbl_summary_desc.pack(anchor="w", pady=(0, 4))

    # ------------------------------------------------------------------------
    # State & Settings Callbacks
    # ------------------------------------------------------------------------
    def _apply_duration_preset(self, mn: int, mx: int) -> None:
        self._stepper_min.set(mn)
        self._stepper_max.set(mx)
        self._state.settings.analysis.min_duration = float(mn)
        self._state.settings.analysis.max_duration = float(mx)
        self._host.save_settings()
        self._check_rerank_status()

    def _on_min_duration_changed(self, val: int) -> None:
        if val > self._stepper_max.get():
            self._stepper_max.set(val + 5)
            self._state.settings.analysis.max_duration = float(val + 5)
        self._state.settings.analysis.min_duration = float(val)
        self._host.save_settings()
        self._check_rerank_status()

    def _on_max_duration_changed(self, val: int) -> None:
        if val < self._stepper_min.get():
            self._stepper_min.set(max(5, val - 5))
            self._state.settings.analysis.min_duration = float(max(5, val - 5))
        self._state.settings.analysis.max_duration = float(val)
        self._host.save_settings()
        self._check_rerank_status()

    def _on_topn_changed(self, val: int) -> None:
        self._state.settings.analysis.top_n = val
        self._host.save_settings()
        self._check_rerank_status()

    def _on_min_score_changed(self, val: float) -> None:
        self._state.settings.analysis.min_score = int(round(val))
        self._host.save_settings()
        self._check_rerank_status()

    def _on_whisper_changed(self, val: str) -> None:
        self._state.settings.analysis.whisper_model = val
        self._host.save_settings()
        whisper_hints = {
            "tiny": "Fastest · Best for quick previews.",
            "base": "Balanced speed and accuracy (Recommended).",
            "small": "High accuracy · Great for varied accents.",
            "medium": "Very high accuracy · Uses more memory.",
            "large-v3": "Highest accuracy · Slowest processing.",
        }
        self._lbl_whisper_hint.configure(text=whisper_hints.get(val, ""))

    def _on_lang_changed(self, val: str) -> None:
        self._state.settings.analysis.language = None if val == "auto" else val
        self._host.save_settings()

    def _on_ollama_toggled(self, checked: bool) -> None:
        self._state.settings.analysis.use_llm = checked
        self._host.save_settings()

    def _on_ollama_fields_changed(self, _e: Any = None) -> None:
        m = self._field_ollama_model.get_value().strip()
        u = self._field_ollama_url.get_value().strip()
        if m:
            self._state.settings.analysis.ollama_model = m
        if u:
            self._state.settings.analysis.ollama_url = u
        self._host.save_settings()

    def _test_ollama_connection(self) -> None:
        self._on_ollama_fields_changed()
        client = OllamaClient(
            url=self._state.settings.analysis.ollama_url,
            model=self._state.settings.analysis.ollama_model,
            log=lambda _m: None,
        )
        if client.available():
            self._chip_ollama_status.set_content("Connected ✓", kind="ok")
            Dialog.show_info(
                self,
                "Connected",
                f"Connected to local Ollama server.\nModel: {self._state.settings.analysis.ollama_model}",
            )
        else:
            self._chip_ollama_status.set_content("Offline ✗", kind="danger")
            Dialog.show_error(
                self,
                "Connection Failed",
                f"Could not connect to Ollama at {self._state.settings.analysis.ollama_url}.\nEnsure the Ollama app is running on this computer.",
            )

    def _format_cache_size(self) -> str:
        b = self._state.cache.size_bytes()
        if b < 1024 * 1024:
            return f"{b / 1024:.1f} KB"
        return f"{b / (1024 * 1024):.1f} MB"

    def _clear_cache(self) -> None:
        if Dialog.ask_yes_no(
            self,
            "Clear Saved Data",
            "Delete saved scan results? You will need to re-scan videos if you change transcription settings.",
        ):
            n = self._state.cache.clear_all()
            self._lbl_cache_size.configure(text=self._format_cache_size())
            Dialog.show_info(self, "Cleared", f"Removed {n} saved scan file(s).")

    def _check_rerank_status(self) -> None:
        if self._state.analysis is None:
            self._frame_rerank.pack_forget()
            return

        current_params = (
            self._state.settings.analysis.min_duration,
            self._state.settings.analysis.max_duration,
            self._state.settings.analysis.top_n,
            self._state.settings.analysis.min_score,
        )
        if self._last_ranked_settings is not None and current_params != self._last_ranked_settings:
            self._frame_rerank.pack(fill="x", pady=(12, 0))
        else:
            self._frame_rerank.pack_forget()

    # ------------------------------------------------------------------------
    # Execution Triggers
    # ------------------------------------------------------------------------
    def _start_analysis(self, force: bool = False) -> None:
        if self._state.video is None:
            Dialog.show_error(self, "No Video", "Please open a video first.")
            return
        if self._state.hw is None:
            Dialog.show_error(self, "Please Wait", "Checking system capabilities...")
            return

        self._on_ollama_fields_changed()
        self._frame_rerank.pack_forget()
        self._card_summary.pack_forget()
        self._reset_stage_indicators()
        self._lbl_status.configure(text="Analyzing video...")
        self._prog_bar.set(0.0)

        task = make_analysis_task(
            video_path=self._state.video.path,
            settings=self._state.settings.analysis,
            hw=self._state.hw,
            dirs=self._state.dirs,
            cache=self._state.cache,
            force=force,
        )
        self._host.start_task("analyze", task)
        self.refresh()

    def _rerank(self) -> None:
        if self._state.analysis is None or self._state.hw is None:
            return
        self._frame_rerank.pack_forget()
        self._lbl_status.configure(text="Updating clip ranking...")
        self._stage_chips["rank"].set_content("5. Rank Clips", kind="accent")

        task = make_rank_task(
            result=self._state.analysis,
            settings=self._state.settings.analysis,
            hw=self._state.hw,
            dirs=self._state.dirs,
        )
        self._host.start_task("rank", task)
        self.refresh()

    def _cancel(self) -> None:
        self._host.cancel_task()

    def _reset_stage_indicators(self) -> None:
        for key, title in self._stage_names:
            self._stage_chips[key].set_content(title, kind="neutral")

    # ------------------------------------------------------------------------
    # Pipeline Event Handling
    # ------------------------------------------------------------------------
    def on_event(self, event: Event) -> None:
        if isinstance(event, ProgressEvent):
            self._prog_bar.set(max(0.0, min(1.0, event.fraction)))
            self._lbl_status.configure(text=event.message)
            if event.eta_s is not None and event.eta_s > 0:
                m, s = divmod(int(round(event.eta_s)), 60)
                self._lbl_eta.configure(text=f"ETA {m:02d}:{s:02d}")
            else:
                self._lbl_eta.configure(text="")

            # Highlight active stage chip
            curr_stage = event.stage
            for key, title in self._stage_names:
                if key == curr_stage:
                    self._stage_chips[key].set_content(title, kind="accent")
                elif key in ("probe", "audio_extract") and event.fraction > 0.05:
                    self._stage_chips[key].set_content(title, kind="ok")

        elif isinstance(event, DoneEvent):
            if event.kind == "analyze":
                if not event.cancelled and isinstance(event.payload, tuple) and len(event.payload) == 2:
                    res, clips = event.payload
                    if isinstance(res, AnalysisResult) and isinstance(clips, list):
                        self._state.analysis = res
                        self._state.clips = [c for c in clips if isinstance(c, ScoredClip)]
                        self._last_ranked_settings = (
                            self._state.settings.analysis.min_duration,
                            self._state.settings.analysis.max_duration,
                            self._state.settings.analysis.top_n,
                            self._state.settings.analysis.min_score,
                        )
                        self._update_findings_counters(res)
                        self._show_completion_summary()
                for key, title in self._stage_names:
                    self._stage_chips[key].set_content(title, kind="ok")
                self.refresh()

            elif event.kind == "rank":
                if not event.cancelled and isinstance(event.payload, list):
                    self._state.clips = [c for c in event.payload if isinstance(c, ScoredClip)]
                    self._last_ranked_settings = (
                        self._state.settings.analysis.min_duration,
                        self._state.settings.analysis.max_duration,
                        self._state.settings.analysis.top_n,
                        self._state.settings.analysis.min_score,
                    )
                    self._show_completion_summary()
                self._stage_chips["rank"].set_content("5. Rank Clips", kind="ok")
                self.refresh()

        elif isinstance(event, ErrorEvent):
            self._lbl_status.configure(text="Scan failed")
            Dialog.show_error(self, "Analysis Failed", event.message)
            self.refresh()

    def _update_findings_counters(self, res: AnalysisResult) -> None:
        n_words = sum(len(seg.words) for seg in res.transcript.segments)
        self._lbl_count_words.configure(text=str(n_words))

        n_spikes = int(res.audio.spikes.sum()) if res.audio.spikes.size > 0 else 0
        self._lbl_count_cuts.configure(text=str(n_spikes))

        n_faces = int((res.visual.face_w > 0).sum()) if res.visual.face_w.size > 0 else 0
        self._lbl_count_faces.configure(text=str(n_faces))

    def _show_completion_summary(self) -> None:
        n_clips = len(self._state.clips)
        top_score = max((c.final_score for c in self._state.clips), default=0)
        self._lbl_summary_desc.configure(
            text=f"Found {n_clips} highlight clip(s) ready for review.\nTop score: {top_score} / 100"
        )
        self._card_summary.pack(fill="x", pady=(0, 12))

    def refresh(self) -> None:
        busy = self._state.busy()
        has_video = self._state.video is not None
        has_analysis = self._state.analysis is not None

        self._btn_analyze.configure(state="normal" if has_video and not busy else "disabled")
        self._btn_cancel.configure(state="normal" if busy else "disabled")
        self._seg_whisper.set_enabled(not busy)
        self._seg_lang.set_enabled(not busy)
        self._lbl_cache_size.configure(text=self._format_cache_size())

        if has_analysis and self._state.analysis:
            self._update_findings_counters(self._state.analysis)
        self._check_rerank_status()
