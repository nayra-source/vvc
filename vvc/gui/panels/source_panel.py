"""Source Workspace Panel.

Features:
- Large drop-zone-style EmptyState with "Open Video...", path entry, and Recent Files list (max 8).
- After probing: clean Media Card (thumbnail, filename, duration, resolution, fps, codecs, size, rotation).
- Project Settings Card:
  - Output folder picker (REQUIRED) with free-disk-space readout and "Create folder" button.
  - Hardware summary card (encoders detected, what will accelerate what, honest Whisper CPU note).
  - Ghost buttons: "Run self-test" and "Open log folder".
  - Primary action: "Continue to Analyze →".
"""
from __future__ import annotations

import shutil
import threading
from pathlib import Path
from tkinter import filedialog
from typing import Any
import customtkinter as ctk
from PIL import Image

from vvc.config import VIDEO_EXTS
from vvc.core.events import DoneEvent, ErrorEvent, Event
from vvc.gui.icons import brand_logo
from vvc.gui.state import AppState
from vvc.gui.theme import T, font
from vvc.gui.widgets import Button, Card, Chip, Dialog, EmptyState, PanelHost, Section
from vvc.hardware import format_self_test, run_self_test
from vvc.media.preview import grab_pil
from vvc.models import VideoInfo
from vvc.platform_utils import fmt_duration, fmt_size, open_path


class SourcePanel(ctk.CTkFrame):
    """Step 1: Video source ingestion, media inspection, and project destination setup."""

    def __init__(self, master: Any, state: AppState, host: PanelHost, **kwargs: Any) -> None:
        super().__init__(master, fg_color=T.BG, corner_radius=0, **kwargs)
        self._state = state
        self._host = host

        self._thumb_img: ctk.CTkImage | None = None
        self._thumb_pending = False

        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        self._scroll = ctk.CTkScrollableFrame(self, fg_color=T.BG, corner_radius=0)
        self._scroll.pack(fill="both", expand=True, padx=0, pady=0)

        # ---------------------------------------------------- View A: Empty State (No Video)
        self._frame_empty = ctk.CTkFrame(self._scroll, fg_color="transparent")
        empty_wrap = ctk.CTkFrame(self._frame_empty, fg_color="transparent")
        empty_wrap.pack(fill="x", padx=48, pady=(20, 24))

        # Large Visual Drop-zone Box with VVC Emblem
        self._empty_state = EmptyState(
            empty_wrap,
            icon_name="video",
            image=brand_logo(size=72),
            title="Open a video to get started",
            description="Select an MP4, MOV, MKV, AVI, or WebM file.\nEverything runs privately on your computer — no uploads needed.",
            action_text="Choose Video...",
            action_cmd=self._browse_video,
        )
        self._empty_state.pack(fill="x", pady=(8, 12))

        # Path input row
        card_entry = Card(empty_wrap, padding=14)
        card_entry.pack(fill="x", pady=(0, 14))

        ctk.CTkLabel(
            card_entry,
            text="Or paste a file path:",
            font=font(size=11, weight="bold"),
            text_color=T.TEXT_DIM,
        ).pack(anchor="w", padx=4, pady=(0, 6))

        row_path = ctk.CTkFrame(card_entry, fg_color="transparent")
        row_path.pack(fill="x")

        self._entry_path = ctk.CTkEntry(
            row_path,
            placeholder_text="Paste video path or browse...",
            height=34,
            corner_radius=T.R_SM,
            font=font(size=12),
            fg_color=T.BG,
            border_color=T.BORDER,
            text_color=T.TEXT,
        )
        self._entry_path.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self._entry_path.bind("<Return>", lambda _: self._handle_path_entered())

        Button(
            row_path,
            text="Browse...",
            variant="secondary",
            command=self._browse_video,
            width=96,
            height=34,
        ).pack(side="left")

        # Recent Files List
        self._card_recents = Card(empty_wrap, padding=14)
        self._card_recents.pack(fill="x", pady=(0, 16))

        ctk.CTkLabel(
            self._card_recents,
            text="RECENT VIDEOS",
            font=font(size=11, weight="bold"),
            text_color=T.TEXT_FAINT,
        ).pack(anchor="w", padx=2, pady=(0, 8))

        self._recents_container = ctk.CTkFrame(self._card_recents, fg_color="transparent")
        self._recents_container.pack(fill="x")

        # ---------------------------------------------------- View B: Probed Video Details
        self._frame_probed = ctk.CTkFrame(self._scroll, fg_color="transparent")

        # 1. Media Info Card
        self._sec_media = Section(self._frame_probed, title="SELECTED VIDEO")
        self._sec_media.pack(fill="x", padx=24, pady=(16, 8))

        self._card_media = Card(self._sec_media.body, padding=14, border=False)
        self._card_media.pack(fill="x")

        media_grid = ctk.CTkFrame(self._card_media, fg_color="transparent")
        media_grid.pack(fill="x")
        media_grid.grid_columnconfigure(0, weight=0)  # Thumbnail
        media_grid.grid_columnconfigure(1, weight=1)  # Metadata

        # Thumbnail Label
        self._lbl_thumb = ctk.CTkLabel(
            media_grid,
            text="",
            width=200,
            height=112,
            fg_color=T.BG,
            corner_radius=T.R_SM,
        )
        self._lbl_thumb.grid(row=0, column=0, sticky="n", padx=(0, 16), pady=4)

        # Meta Columns
        meta_right = ctk.CTkFrame(media_grid, fg_color="transparent")
        meta_right.grid(row=0, column=1, sticky="nsew")

        # Row 1: Filename + Change Button
        top_meta = ctk.CTkFrame(meta_right, fg_color="transparent")
        top_meta.pack(fill="x", pady=(0, 8))

        self._lbl_filename = ctk.CTkLabel(
            top_meta,
            text="",
            font=font(size=14, weight="bold"),
            text_color=T.TEXT,
            anchor="w",
        )
        self._lbl_filename.pack(side="left", fill="x", expand=True, padx=(0, 8))

        Button(
            top_meta,
            text="Change Video",
            variant="secondary",
            icon_name="folder",
            command=self._browse_video,
            height=30,
        ).pack(side="right")

        # Row 2: Metadata Badges
        self._chips_row = ctk.CTkFrame(meta_right, fg_color="transparent")
        self._chips_row.pack(fill="x", pady=(0, 8))

        self._chip_dur = Chip(self._chips_row, text="0:00", kind="neutral")
        self._chip_dur.pack(side="left", padx=(0, 6))

        self._chip_res = Chip(self._chips_row, text="-", kind="neutral")
        self._chip_res.pack(side="left", padx=(0, 6))

        self._chip_fps = Chip(self._chips_row, text="-", kind="neutral")
        self._chip_fps.pack(side="left", padx=(0, 6))

        self._chip_size = Chip(self._chips_row, text="-", kind="neutral")
        self._chip_size.pack(side="left", padx=(0, 6))

        # Row 3: Format details
        self._lbl_codecs = ctk.CTkLabel(
            meta_right,
            text="",
            font=font(size=11),
            text_color=T.TEXT_DIM,
            anchor="w",
        )
        self._lbl_codecs.pack(fill="x", pady=(2, 0))

        # 2. Output Folder Card
        sec_proj = Section(self._frame_probed, title="OUTPUT FOLDER")
        sec_proj.pack(fill="x", padx=24, pady=(10, 8))

        card_proj = Card(sec_proj.body, padding=14, border=False)
        card_proj.pack(fill="x")

        # Destination Folder
        ctk.CTkLabel(
            card_proj,
            text="Save exported clips to",
            font=font(size=12, weight="bold"),
            text_color=T.TEXT,
        ).pack(anchor="w", pady=(0, 6))

        row_dest = ctk.CTkFrame(card_proj, fg_color="transparent")
        row_dest.pack(fill="x", pady=(0, 4))

        self._entry_dest = ctk.CTkEntry(
            row_dest,
            placeholder_text="Choose folder where clips will be saved...",
            height=34,
            corner_radius=T.R_SM,
            font=font(size=12),
            fg_color=T.BG,
            border_color=T.BORDER,
            text_color=T.TEXT,
        )
        self._entry_dest.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self._entry_dest.bind("<Return>", lambda _: self._on_dest_entered())
        self._entry_dest.bind("<FocusOut>", lambda _: self._on_dest_entered())

        Button(
            row_dest,
            text="Browse...",
            variant="secondary",
            command=self._browse_destination,
            width=96,
            height=34,
        ).pack(side="left", padx=(0, 4))

        self._btn_create_folder = Button(
            row_dest,
            text="Create Folder",
            variant="ghost",
            command=self._create_missing_folder,
            height=34,
        )

        # Free space readout label
        self._lbl_disk_space = ctk.CTkLabel(
            card_proj,
            text="",
            font=font(size=11),
            text_color=T.TEXT_DIM,
            anchor="w",
        )
        self._lbl_disk_space.pack(anchor="w", pady=(4, 4))

        # 3. System & Performance Card
        sec_hw = Section(self._frame_probed, title="PERFORMANCE")
        sec_hw.pack(fill="x", padx=24, pady=(10, 8))

        card_hw = Card(sec_hw.body, padding=14, border=False)
        card_hw.pack(fill="x")

        self._lbl_hw_gpu = ctk.CTkLabel(
            card_hw,
            text="Video Export: Checking...",
            font=font(size=12, weight="bold"),
            text_color=T.OK,
            anchor="w",
        )
        self._lbl_hw_gpu.pack(anchor="w", pady=(0, 2))

        self._lbl_hw_whisper = ctk.CTkLabel(
            card_hw,
            text="Speech Recognition: On-device",
            font=font(size=11),
            text_color=T.TEXT_DIM,
            anchor="w",
        )
        self._lbl_hw_whisper.pack(anchor="w", pady=(0, 10))

        # Action Buttons row: System Check & Logs
        row_actions = ctk.CTkFrame(card_hw, fg_color="transparent")
        row_actions.pack(fill="x", pady=(2, 0))

        Button(
            row_actions,
            text="System Check",
            variant="ghost",
            icon_name="gear",
            command=self._run_self_test,
            height=28,
        ).pack(side="left", padx=(0, 8))

        Button(
            row_actions,
            text="Open Logs",
            variant="ghost",
            icon_name="folder",
            command=lambda: open_path(self._state.dirs.logs),
            height=28,
        ).pack(side="left")

        # Bottom Bar: Primary Action
        bottom_bar = ctk.CTkFrame(self._frame_probed, fg_color="transparent")
        bottom_bar.pack(fill="x", padx=24, pady=(16, 24))

        self._btn_continue = Button(
            bottom_bar,
            text="Continue to Analyze →",
            variant="primary",
            command=self._go_to_analyze,
            height=40,
            font=font(size=13, weight="bold"),
        )
        self._btn_continue.pack(side="right")

    def refresh(self) -> None:
        """Switch between EmptyState and Probed views according to state."""
        video = self._state.video
        if not video:
            self._frame_probed.pack_forget()
            self._frame_empty.pack(fill="both", expand=True)
            self._rebuild_recents()
            return

        self._frame_empty.pack_forget()
        self._frame_probed.pack(fill="both", expand=True)

        # Update filename & meta
        self._lbl_filename.configure(text=video.path.name)
        self._chip_dur.set_content(fmt_duration(video.duration), kind="neutral")
        self._chip_res.set_content(f"{video.width}×{video.height}", kind="neutral")
        self._chip_fps.set_content(f"{video.fps:.1f} fps", kind="neutral")
        self._chip_size.set_content(fmt_size(video.size_bytes), kind="neutral")

        rot = getattr(video, "rotation", 0)
        rot_str = f" · {rot}°" if rot else ""
        audio_label = "Audio" if video.has_audio else "No Audio"
        self._lbl_codecs.configure(text=f"{video.video_codec.upper()} · {audio_label}{rot_str}")

        # Update destination folder
        out_dir = self._state.output_dir()
        if out_dir:
            self._entry_dest.delete(0, "end")
            self._entry_dest.insert(0, str(out_dir))
            self._update_disk_space(out_dir)
        else:
            # Default to <video_parent>/viral_clips
            default_out = video.path.parent / "viral_clips"
            self._state.settings.export.output_dir = default_out
            self._entry_dest.delete(0, "end")
            self._entry_dest.insert(0, str(default_out))
            self._update_disk_space(default_out)
            self._host.save_settings()

        # Update hardware summary without internal codec/quantization jargon
        hw = self._state.hw
        if hw:
            has_hw = bool(hw.h264_encoder and hw.h264_encoder.hardware)
            self._lbl_hw_gpu.configure(
                text="Video Export: GPU Hardware Accelerated" if has_hw else "Video Export: Standard (CPU)",
                text_color=T.OK if has_hw else T.TEXT,
            )
            if hw.cuda_available:
                self._lbl_hw_whisper.configure(text="Speech Recognition: GPU Accelerated (Offline)")
            else:
                self._lbl_hw_whisper.configure(text="Speech Recognition: On-device CPU (Offline)")

        self._request_thumbnail()

    def _rebuild_recents(self) -> None:
        for w in self._recents_container.winfo_children():
            w.destroy()

        recents = [Path(p) for p in self._state.settings.recent_videos if Path(p).is_file()]
        if not recents:
            ctk.CTkLabel(
                self._recents_container,
                text="No recent videos yet.",
                font=font(size=11),
                text_color=T.TEXT_DIM,
            ).pack(anchor="w", padx=2, pady=2)
            return

        for p in recents[:8]:
            row = ctk.CTkFrame(self._recents_container, fg_color="transparent")
            row.pack(fill="x", pady=3)

            ctk.CTkLabel(
                row,
                text=p.name,
                font=font(size=12, weight="bold"),
                text_color=T.TEXT,
                anchor="w",
            ).pack(side="left", padx=(2, 8))

            folder_name = p.parent.name or str(p.parent)
            ctk.CTkLabel(
                row,
                text=folder_name,
                font=font(size=11),
                text_color=T.TEXT_FAINT,
                anchor="w",
            ).pack(side="left", fill="x", expand=True)

            Button(
                row,
                text="Open",
                variant="ghost",
                command=lambda path=p: self._request_probe(path),
                width=64,
                height=26,
            ).pack(side="right")

    def _browse_video(self) -> None:
        filetypes = [
            ("Supported Video Files", " ".join(VIDEO_EXTS)),
            ("All Files", "*.*"),
        ]
        chosen = filedialog.askopenfilename(title="Select Video File", filetypes=filetypes)
        if chosen:
            self._request_probe(Path(chosen))

    def _handle_path_entered(self) -> None:
        txt = self._entry_path.get().strip()
        if txt:
            p = Path(txt)
            if p.is_file():
                self._request_probe(p)
            else:
                Dialog.show_error(self, "Invalid File", f"File does not exist:\n{p}")

    def _request_probe(self, path: Path) -> None:
        # Add to recent files
        str_path = str(path.resolve())
        current_recents = [p for p in self._state.settings.recent_videos if p != str_path]
        self._state.settings.recent_videos = [str_path] + current_recents[:7]
        self._host.save_settings()

        self._host.request_probe(path)

    def _browse_destination(self) -> None:
        chosen = filedialog.askdirectory(title="Select Export Destination Folder")
        if chosen:
            p = Path(chosen)
            self._state.settings.export.output_dir = p
            self._entry_dest.delete(0, "end")
            self._entry_dest.insert(0, str(p))
            self._update_disk_space(p)
            self._host.save_settings()

    def _on_dest_entered(self) -> None:
        txt = self._entry_dest.get().strip()
        if txt:
            p = Path(txt)
            self._state.settings.export.output_dir = p
            self._update_disk_space(p)
            self._host.save_settings()

    def _update_disk_space(self, folder: Path) -> None:
        try:
            target = folder if folder.exists() else folder.parent
            if target.exists():
                free_b = shutil.disk_usage(target).free
                self._lbl_disk_space.configure(
                    text=f"{fmt_size(free_b)} free space available",
                    text_color=T.TEXT_DIM,
                )
            else:
                self._lbl_disk_space.configure(
                    text="Folder will be created automatically when exporting.",
                    text_color=T.WARN,
                )
        except Exception:
            self._lbl_disk_space.configure(text="")

        if not folder.exists():
            self._btn_create_folder.pack(side="left", padx=4)
        else:
            self._btn_create_folder.pack_forget()

    def _create_missing_folder(self) -> None:
        out_dir = self._state.output_dir()
        if out_dir:
            try:
                out_dir.mkdir(parents=True, exist_ok=True)
                self._update_disk_space(out_dir)
                self._host.save_settings()
            except Exception as exc:
                Dialog.show_error(self, "Directory Error", f"Failed to create folder:\n{exc}")

    def _request_thumbnail(self) -> None:
        if self._thumb_pending or not self._state.video or not self._state.video.path.exists():
            return
        self._thumb_pending = True
        vid = self._state.video

        def worker() -> None:
            try:
                t = min(1.0, vid.duration / 2.0)
                img = grab_pil(self._state.ffmpeg_bin, vid.path, t, max_width=240)
                if img:
                    img = img.resize((200, 112), Image.Resampling.BILINEAR)
                    ctk_img = ctk.CTkImage(light_image=img, dark_image=img, size=(200, 112))

                    def apply_ui() -> None:
                        self._thumb_img = ctk_img
                        self._lbl_thumb.configure(image=ctk_img, text="")
                        self._thumb_pending = False

                    self.after(0, apply_ui)
                else:
                    self._thumb_pending = False
            except Exception:
                self._thumb_pending = False

        threading.Thread(target=worker, daemon=True).start()

    def _run_self_test(self) -> None:
        hw = self._state.hw
        if not hw:
            Dialog.show_error(self, "Hardware Error", "Hardware discovery is not initialized.")
            return
        report = run_self_test(hw, self._state.dirs)
        Dialog.show_info(self, "Hardware Diagnostics", format_self_test(report))

    def _go_to_analyze(self) -> None:
        if not self._state.video:
            Dialog.show_error(self, "No Video", "Please load a source video first.")
            return
        self._host.show_tab("analyze")

    def on_event(self, event: Event) -> None:
        if isinstance(event, DoneEvent) and event.kind == "probe":
            if isinstance(event.payload, VideoInfo):
                self._state.video = event.payload
                self.refresh()
        elif isinstance(event, ErrorEvent) and event.kind == "probe":
            Dialog.show_error(self, "Probe Failed", f"Could not inspect video file:\n{event.message}")
