"""Timeline Panel (bottom tk.Canvas).

Full interactive multi-track canvas editor:
- Downsampled RMS dB audio waveform envelope with pixel-column caching.
- Loudness spike indicators & scene cut markers.
- Speech coverage strip from transcript words.
- Draggable clip bands colored by viral score_color (approved = solid, rejected = faint).
- Edge drag handles with word/scene-cut snapping (8px threshold; Shift = free drag).
- Body drag to slide clips without changing duration.
- Playhead scrub with canvas.coords() updates for 60fps responsiveness.
- Adaptive time ruler with dynamic tick marks and mouse hover timecode tooltip.
- Smooth mouse-wheel zooming (Ctrl/Cmd) centered on cursor and panning.
- Top minimap overview track.
"""
from __future__ import annotations

import math
import tkinter as tk
from typing import Any
import customtkinter as ctk
import numpy as np

from vvc.gui.review_model import ReviewModel
from vvc.gui.state import AppState
from vvc.gui.theme import T, UI_FONT, font, score_color
from vvc.platform_utils import fmt_time


class TimelinePanel(ctk.CTkFrame):
    """Bottom timeline canvas editor for video trimming, waveform, and playhead scrubbing."""

    def __init__(
        self,
        master: Any,
        model: ReviewModel,
        state: AppState,
        **kwargs: Any,
    ) -> None:
        super().__init__(master, fg_color=T.SURFACE, height=140, corner_radius=0, **kwargs)
        self.pack_propagate(False)
        self._model = model
        self._state = state

        # Viewport window [view_start, view_end] in seconds
        self._view_start: float = 0.0
        self._view_end: float = 1.0  # initialized on set_data

        # Interaction state
        self._drag_mode: str | None = None  # "scrub" | "trim_left" | "trim_right" | "slide" | "minimap"
        self._drag_clip_id: int | None = None
        self._drag_start_x: float = 0.0
        self._drag_orig_s: float = 0.0
        self._drag_orig_e: float = 0.0

        # Cached downsampled waveform
        self._cached_waveform_w: int = -1
        self._cached_waveform_range: tuple[float, float] = (-1.0, -1.0)
        self._cached_peaks: list[tuple[int, float, float]] = []

        self._build_ui()
        self._unsubscribe = self._model.subscribe(self._on_model_event)

    def destroy(self) -> None:
        if hasattr(self, "_unsubscribe") and self._unsubscribe:
            self._unsubscribe()
        super().destroy()

    def _build_ui(self) -> None:
        # Hover timecode label in top corner
        self._hover_info = ctk.CTkLabel(
            self,
            text="",
            font=font(size=10, mono=True),
            text_color=T.TEXT_DIM,
            fg_color=T.RAISED,
            corner_radius=4,
            height=18,
        )

        self._canvas = tk.Canvas(
            self,
            bg=T.BG,
            highlightthickness=0,
            borderwidth=0,
            cursor="arrow",
        )
        self._canvas.pack(fill="both", expand=True)

        self._canvas.bind("<Configure>", self._on_configure)
        self._canvas.bind("<Button-1>", self._on_mouse_down)
        self._canvas.bind("<B1-Motion>", self._on_mouse_drag)
        self._canvas.bind("<ButtonRelease-1>", self._on_mouse_up)
        self._canvas.bind("<Motion>", self._on_mouse_move)
        self._canvas.bind("<Leave>", self._on_mouse_leave)
        self._canvas.bind("<Double-Button-1>", self._on_double_click)

        # Mouse wheel bindings for zooming & panning
        self._canvas.bind("<MouseWheel>", self._on_mouse_wheel)
        self._canvas.bind("<Shift-MouseWheel>", self._on_shift_mouse_wheel)
        self._canvas.bind("<Button-4>", lambda e: self._zoom_delta(1.2, e.x))
        self._canvas.bind("<Button-5>", lambda e: self._zoom_delta(0.8, e.x))

    def _on_configure(self, event: tk.Event) -> None:
        if self._view_end <= self._view_start:
            self._view_start = 0.0
            self._view_end = max(1.0, self._model.duration)
        self.redraw_all()

    # ------------------------------------------------ Coordinate Conversions
    def _t_to_x(self, t: float) -> float:
        w = self._canvas.winfo_width()
        span = max(0.001, self._view_end - self._view_start)
        return (t - self._view_start) / span * w

    def _x_to_t(self, x: float) -> float:
        w = max(1, self._canvas.winfo_width())
        span = max(0.001, self._view_end - self._view_start)
        return self._view_start + (x / w) * span

    def _minimap_t_to_x(self, t: float) -> float:
        w = self._canvas.winfo_width()
        dur = max(0.001, self._model.duration)
        return (t / dur) * w

    def _minimap_x_to_t(self, x: float) -> float:
        w = max(1, self._canvas.winfo_width())
        dur = max(0.001, self._model.duration)
        return (x / w) * dur

    # ------------------------------------------------ Drawing Layers
    def redraw_all(self) -> None:
        """Full redraw of all background and foreground timeline elements."""
        w = self._canvas.winfo_width()
        h = self._canvas.winfo_height()
        if w < 50 or h < 50:
            return

        self._canvas.delete("all")

        # 1. Minimap Row [0..14]
        self._draw_minimap(w)

        # 2. Time Ruler [15..34]
        self._draw_ruler(w)

        # 3. Waveform / Envelope [36..76]
        self._draw_waveform(w)

        # 4. Scene Cuts
        self._draw_scene_cuts(w, h)

        # 5. Speech Coverage Strip [78..84]
        self._draw_speech_coverage(w)

        # 6. Clip Bands [86..122]
        self._draw_clip_bands(w)

        # 7. Playhead
        self._draw_playhead(h)

    def _draw_minimap(self, w: int) -> None:
        self._canvas.create_rectangle(0, 0, w, 14, fill=T.SURFACE, outline=T.BORDER, width=1, tags="minimap")
        # Draw all clips in mini format
        for clip in self._model.clips:
            mx0 = max(0, self._minimap_t_to_x(clip.start))
            mx1 = min(w, self._minimap_t_to_x(clip.end))
            col = score_color(clip.final_score) if clip.approved else T.BORDER
            self._canvas.create_rectangle(mx0, 2, mx1, 12, fill=col, outline="", tags="minimap")

        # Viewport highlighted window
        vx0 = max(0, self._minimap_t_to_x(self._view_start))
        vx1 = min(w, self._minimap_t_to_x(self._view_end))
        self._canvas.create_rectangle(
            vx0, 0, vx1, 14, fill="", outline=T.ACCENT, width=1.5, tags="minimap_window"
        )

    def _draw_ruler(self, w: int) -> None:
        span = max(0.001, self._view_end - self._view_start)
        px_per_sec = w / span

        # Adaptive tick steps
        if px_per_sec > 80:
            step = 0.5
        elif px_per_sec > 40:
            step = 1.0
        elif px_per_sec > 15:
            step = 5.0
        elif px_per_sec > 5:
            step = 10.0
        elif px_per_sec > 1:
            step = 30.0
        else:
            step = 60.0

        t_start = math.floor(self._view_start / step) * step
        t_curr = t_start
        while t_curr <= self._view_end:
            if t_curr >= self._view_start:
                x = self._t_to_x(t_curr)
                is_major = (t_curr % (step * 5) == 0) or (t_curr == 0.0)
                tick_h = 10 if is_major else 5
                self._canvas.create_line(x, 34 - tick_h, x, 34, fill=T.BORDER_STRONG, width=1, tags="ruler")
                if is_major and x < w - 40:
                    self._canvas.create_text(
                        x + 2,
                        22,
                        text=fmt_time(t_curr).split(".")[0],
                        font=(UI_FONT, 9),
                        fill=T.TEXT_DIM,
                        anchor="w",
                        tags="ruler",
                    )
            t_curr += step

    def _draw_waveform(self, w: int) -> None:
        y_top = 36
        y_bot = 76
        y_mid = (y_top + y_bot) / 2.0
        half_h = (y_bot - y_top) / 2.0

        self._canvas.create_rectangle(0, y_top, w, y_bot, fill="#0A0C0F", outline=T.BORDER, width=1, tags="env")

        analysis = self._state.analysis
        if not analysis or not analysis.audio or len(analysis.audio.rms_db) == 0:
            return

        audio = analysis.audio
        hop = audio.hop_s
        span = self._view_end - self._view_start

        # Check cache
        if self._cached_waveform_w != w or self._cached_waveform_range != (self._view_start, self._view_end):
            self._cached_peaks = []
            sec_per_px = span / max(1, w)

            for col in range(w):
                t0 = self._view_start + col * sec_per_px
                t1 = t0 + sec_per_px
                i0 = max(0, int(t0 / hop))
                i1 = min(len(audio.rms_db), max(i0 + 1, int(t1 / hop)))
                if i0 < len(audio.rms_db):
                    chunk = audio.rms_db[i0:i1]
                    peak_db = float(np.max(chunk)) if len(chunk) > 0 else -60.0
                    # Normalize -45 dB .. 0 dB to 0.0 .. 1.0
                    norm_amp = max(0.05, min(1.0, (peak_db + 45.0) / 45.0))
                    self._cached_peaks.append((col, norm_amp, peak_db))

            self._cached_waveform_w = w
            self._cached_waveform_range = (self._view_start, self._view_end)

        # Draw downsampled waveform lines
        for col, norm_amp, _ in self._cached_peaks:
            amp_px = norm_amp * half_h
            self._canvas.create_line(
                col,
                y_mid - amp_px,
                col,
                y_mid + amp_px,
                fill="#24395E",
                width=1,
                tags="env",
            )

        # Draw Loudness Spikes
        if len(audio.spikes) > 0:
            spike_indices = np.where(audio.spikes)[0]
            for s_idx in spike_indices:
                t_spike = s_idx * hop
                if self._view_start <= t_spike <= self._view_end:
                    sx = self._t_to_x(t_spike)
                    self._canvas.create_line(sx, y_top + 2, sx, y_top + 8, fill=T.WARN, width=2, tags="env")

    def _draw_scene_cuts(self, w: int, h: int) -> None:
        analysis = self._state.analysis
        if not analysis or not analysis.visual:
            return
        cuts = analysis.visual.cuts
        for cut_t in cuts:
            if self._view_start <= cut_t <= self._view_end:
                cx = self._t_to_x(cut_t)
                self._canvas.create_line(cx, 16, cx, h - 2, fill="#3A4357", dash=(2, 4), width=1, tags="cuts")

    def _draw_speech_coverage(self, w: int) -> None:
        analysis = self._state.analysis
        if not analysis or not analysis.transcript or analysis.transcript.is_empty:
            return
        y0 = 78
        y1 = 83
        for word in analysis.transcript.all_words():
            if word.end >= self._view_start and word.start <= self._view_end:
                wx0 = max(0, self._t_to_x(word.start))
                wx1 = min(w, self._t_to_x(word.end))
                if wx1 - wx0 >= 1:
                    self._canvas.create_rectangle(wx0, y0, wx1, y1, fill="#1C2D4D", outline="", tags="words")

    def _draw_clip_bands(self, w: int) -> None:
        y0 = 86
        y1 = 124

        for clip in self._model.clips:
            if clip.end < self._view_start or clip.start > self._view_end:
                continue

            x0 = self._t_to_x(clip.start)
            x1 = self._t_to_x(clip.end)
            is_sel = clip.id == self._model.selected_id

            base_color = score_color(clip.final_score)
            fill_col = base_color if clip.approved else "#1A222F"
            outline_col = T.ACCENT if is_sel else (base_color if clip.approved else T.BORDER)
            outline_w = 2 if is_sel else 1

            # Band Body
            self._canvas.create_rectangle(
                x0,
                y0,
                x1,
                y1,
                fill=fill_col,
                outline=outline_col,
                width=outline_w,
                tags=("bands", f"clip_{clip.id}", "clip_body"),
            )

            # Text label
            if x1 - x0 > 40:
                txt = f"#{clip.rank} · {clip.final_score}"
                txt_col = T.TEXT if clip.approved else T.TEXT_DIM
                self._canvas.create_text(
                    x0 + 6,
                    y0 + 12,
                    text=txt,
                    font=(UI_FONT, 9, "bold"),
                    fill=txt_col,
                    anchor="w",
                    tags=("bands", f"clip_{clip.id}"),
                )

            # Left and Right Drag Handles for selected clip
            if is_sel:
                # Left Handle
                self._canvas.create_rectangle(
                    x0,
                    y0,
                    x0 + 5,
                    y1,
                    fill=T.ACCENT_HOVER,
                    outline="",
                    tags=("bands", f"clip_{clip.id}", "handle_left"),
                )
                # Right Handle
                self._canvas.create_rectangle(
                    x1 - 5,
                    y0,
                    x1,
                    y1,
                    fill=T.ACCENT_HOVER,
                    outline="",
                    tags=("bands", f"clip_{clip.id}", "handle_right"),
                )

    def _draw_playhead(self, h: int) -> None:
        px = self._t_to_x(self._model.playhead)
        # Vertical Line
        self._canvas.create_line(
            px,
            16,
            px,
            h,
            fill="#FFFFFF",
            width=1.5,
            tags=("playhead", "playhead_line"),
        )
        # Triangular cap at top ruler
        self._canvas.create_polygon(
            px - 5,
            16,
            px + 5,
            16,
            px,
            24,
            fill="#FFFFFF",
            outline="",
            tags=("playhead", "playhead_cap"),
        )

    def _update_playhead_coords(self) -> None:
        """Fast-path 60fps playhead move without full canvas redraw."""
        h = self._canvas.winfo_height()
        px = self._t_to_x(self._model.playhead)
        self._canvas.coords("playhead_line", px, 16, px, h)
        self._canvas.coords("playhead_cap", px - 5, 16, px + 5, 16, px, 24)

    # ------------------------------------------------ Interaction Handlers
    def _on_mouse_down(self, event: tk.Event) -> None:
        x, y = event.x, event.y

        # 1. Minimap Click
        if y <= 15:
            self._drag_mode = "minimap"
            clicked_t = self._minimap_x_to_t(x)
            span = self._view_end - self._view_start
            self._view_start = max(0.0, clicked_t - span / 2.0)
            self._view_end = min(self._model.duration, self._view_start + span)
            self.redraw_all()
            return

        # 2. Check clip handles / body
        t_click = self._x_to_t(x)
        selected_clip = self._model.selected_clip

        if y >= 86 and y <= 124:
            # Check selected clip handles first
            if selected_clip:
                x_start = self._t_to_x(selected_clip.start)
                x_end = self._t_to_x(selected_clip.end)

                if abs(x - x_start) <= 8:
                    self._drag_mode = "trim_left"
                    self._drag_clip_id = selected_clip.id
                    self._drag_start_x = x
                    self._drag_orig_s = selected_clip.start
                    self._drag_orig_e = selected_clip.end
                    return
                elif abs(x - x_end) <= 8:
                    self._drag_mode = "trim_right"
                    self._drag_clip_id = selected_clip.id
                    self._drag_start_x = x
                    self._drag_orig_s = selected_clip.start
                    self._drag_orig_e = selected_clip.end
                    return

            # Check if clicked on any clip body
            for clip in self._model.clips:
                if clip.start <= t_click <= clip.end:
                    self._model.select_clip(clip.id, seek_to_start=False)
                    self._drag_mode = "slide"
                    self._drag_clip_id = clip.id
                    self._drag_start_x = x
                    self._drag_orig_s = clip.start
                    self._drag_orig_e = clip.end
                    self.redraw_all()
                    return

        # 3. Default: Playhead Scrubbing
        self._drag_mode = "scrub"
        self._model.set_playhead(t_click, source="timeline")
        self._update_playhead_coords()

    def _on_mouse_drag(self, event: tk.Event) -> None:
        x = event.x
        t_drag = self._x_to_t(x)
        state_int = int(event.state) if isinstance(event.state, int) or (isinstance(event.state, str) and event.state.isdigit()) else 0
        shift_held = bool(state_int & 0x0001)

        if self._drag_mode == "scrub":
            self._model.set_playhead(t_drag, source="timeline")
            self._update_playhead_coords()

        elif self._drag_mode == "minimap":
            clicked_t = self._minimap_x_to_t(x)
            span = self._view_end - self._view_start
            self._view_start = max(0.0, clicked_t - span / 2.0)
            self._view_end = min(self._model.duration, self._view_start + span)
            self.redraw_all()

        elif self._drag_mode == "trim_left" and self._drag_clip_id:
            new_s = t_drag
            # Snap to word boundary unless Shift is held
            if not shift_held:
                new_s = self._model.snap_to_boundary(new_s, max_dist=8.0 / (self._canvas.winfo_width() / max(0.001, self._view_end - self._view_start)))
            self._model.update_clip_trim(self._drag_clip_id, new_s, self._drag_orig_e, snap=False)
            self._model.set_playhead(new_s, source="trim")
            self.redraw_all()

        elif self._drag_mode == "trim_right" and self._drag_clip_id:
            new_e = t_drag
            if not shift_held:
                new_e = self._model.snap_to_boundary(new_e, max_dist=8.0 / (self._canvas.winfo_width() / max(0.001, self._view_end - self._view_start)))
            self._model.update_clip_trim(self._drag_clip_id, self._drag_orig_s, new_e, snap=False)
            self._model.set_playhead(new_e, source="trim")
            self.redraw_all()

        elif self._drag_mode == "slide" and self._drag_clip_id:
            dt = self._x_to_t(x) - self._x_to_t(self._drag_start_x)
            new_s = self._drag_orig_s + dt
            new_e = self._drag_orig_e + dt
            if new_s < 0.0:
                new_e -= new_s
                new_s = 0.0
            if new_e > self._model.duration:
                diff = new_e - self._model.duration
                new_s -= diff
                new_e = self._model.duration
            self._model.update_clip_trim(self._drag_clip_id, new_s, new_e, snap=False)
            self.redraw_all()

    def _on_mouse_up(self, event: tk.Event) -> None:
        self._drag_mode = None
        self._drag_clip_id = None
        self.redraw_all()

    def _on_mouse_move(self, event: tk.Event) -> None:
        x, y = event.x, event.y
        t = self._x_to_t(x)

        # Update hover timecode pill
        self._hover_info.configure(text=fmt_time(t))
        self._hover_info.place(x=min(self.winfo_width() - 80, max(10, x + 10)), y=4)

        # Update cursor hover shape
        if y >= 86 and y <= 124:
            selected_clip = self._model.selected_clip
            if selected_clip:
                x_start = self._t_to_x(selected_clip.start)
                x_end = self._t_to_x(selected_clip.end)
                if abs(x - x_start) <= 6 or abs(x - x_end) <= 6:
                    self._canvas.configure(cursor="sb_h_double_arrow")
                    return
            for clip in self._model.clips:
                if clip.start <= t <= clip.end:
                    self._canvas.configure(cursor="hand2")
                    return

        self._canvas.configure(cursor="arrow")

    def _on_mouse_leave(self, event: tk.Event) -> None:
        self._hover_info.place_forget()

    def _on_double_click(self, event: tk.Event) -> None:
        t = self._x_to_t(event.x)
        for clip in self._model.clips:
            if clip.start <= t <= clip.end:
                self._model.select_clip(clip.id, seek_to_start=True)
                break

    # ------------------------------------------------ Zooming & Panning
    def _on_mouse_wheel(self, event: tk.Event) -> None:
        state_int = int(event.state) if isinstance(event.state, int) or (isinstance(event.state, str) and event.state.isdigit()) else 0
        is_zoom = bool(state_int & (0x0004 | 0x0008))
        delta = event.delta
        if is_zoom:
            factor = 1.15 if delta > 0 else 0.85
            self._zoom_delta(factor, event.x)
        else:
            # Pan
            self._pan_delta(delta * -0.05)

    def _on_shift_mouse_wheel(self, event: tk.Event) -> None:
        self._pan_delta(event.delta * -0.05)

    def _zoom_delta(self, factor: float, center_x: int) -> None:
        center_t = self._x_to_t(center_x)
        old_span = self._view_end - self._view_start
        new_span = max(4.0, min(self._model.duration, old_span / factor))

        ratio = (center_t - self._view_start) / max(0.001, old_span)
        new_start = max(0.0, center_t - ratio * new_span)
        new_end = min(self._model.duration, new_start + new_span)

        if new_end - new_start < new_span:
            new_start = max(0.0, new_end - new_span)

        self._view_start = new_start
        self._view_end = new_end
        self.redraw_all()

    def _pan_delta(self, sec_delta: float) -> None:
        span = self._view_end - self._view_start
        new_s = max(0.0, min(self._model.duration - span, self._view_start + sec_delta))
        self._view_start = new_s
        self._view_end = new_s + span
        self.redraw_all()

    # ------------------------------------------------ Model Events
    def _on_model_event(self, event: str, data: Any) -> None:
        if event == "playhead":
            if self._drag_mode != "scrub":
                self._update_playhead_coords()
        elif event == "select":
            self.redraw_all()
        elif event in ("clips", "all"):
            self._view_start = 0.0
            self._view_end = max(1.0, self._model.duration)
            self.redraw_all()
        elif event == "edit":
            self.redraw_all()
