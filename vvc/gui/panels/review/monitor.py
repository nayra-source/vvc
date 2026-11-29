"""Video Monitor Panel (centre column).

Displays video frame at the playhead with debouncing, LRU caching, and WYSIWYG reframe overlays:
- Reframe crop rectangle (from ExportController / preview_filter / final_size).
- Dimmed source frame outside crop area.
- Rule-of-thirds composition guides.
- Social media (TikTok / Reels / Shorts) UI safe zones overlay.
- Face detection bounding boxes and crop center tracking.
- Toggle between WYSIWYG crop overlay and direct "Preview as output" rendering.
- Comprehensive transport controls: play/pause, step frame/sec, jump start/end, loop, speed.
- In-app silent streaming playback via FramePlayer (background FFmpeg pipe <= 15 fps, clean termination).
- "Play with sound" button (external ffplay or rendered preview).
"""
from __future__ import annotations

import collections
import subprocess
import threading
import time
from typing import Any
from collections.abc import Callable
import customtkinter as ctk
import numpy as np
from PIL import Image, ImageDraw

from vvc.core.events import CancelToken
from vvc.gui.controllers import ExportController
from vvc.gui.review_model import ReviewModel
from vvc.gui.state import AppState
from vvc.gui.theme import T, font
from vvc.gui.widgets import Button, Chip, IconButton, Toggle
from vvc.media.preview import find_ffplay, grab_pil, play_segment, render_preview_clip
from vvc.media.reframe import final_size, preview_filter
from vvc.platform_utils import fmt_time, open_path, popen_kwargs


class FramePlayer:
    """Streams video frames from FFmpeg pipe for in-app silent playback."""

    def __init__(
        self,
        ffmpeg: str,
        video_path: str,
        start_t: float,
        end_t: float,
        width: int,
        height: int,
        fps: float,
        speed: float,
        loop: bool,
        on_frame: Callable[[Image.Image, float], None],
        on_finished: Callable[[], None],
    ) -> None:
        self.ffmpeg = ffmpeg
        self.video_path = video_path
        self.start_t = start_t
        self.end_t = max(start_t + 0.1, end_t)
        self.target_w = width // 2 * 2
        self.target_h = height // 2 * 2
        self.fps = max(1.0, min(fps, 15.0))
        self.speed = max(0.25, min(speed, 2.0))
        self.loop = loop
        self.on_frame = on_frame
        self.on_finished = on_finished

        self.cancel = CancelToken()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._proc: subprocess.Popen[Any] | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        self.cancel.cancel()
        proc = self._proc
        if proc:
            try:
                if proc.stdout:
                    proc.stdout.close()
                proc.terminate()
            except Exception:
                pass
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=0.5)
        if proc:
            try:
                if proc.poll() is None:
                    proc.kill()
                proc.wait(timeout=0.5)
            except Exception:
                pass

    def _run(self) -> None:
        while not self._stop_event.is_set():
            cmd = [
                self.ffmpeg,
                "-hide_banner",
                "-loglevel",
                "error",
                "-nostdin",
                "-ss",
                f"{self.start_t:.3f}",
                "-i",
                self.video_path,
                "-vf",
                f"scale={self.target_w}:{self.target_h}:force_original_aspect_ratio=decrease,fps={self.fps}",
                "-f",
                "rawvideo",
                "-pix_fmt",
                "rgb24",
                "-",
            ]

            try:
                self._proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    **popen_kwargs(),
                )
                self.cancel.register_process(self._proc)

                frame_size = self.target_w * self.target_h * 3
                dt = (1.0 / self.fps) / self.speed
                cur_t = self.start_t

                while not self._stop_event.is_set():
                    t_loop_start = time.perf_counter()
                    raw = self._proc.stdout.read(frame_size) if self._proc.stdout else None
                    if not raw or len(raw) < frame_size:
                        break

                    try:
                        img = Image.frombytes("RGB", (self.target_w, self.target_h), raw)
                        self.on_frame(img, cur_t)
                    except Exception:
                        pass

                    cur_t += 1.0 / self.fps
                    if cur_t >= self.end_t:
                        break

                    elapsed = time.perf_counter() - t_loop_start
                    delay = max(0.001, dt - elapsed)
                    time.sleep(delay)

            except Exception:
                break
            finally:
                if self._proc:
                    self.cancel.unregister_process(self._proc)
                    try:
                        self._proc.terminate()
                        self._proc.stdout.close() if self._proc.stdout else None
                    except Exception:
                        pass

            if not self.loop or self._stop_event.is_set():
                break

        if not self._stop_event.is_set():
            self.on_finished()


class MonitorPanel(ctk.CTkFrame):
    """Central video display monitor with transport bar, overlays, and stream playback."""

    def __init__(
        self,
        master: Any,
        model: ReviewModel,
        state: AppState,
        export_ctrl: ExportController | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(master, fg_color=T.BG, corner_radius=0, **kwargs)
        self._model = model
        self._state = state
        self._export_ctrl = export_ctrl or ExportController(state)

        # Monitor state
        self._preview_as_output: bool = False
        self._safe_zones_enabled: bool = False
        self._loop_enabled: bool = True
        self._playback_speed: float = 1.0
        self._is_playing: bool = False

        # Debouncing & LRU frame caching
        self._frame_cache: collections.OrderedDict[str, Image.Image] = collections.OrderedDict()
        self._max_cache_size: int = 40
        self._generation: int = 0
        self._debounce_id: str | None = None

        self._active_player: FramePlayer | None = None
        self._current_ctk_image: ctk.CTkImage | None = None

        self._build_ui()
        self._unsubscribe = self._model.subscribe(self._on_model_event)

    def destroy(self) -> None:
        self._stop_player()
        if hasattr(self, "_unsubscribe") and self._unsubscribe:
            self._unsubscribe()
        super().destroy()

    def _build_ui(self) -> None:
        # 1. Top Metadata / Overlay Bar
        top_bar = ctk.CTkFrame(self, fg_color=T.SURFACE, height=44, corner_radius=0)
        top_bar.pack(fill="x", padx=0, pady=0)
        top_bar.pack_propagate(False)

        # Output spec caption chip
        self._chip_output_spec = Chip(top_bar, text="9:16 · Crop to fill", kind="neutral")
        self._chip_output_spec.pack(side="left", padx=10, pady=9)

        # Controls on right of top bar
        controls_r = ctk.CTkFrame(top_bar, fg_color="transparent")
        controls_r.pack(side="right", padx=10, pady=6)

        self._tog_safe_zones = Toggle(
            controls_r,
            label="Safe Zones",
            checked=self._safe_zones_enabled,
            command=lambda _: self._toggle_safe_zones(),
        )
        self._tog_safe_zones.pack(side="left", padx=(0, 12))

        self._tog_preview_output = Toggle(
            controls_r,
            label="Preview Crop",
            checked=self._preview_as_output,
            command=lambda _: self._toggle_preview_output(),
        )
        self._tog_preview_output.pack(side="left")

        # 2. Main Video Viewport Canvas / Frame
        self._viewport_container = ctk.CTkFrame(self, fg_color=T.BG, corner_radius=0)
        self._viewport_container.pack(fill="both", expand=True, padx=8, pady=8)

        self._lbl_video_frame = ctk.CTkLabel(
            self._viewport_container,
            text="No Video Loaded",
            font=font(size=14, weight="bold"),
            text_color=T.TEXT_DIM,
            fg_color="#08090C",
            corner_radius=T.R_SM,
        )
        self._lbl_video_frame.pack(fill="both", expand=True)

        # 3. Bottom Transport Bar
        transport = ctk.CTkFrame(self, fg_color=T.SURFACE, height=48, corner_radius=0)
        transport.pack(fill="x", padx=0, pady=0)
        transport.pack_propagate(False)

        # Left: Timecode
        self._lbl_timecode = ctk.CTkLabel(
            transport,
            text="00:00.0 / 00:00.0",
            font=font(size=12, mono=True, weight="bold"),
            text_color=T.TEXT,
            width=150,
            anchor="w",
        )
        self._lbl_timecode.pack(side="left", padx=(12, 4))

        # Center: Playback Controls
        center_box = ctk.CTkFrame(transport, fg_color="transparent")
        center_box.pack(side="left", expand=True)

        # Jump to start
        IconButton(
            center_box,
            icon_name="step_back",
            tooltip="Jump to Clip Start (Home)",
            command=self._seek_to_clip_start,
            size=30,
        ).pack(side="left", padx=2)

        # Step -1s
        Button(
            center_box,
            text="-1s",
            variant="ghost",
            tooltip="Step Back 1s",
            command=lambda: self._model.set_playhead(self._model.playhead - 1.0, source="transport"),
            width=36,
            height=30,
        ).pack(side="left", padx=2)

        # Play / Pause button
        self._btn_play = IconButton(
            center_box,
            icon_name="play",
            tooltip="Play / Pause (Space)",
            command=self.toggle_playback,
            size=36,
            icon_size=18,
        )
        self._btn_play.pack(side="left", padx=6)

        # Step +1s
        Button(
            center_box,
            text="+1s",
            variant="ghost",
            tooltip="Step Forward 1s",
            command=lambda: self._model.set_playhead(self._model.playhead + 1.0, source="transport"),
            width=36,
            height=30,
        ).pack(side="left", padx=2)

        # Jump to end
        IconButton(
            center_box,
            icon_name="step_fwd",
            tooltip="Jump to Clip End (End)",
            command=self._seek_to_clip_end,
            size=30,
        ).pack(side="left", padx=2)

        # Loop Toggle
        self._btn_loop = Button(
            center_box,
            text="Loop",
            variant="primary" if self._loop_enabled else "ghost",
            tooltip="Loop Selected Clip",
            command=self._toggle_loop,
            width=46,
            height=28,
        )
        self._btn_loop.pack(side="left", padx=(10, 2))

        # Right: Speed & Sound Playback
        right_box = ctk.CTkFrame(transport, fg_color="transparent")
        right_box.pack(side="right", padx=10)

        # Speed button (cycles 0.5x, 1.0x, 1.5x, 2.0x)
        self._btn_speed = Button(
            right_box,
            text=f"{self._playback_speed:g}x",
            variant="ghost",
            tooltip="Playback Speed",
            command=self._cycle_speed,
            width=44,
            height=28,
        )
        self._btn_speed.pack(side="left", padx=4)

        # Play with sound button
        Button(
            right_box,
            text="Play with Sound",
            variant="secondary",
            icon_name="play",
            tooltip="Play selected range with system audio player",
            command=self._play_with_sound,
            height=28,
        ).pack(side="left", padx=4)

    def _toggle_safe_zones(self) -> None:
        self._safe_zones_enabled = self._tog_safe_zones.get()
        self.request_frame_update()

    def _toggle_preview_output(self) -> None:
        self._preview_as_output = self._tog_preview_output.get()
        self.request_frame_update()

    def _toggle_loop(self) -> None:
        self._loop_enabled = not self._loop_enabled
        self._btn_loop.configure(variant="primary" if self._loop_enabled else "ghost")

    def _cycle_speed(self) -> None:
        speeds = [0.5, 1.0, 1.5, 2.0]
        cur_idx = speeds.index(self._playback_speed) if self._playback_speed in speeds else 1
        self._playback_speed = speeds[(cur_idx + 1) % len(speeds)]
        self._btn_speed.configure(text=f"{self._playback_speed:g}x")
        if self._is_playing:
            self._restart_player()

    def _seek_to_clip_start(self) -> None:
        clip = self._model.selected_clip
        if clip:
            self._model.set_playhead(clip.start, source="transport")
        else:
            self._model.set_playhead(0.0, source="transport")

    def _seek_to_clip_end(self) -> None:
        clip = self._model.selected_clip
        if clip:
            self._model.set_playhead(clip.end, source="transport")
        else:
            self._model.set_playhead(self._model.duration, source="transport")

    def toggle_playback(self) -> None:
        """Start or stop in-app silent streaming playback."""
        if self._is_playing:
            self._stop_player()
        else:
            self._start_player()

    def _start_player(self) -> None:
        if not self._state.video or not self._state.video.path.exists():
            return

        self._stop_player()

        clip = self._model.selected_clip
        start_t = self._model.playhead
        end_t = clip.end if clip and self._loop_enabled else self._model.duration

        if start_t >= end_t - 0.1:
            start_t = clip.start if clip else 0.0
            self._model.set_playhead(start_t, source="player")

        vw = max(320, self._viewport_container.winfo_width())
        vh = max(240, self._viewport_container.winfo_height())

        def on_done() -> None:
            self.after(0, self._stop_player)

        self._active_player = FramePlayer(
            ffmpeg=str(self._state.ffmpeg_bin),
            video_path=str(self._state.video.path),
            start_t=start_t,
            end_t=end_t,
            width=min(vw, 640),
            height=min(vh, 480),
            fps=15.0,
            speed=self._playback_speed,
            loop=self._loop_enabled,
            on_frame=self._on_player_frame,
            on_finished=on_done,
        )

        self._is_playing = True
        self._btn_play.configure(icon_name="pause")
        self._active_player.start()

    def _stop_player(self) -> None:
        self._is_playing = False
        self._btn_play.configure(icon_name="play")
        if self._active_player:
            p = self._active_player
            self._active_player = None
            threading.Thread(target=p.stop, daemon=True).start()

    def _restart_player(self) -> None:
        if self._is_playing:
            self._start_player()

    def _on_player_frame(self, raw_img: Image.Image, t: float) -> None:
        def ui_update() -> None:
            if not self._is_playing:
                return
            self._model.set_playhead(t, source="player")
            self._display_image(raw_img, t)

        self.after(0, ui_update)

    def _play_with_sound(self) -> None:
        """Launch ffplay for segment or render preview clip."""
        if not self._state.video or not self._state.video.path.exists():
            return

        clip = self._model.selected_clip
        start_t = clip.start if clip else self._model.playhead
        end_t = clip.end if clip else min(self._model.duration, start_t + 10.0)

        ffplay = find_ffplay(self._state.ffmpeg_bin)
        vid_path = self._state.video.path
        if ffplay:
            play_segment(ffplay, vid_path, start_t, end_t)
        else:
            # Render lightweight preview file and open
            out_preview = self._state.dirs.cache / "preview_clip.mp4"

            def run_render() -> None:
                try:
                    render_preview_clip(
                        self._state.ffmpeg_bin,
                        vid_path,
                        start_t,
                        end_t,
                        out_preview,
                    )
                    open_path(out_preview)
                except Exception:
                    pass

            threading.Thread(target=run_render, daemon=True).start()

    def request_frame_update(self) -> None:
        """Schedule a debounced frame grab and render."""
        if self._is_playing:
            return

        if self._debounce_id:
            self.after_cancel(self._debounce_id)

        self._generation += 1
        gen = self._generation
        self._debounce_id = self.after(120, lambda: self._execute_frame_grab(gen))

    def _execute_frame_grab(self, gen: int) -> None:
        if gen != self._generation or not self._state.video:
            return

        t = self._model.playhead
        vid_path = self._state.video.path

        # Determine reframe settings
        aspect = self._export_ctrl.settings.aspect
        fit = self._export_ctrl.settings.fit
        face_aware = self._export_ctrl.settings.face_aware

        # Update output spec caption chip
        target_w, target_h = final_size(aspect, fit, self._state.video.width, self._state.video.height)
        self._chip_output_spec.set_content(f"{target_w}×{target_h} · {aspect} · {fit}", kind="neutral")

        vf_prefix = ""
        if self._preview_as_output:
            vf, _, _ = preview_filter(
                aspect=aspect,
                fit=fit,
                info=self._state.video,
                visual=self._state.analysis.visual if self._state.analysis else None,
                t0=self._model.selected_clip.start if self._model.selected_clip else 0.0,
                t1=self._model.selected_clip.end if self._model.selected_clip else self._model.duration,
                face_aware=face_aware,
                t_preview=t,
            )
            vf_prefix = vf

        cache_key = f"{vid_path}_{t:.2f}_{self._preview_as_output}_{vf_prefix}"
        if cache_key in self._frame_cache:
            img = self._frame_cache[cache_key]
            self._display_image(img, t)
            return

        def worker() -> None:
            if gen != self._generation:
                return
            try:
                vw = max(320, self._viewport_container.winfo_width())
                pil_img = grab_pil(
                    self._state.ffmpeg_bin,
                    vid_path,
                    t,
                    max_width=min(vw, 800),
                    vf_prefix=vf_prefix,
                )
                if pil_img and gen == self._generation:

                    def ui_apply() -> None:
                        if gen == self._generation:
                            self._frame_cache[cache_key] = pil_img
                            if len(self._frame_cache) > self._max_cache_size:
                                self._frame_cache.popitem(last=False)
                            self._display_image(pil_img, t)

                    self.after(0, ui_apply)
            except Exception:
                pass

        threading.Thread(target=worker, daemon=True).start()

    def _display_image(self, base_img: Image.Image, t: float) -> None:
        """Compose overlays (crop guides, safe zones, faces) and set to CTkLabel."""
        if not self._preview_as_output:
            rendered = self._draw_overlays(base_img, t)
        else:
            rendered = base_img

        vw = max(100, self._viewport_container.winfo_width())
        vh = max(100, self._viewport_container.winfo_height())

        # Fit image neatly inside viewport container
        r_img = rendered.width / rendered.height
        r_box = vw / vh

        if r_img > r_box:
            dw = vw
            dh = int(vw / r_img)
        else:
            dh = vh
            dw = int(vh * r_img)

        scaled = rendered.resize((max(1, dw), max(1, dh)), Image.Resampling.BILINEAR)
        ctk_img = ctk.CTkImage(light_image=scaled, dark_image=scaled, size=(dw, dh))
        self._current_ctk_image = ctk_img
        self._lbl_video_frame.configure(text="", image=ctk_img)

    def _draw_overlays(self, img: Image.Image, t: float) -> Image.Image:
        """Render WYSIWYG crop box, dimmed borders, 1/3 grid lines, and safe zones."""
        out = img.copy()
        draw = ImageDraw.Draw(out, "RGBA")
        w, h = out.size

        aspect = self._export_ctrl.settings.aspect
        fit = self._export_ctrl.settings.fit
        target_w, target_h = final_size(aspect, fit, w, h)
        if target_w <= 0 or target_h <= 0 or (target_w == w and target_h == h):
            return out

        target_r = target_w / target_h

        # Calculate crop rectangle on current image coordinate space
        if target_r < (w / h):
            crop_w = int(h * target_r)
            crop_h = h
            # Center or face-aware shift
            crop_x = (w - crop_w) // 2
            crop_y = 0

            # If face aware, shift crop_x towards detected face
            if self._export_ctrl.settings.face_aware and self._state.analysis and self._state.analysis.visual:
                vis = self._state.analysis.visual
                if len(vis.face_cx) > 0 and vis.step_s > 0:
                    step_idx = min(len(vis.face_cx) - 1, max(0, int(t / vis.step_s)))
                    fcx = vis.face_cx[step_idx]
                    if not np.isnan(fcx):
                        desired_x = int(fcx * w - crop_w / 2.0)
                        crop_x = max(0, min(w - crop_w, desired_x))
        else:
            crop_w = w
            crop_h = int(w / target_r)
            crop_x = 0
            crop_y = (h - crop_h) // 2

        x0, y0 = crop_x, crop_y
        x1, y1 = crop_x + crop_w, crop_y + crop_h

        # 1. Dim background outside crop box (55% black opacity)
        dim_color = (14, 16, 20, 140)
        draw.rectangle([0, 0, x0, h], fill=dim_color)
        draw.rectangle([x1, 0, w, h], fill=dim_color)
        draw.rectangle([x0, 0, x1, y0], fill=dim_color)
        draw.rectangle([x0, y1, x1, h], fill=dim_color)

        # 2. Crop rectangle border
        draw.rectangle([x0, y0, x1, y1], outline=T.ACCENT, width=2)

        # 3. Rule-of-thirds composition guides (subtle lines)
        guide_col = (255, 255, 255, 60)
        third_w = crop_w / 3.0
        third_h = crop_h / 3.0
        for i in (1, 2):
            gx = x0 + int(i * third_w)
            draw.line([(gx, y0), (gx, y1)], fill=guide_col, width=1)
            gy = y0 + int(i * third_h)
            draw.line([(x0, gy), (x1, gy)], fill=guide_col, width=1)

        # 4. Social media UI safe zones (if vertical 9:16 and enabled)
        if self._safe_zones_enabled and target_r < 1.0:
            sz_col = (245, 181, 68, 80)
            # Top header zone (12% height)
            top_h = int(crop_h * 0.12)
            draw.rectangle([x0 + 4, y0 + 4, x1 - 4, y0 + top_h], outline=sz_col, width=1)
            # Right actions zone (18% width, bottom 40%)
            right_w = int(crop_w * 0.18)
            draw.rectangle([x1 - right_w, y1 - int(crop_h * 0.42), x1 - 4, y1 - int(crop_h * 0.18)], outline=sz_col, width=1)
            # Bottom caption zone (18% height)
            bot_h = int(crop_h * 0.18)
            draw.rectangle([x0 + 4, y1 - bot_h, x1 - 4, y1 - 4], outline=sz_col, width=1)

        # 5. Face bounding box if face detected at current time
        if self._export_ctrl.settings.face_aware and self._state.analysis and self._state.analysis.visual:
            vis = self._state.analysis.visual
            if len(vis.face_cx) > 0 and vis.step_s > 0:
                step_idx = min(len(vis.face_cx) - 1, max(0, int(t / vis.step_s)))
                fcx = vis.face_cx[step_idx]
                fcy = vis.face_cy[step_idx]
                fw = vis.face_w[step_idx]
                fh = vis.face_h[step_idx]
                if not np.isnan(fcx) and not np.isnan(fcy) and fw > 0 and fh > 0:
                    fx0 = int((fcx - fw / 2) * w)
                    fy0 = int((fcy - fh / 2) * h)
                    fx1 = int((fcx + fw / 2) * w)
                    fy1 = int((fcy + fh / 2) * h)
                    draw.rectangle([fx0, fy0, fx1, fy1], outline="#2FC68A", width=2)
                    # Smoothed crop center pip
                    draw.ellipse([x0 + crop_w // 2 - 4, y0 + crop_h // 2 - 4, x0 + crop_w // 2 + 4, y0 + crop_h // 2 + 4], fill="#4C8DFF")

        return out

    def _on_model_event(self, event: str, data: Any) -> None:
        if event == "playhead":
            t = data.get("t", self._model.playhead) if isinstance(data, dict) else self._model.playhead
            source = data.get("source") if isinstance(data, dict) else None
            self._lbl_timecode.configure(text=f"{fmt_time(t)} / {fmt_time(self._model.duration)}")
            if source != "player":
                if self._is_playing:
                    self._restart_player()
                else:
                    self.request_frame_update()
        elif event == "select":
            self.request_frame_update()
        elif event == "clips":
            self._lbl_timecode.configure(text=f"{fmt_time(self._model.playhead)} / {fmt_time(self._model.duration)}")
            self.request_frame_update()
