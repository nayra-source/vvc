"""Primary application window and professional studio shell for Viral Video Clipper."""
from __future__ import annotations

import logging
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
import customtkinter as ctk

import vvc
from vvc.config import load_settings, save_settings
from vvc.core.cache import AnalysisCache
from vvc.core.events import CancelToken, DoneEvent, Emitter, ErrorEvent, Event, ProgressEvent
from vvc.core.workers import BackgroundTask, UiBridge
from vvc.gui.icons import apply_window_icon, brand_logo, icon
from vvc.gui.state import AppState
from vvc.gui.theme import T, apply_appearance, font, style_ttk
from vvc.gui.widgets import (
    Button,
    Chip,
    Dialog,
    EmptyState,
    LogDrawer,
    ProgressDock,
    ToastManager,
    Tooltip,
    set_global_ui_error_handler,
)
from vvc.gui.workspaces import (
    AnalyzeWorkspace,
    ExportWorkspace,
    ReviewWorkspace,
    SourceWorkspace,
)
from vvc.hardware import (
    HardwareInfo,
    detect_hardware,
    require_tools,
)
from vvc.media.probe import probe
from vvc.models import VideoInfo
from vvc.platform_utils import fmt_duration, get_app_dirs, kill_active_processes, purge_stale_temp

logger = logging.getLogger("vvc.gui")


class App(ctk.CTk):
    """Viral Video Clipper professional studio desktop application window."""

    def __init__(self) -> None:
        if sys.platform.startswith("win"):
            try:
                import ctypes
                ctypes.windll.shcore.SetProcessDpiAwareness(2)
            except Exception:
                pass

        super().__init__()

        apply_appearance("Dark")
        self.title("Viral Video Clipper")
        self.geometry("1240x820")
        self.minsize(1180, 760)
        self.configure(fg_color=T.BG)
        apply_window_icon(self)
        self.after(250, lambda: apply_window_icon(self))

        dirs = get_app_dirs()
        purge_stale_temp(dirs.temp)
        settings = load_settings(dirs.config)
        bridge = UiBridge()
        cache = AnalysisCache(dirs.cache)

        self._state = AppState(
            settings=settings,
            hw=None,
            dirs=dirs,
            cache=cache,
            bridge=bridge,
        )

        self._last_error_times: dict[str, float] = {}
        set_global_ui_error_handler(self.report_ui_error)

        style_ttk(self)
        self.toasts = ToastManager(self)

        if self._state.settings.window_geometry:
            try:
                self.geometry(self._state.settings.window_geometry)
            except Exception:
                pass

        self._active_step = "source"
        self._log_drawer_visible = False
        self._closing = False
        self._pump_after_id: str | None = None

        self._build_shell()
        self._bind_shortcuts()
        self._pump_loop()
        self._start_startup_sequence()

        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def _build_shell(self) -> None:
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(1, weight=1)

        # ---------------------------------------------------- TopBar
        topbar = ctk.CTkFrame(self, fg_color=T.SURFACE, height=52, corner_radius=0, border_width=1, border_color=T.BORDER)
        topbar.grid(row=0, column=0, columnspan=2, sticky="ew")
        topbar.pack_propagate(False)

        top_left = ctk.CTkFrame(topbar, fg_color="transparent")
        top_left.pack(side="left", padx=16, fill="y")

        # App mark + Title
        brand_btn = ctk.CTkLabel(top_left, text="", image=brand_logo(size=26), cursor="hand2")
        brand_btn.pack(side="left", padx=(0, 10))
        brand_btn.bind("<Button-1>", lambda _e: self._show_about_dialog())

        title_lbl = ctk.CTkLabel(
            top_left,
            text="Viral Video Clipper",
            font=font(size=15, weight="bold"),
            text_color=T.TEXT,
            cursor="hand2",
        )
        title_lbl.pack(side="left")
        title_lbl.bind("<Button-1>", lambda _e: self._show_about_dialog())

        # Project Chip
        self._chip_project = Chip(top_left, text="No video", kind="neutral", icon_name="video", tooltip="Active project video")
        self._chip_project.pack(side="left", padx=(14, 0), pady=12)

        top_right = ctk.CTkFrame(topbar, fg_color="transparent")
        top_right.pack(side="right", padx=16, fill="y")

        self._chip_gpu = Chip(top_right, text="Checking hardware...", kind="neutral", icon_name="gpu", tooltip="Hardware acceleration status")
        self._chip_gpu.pack(side="left", padx=(0, 10), pady=12)

        self._lbl_status = ctk.CTkLabel(top_right, text="Starting...", font=font(size=11), text_color=T.TEXT_DIM)
        self._lbl_status.pack(side="left", pady=16)

        # ---------------------------------------------------- Left Rail
        self._rail = ctk.CTkFrame(self, fg_color=T.SURFACE, width=200, corner_radius=0, border_width=1, border_color=T.BORDER)
        self._rail.grid(row=1, column=0, sticky="ns")
        self._rail.pack_propagate(False)

        rail_lbl = ctk.CTkLabel(self._rail, text="WORKFLOW", font=font(size=10, weight="bold"), text_color=T.TEXT_FAINT)
        rail_lbl.pack(anchor="w", padx=16, pady=(16, 8))

        self._rail_btns: dict[str, ctk.CTkFrame] = {}
        self._step_badges: dict[str, ctk.CTkLabel] = {}
        self._step_tooltips: dict[str, Tooltip] = {}

        steps_meta = [
            ("source", "1. Source", "video"),
            ("analyze", "2. Analyze", "wand"),
            ("review", "3. Review", "scissors"),
            ("export", "4. Export", "export"),
        ]

        for step_key, label, icon_name in steps_meta:
            row = ctk.CTkFrame(self._rail, fg_color="transparent", corner_radius=T.R_SM, cursor="hand2", height=42)
            row.pack(fill="x", padx=10, pady=4)
            row.pack_propagate(False)
            row.bind("<Button-1>", lambda _e, s=step_key: self.show_tab(s))

            left_box = ctk.CTkFrame(row, fg_color="transparent", cursor="hand2")
            left_box.pack(side="left", fill="y", padx=8)
            left_box.bind("<Button-1>", lambda _e, s=step_key: self.show_tab(s))

            ico = ctk.CTkLabel(left_box, text="", image=icon(icon_name, size=16, color=T.TEXT_DIM), cursor="hand2")
            ico.pack(side="left", padx=(0, 8), pady=11)
            ico.bind("<Button-1>", lambda _e, s=step_key: self.show_tab(s))

            lbl = ctk.CTkLabel(left_box, text=label, font=font(size=13, weight="normal"), text_color=T.TEXT_DIM, cursor="hand2")
            lbl.pack(side="left", pady=11)
            lbl.bind("<Button-1>", lambda _e, s=step_key: self.show_tab(s))

            badge = ctk.CTkLabel(row, text="○", font=font(size=12, weight="bold"), text_color=T.TEXT_FAINT, width=24, cursor="hand2")
            badge.pack(side="right", padx=8, pady=11)
            badge.bind("<Button-1>", lambda _e, s=step_key: self.show_tab(s))

            tt = Tooltip(row, "")
            self._rail_btns[step_key] = row
            self._step_badges[step_key] = badge
            self._step_tooltips[step_key] = tt

        # Left Rail Brand Footer -> About Dialog
        rail_footer = ctk.CTkFrame(
            self._rail,
            fg_color=T.RAISED,
            corner_radius=T.R_SM,
            border_width=1,
            border_color=T.BORDER,
            cursor="hand2",
        )
        rail_footer.pack(side="bottom", fill="x", padx=10, pady=12)
        rail_footer.bind("<Button-1>", lambda _e: self._show_about_dialog())

        rf_inner = ctk.CTkFrame(rail_footer, fg_color="transparent", cursor="hand2")
        rf_inner.pack(fill="x", padx=10, pady=8)
        rf_inner.bind("<Button-1>", lambda _e: self._show_about_dialog())

        rf_logo = ctk.CTkLabel(rf_inner, text="", image=brand_logo(size=20), cursor="hand2")
        rf_logo.pack(side="left", padx=(0, 8))
        rf_logo.bind("<Button-1>", lambda _e: self._show_about_dialog())

        rf_txt = ctk.CTkFrame(rf_inner, fg_color="transparent", cursor="hand2")
        rf_txt.pack(side="left", fill="x", expand=True)
        rf_txt.bind("<Button-1>", lambda _e: self._show_about_dialog())

        rf_title = ctk.CTkLabel(rf_txt, text="About VVC", font=font(size=11, weight="bold"), text_color=T.TEXT, anchor="w", cursor="hand2")
        rf_title.pack(anchor="w")
        rf_title.bind("<Button-1>", lambda _e: self._show_about_dialog())

        rf_ver = ctk.CTkLabel(rf_txt, text=f"v{vvc.__version__} · Offline", font=font(size=10), text_color=T.TEXT_FAINT, anchor="w", cursor="hand2")
        rf_ver.pack(anchor="w")
        rf_ver.bind("<Button-1>", lambda _e: self._show_about_dialog())

        # ---------------------------------------------------- Main Workspace Frame
        self._workspace_container = ctk.CTkFrame(self, fg_color=T.BG, corner_radius=0)
        self._workspace_container.grid(row=1, column=1, sticky="nsew")
        self._workspace_container.grid_columnconfigure(0, weight=1)
        self._workspace_container.grid_rowconfigure(0, weight=1)

        self._ws_source = SourceWorkspace(self._workspace_container, self._state, self)
        self._ws_analyze = AnalyzeWorkspace(self._workspace_container, self._state, self)
        self._ws_review = ReviewWorkspace(self._workspace_container, self._state, self)
        self._ws_export = ExportWorkspace(self._workspace_container, self._state, self)

        self._workspaces = {
            "source": self._ws_source,
            "analyze": self._ws_analyze,
            "review": self._ws_review,
            "export": self._ws_export,
        }

        self._fatal_empty = EmptyState(
            self._workspace_container,
            icon_name="warning",
            image=brand_logo(size=64),
            title="Video Tools Required",
            message="FFmpeg wasn't found on your system.\nPlease install FFmpeg and restart Viral Video Clipper.",
            action_text="Check System",
            action_command=self._run_self_test_dialog,
        )

        self._ws_source.grid(row=0, column=0, sticky="nsew")

        # ---------------------------------------------------- Collapsible Log Drawer
        self._log_drawer = LogDrawer(self, height=180)

        # ---------------------------------------------------- Progress Dock
        self._dock = ProgressDock(
            self,
            on_cancel=self.cancel_task,
            on_toggle_log=self._toggle_log_drawer,
        )
        self._dock.grid(row=3, column=0, columnspan=2, sticky="ew")

        self._update_rail_states()

    def _bind_shortcuts(self) -> None:
        mod = "Command" if sys.platform == "darwin" else "Control"
        self.bind(f"<{mod}-Key-1>", lambda _e: self.show_tab("source"))
        self.bind(f"<{mod}-Key-2>", lambda _e: self.show_tab("analyze"))
        self.bind(f"<{mod}-Key-3>", lambda _e: self.show_tab("review"))
        self.bind(f"<{mod}-Key-4>", lambda _e: self.show_tab("export"))
        self.bind(f"<{mod}-o>", lambda _e: self.show_tab("source"))
        self.bind(f"<{mod}-e>", lambda _e: self.show_tab("export"))
        self.bind("<Escape>", lambda _e: self.cancel_task())

    def _toggle_log_drawer(self) -> None:
        self._log_drawer_visible = not self._log_drawer_visible
        if self._log_drawer_visible:
            self._log_drawer.grid(row=2, column=0, columnspan=2, sticky="ew")
            self._dock.btn_log.configure(image=icon("chevron_down", size=14, color=T.ACCENT))
        else:
            self._log_drawer.grid_forget()
            self._dock.btn_log.configure(image=icon("chevron_down", size=14, color=T.TEXT_DIM))

    def _update_rail_states(self) -> None:
        has_video = self._state.video is not None
        out_dir = self._state.output_dir()
        has_folder = out_dir is not None and (out_dir.is_dir() if hasattr(out_dir, "is_dir") else bool(out_dir))
        source_done = has_video and has_folder

        has_analysis = self._state.analysis is not None
        has_approved = len(self._state.approved_clips()) >= 1
        export_done = bool(self._state.results) and any(r.ok for r in self._state.results)

        states: dict[str, tuple[str, str, str]] = {
            "source": (
                ("✓", T.OK, "Video loaded and output folder ready")
                if source_done
                else (("●", T.ACCENT, "Choose an output folder") if has_video else ("●", T.ACCENT, "Open a video to begin"))
            ),
            "analyze": (
                ("✓", T.OK, "Analysis complete")
                if has_analysis
                else (("●", T.ACCENT, "Ready to find clips") if has_video else ("🔒", T.TEXT_FAINT, "Open a video first"))
            ),
            "review": (
                ("✓", T.OK, f"{len(self._state.approved_clips())} selected for export")
                if has_approved
                else (("●", T.ACCENT, "Review and pick your favorite clips") if bool(self._state.clips) else ("🔒", T.TEXT_FAINT, "Analyze your video first"))
            ),
            "export": (
                ("✓", T.OK, f"{len(self._state.results)} clips exported")
                if export_done
                else (("●", T.ACCENT, "Ready to export") if has_approved else ("🔒", T.TEXT_FAINT, "Approve at least one clip first"))
            ),
        }

        for step_key, (symbol, color, lock_reason) in states.items():
            badge = self._step_badges[step_key]
            tt = self._step_tooltips[step_key]
            row = self._rail_btns[step_key]

            badge.configure(text=symbol, text_color=color)
            tt.update_text(lock_reason)

            is_active = step_key == self._active_step
            row.configure(fg_color=T.RAISED if is_active else "transparent")

            for w in row.winfo_children():
                if isinstance(w, ctk.CTkFrame):
                    for cw in w.winfo_children():
                        if isinstance(cw, ctk.CTkLabel) and cw != badge:
                            if is_active:
                                cw.configure(text_color=T.TEXT, font=font(size=13, weight="bold"))
                            else:
                                cw.configure(text_color=T.TEXT_DIM, font=font(size=13, weight="normal"))

    # ---------------------------------------------------- Host Protocol Implementation
    def start_task(self, kind: str, target: Callable[..., Any]) -> None:
        if self._state.busy():
            self.toasts.show("Please wait for the current task to finish.", kind="warn")
            return

        label_map = {
            "startup": "Checking system...",
            "probe": "Reading video...",
            "analyze": "Finding clips...",
            "rank": "Ranking clips...",
            "export": "Exporting clips...",
        }
        self.set_status(label_map.get(kind, f"Starting {kind}..."))
        self._dock.set_progress(task=kind.capitalize(), stage="Starting...", frac=0.0)

        task = BackgroundTask(kind=kind, target=target, bridge=self._state.bridge)
        self._state.task = task
        task.start()
        self._refresh_all_panels()
        self._update_rail_states()

    def cancel_task(self) -> None:
        if self._state.task:
            self.set_status("Cancelling...")
            self._dock.lbl_stage.configure(text="Cancelling...")
            self._state.task.cancel()

    def show_tab(self, name: str) -> None:
        low = name.lower()
        target = "source"
        if "analyze" in low or "2" in low:
            target = "analyze"
        elif "review" in low or "3" in low:
            target = "review"
        elif "export" in low or "4" in low:
            target = "export"

        if target == "analyze" and not self._state.video:
            self.toasts.show("Please open a video first.", kind="warn")
            return
        if target == "review" and not self._state.analysis:
            self.toasts.show("Analyze your video first to find clips.", kind="warn")
            return
        if target == "export" and not self._state.clips:
            self.toasts.show("No clips yet. Analyze your video first.", kind="warn")
            return

        self._active_step = target
        for k, ws in self._workspaces.items():
            if k == target:
                ws.grid(row=0, column=0, sticky="nsew")
                ws.refresh()
            else:
                ws.grid_forget()

        self._update_rail_states()

    def report_ui_error(self, context: str, exc: BaseException, log: bool = True) -> None:
        if log:
            logger.exception("UI Error in %s: %s", context, exc)
        now = time.monotonic()
        key = f"{context}:{type(exc).__name__}:{exc}"
        last_time = self._last_error_times.get(key, 0.0)
        if now - last_time >= 5.0:
            self._last_error_times[key] = now
            msg = f"Error in {context}: {exc}"
            self.set_status(msg[:80])
            self._log_drawer.append(f"[{time.strftime('%H:%M:%S')}] ERROR {context}: {exc}", level="error")

    def show_error(self, title: str, message: str) -> None:
        Dialog.show_error(self, title, message)

    def set_status(self, text: str) -> None:
        self._lbl_status.configure(text=text)

    def save_settings(self) -> None:
        try:
            save_settings(self._state.settings, self._state.dirs.config)
        except Exception as exc:
            logger.warning(f"Could not save settings: {exc}")

    def request_probe(self, path: Path) -> None:
        if not path.is_file():
            self.toasts.show(f"File not found: {path.name}", kind="error")
            return
        if self._state.hw is None:
            self.toasts.show("Hardware check still in progress. Please wait.", kind="warn")
            return

        ffprobe_bin = self._state.hw.ffprobe_path

        def _task(cancel: CancelToken, emit: Emitter) -> VideoInfo:
            cancel.raise_if_cancelled()
            return probe(ffprobe_bin, path)

        self.start_task("probe", _task)

    # ---------------------------------------------------- Startup & Events
    def _start_startup_sequence(self) -> None:
        def _task(cancel: CancelToken, emit: Emitter) -> HardwareInfo:
            emit.log("Checking system video tools and acceleration...")
            require_tools()
            cancel.raise_if_cancelled()
            return detect_hardware()

        self.start_task("startup", _task)

    def _run_self_test_dialog(self) -> None:
        from vvc.hardware import format_self_test, run_self_test
        rep = run_self_test(self._state.hw, self._state.dirs)
        Dialog.show_info(self, "System Check", format_self_test(rep))

    def _show_about_dialog(self) -> None:
        dlg = ctk.CTkToplevel(self)
        dlg.title("About Viral Video Clipper")
        dlg.configure(fg_color=T.SURFACE)
        dlg.resizable(False, False)
        dlg.transient(self)
        dlg.grab_set()
        apply_window_icon(dlg)
        dlg.after(250, lambda: apply_window_icon(dlg))

        card = ctk.CTkFrame(dlg, fg_color=T.SURFACE, corner_radius=T.R_MD, border_width=1, border_color=T.BORDER)
        card.pack(fill="both", expand=True, padx=16, pady=16)

        ctk.CTkLabel(card, text="", image=brand_logo(size=72)).pack(pady=(22, 10))
        ctk.CTkLabel(card, text="Viral Video Clipper", font=font(size=18, weight="bold"), text_color=T.TEXT).pack()
        ctk.CTkLabel(card, text=f"Version {vvc.__version__}", font=font(size=12), text_color=T.TEXT_DIM).pack(pady=(2, 12))
        ctk.CTkLabel(
            card,
            text="100% private, offline video clipping,\nsmart reframing, and animated captions.",
            font=font(size=12),
            text_color=T.TEXT_DIM,
            justify="center",
        ).pack(padx=28, pady=(0, 12))
        ctk.CTkLabel(
            card,
            text="Proprietary Freeware · © 2026 Aryan Singh",
            font=font(size=11),
            text_color=T.TEXT_FAINT,
        ).pack(pady=(0, 18))

        btn_row = ctk.CTkFrame(card, fg_color="transparent")
        btn_row.pack(fill="x", padx=20, pady=(0, 18))

        Button(
            btn_row,
            text="Close",
            variant="primary",
            command=dlg.destroy,
            width=96,
            height=32,
        ).pack(side="right", padx=(8, 0))

        Button(
            btn_row,
            text="System Check",
            variant="secondary",
            command=lambda: (dlg.destroy(), self._run_self_test_dialog()),
            width=120,
            height=32,
        ).pack(side="right")

        dlg.update_idletasks()
        try:
            px = self.winfo_rootx() + (self.winfo_width() - dlg.winfo_width()) // 2
            py = self.winfo_rooty() + (self.winfo_height() - dlg.winfo_height()) // 2
            dlg.geometry(f"+{max(10, px)}+{max(10, py)}")
        except Exception:
            pass

    def _pump_loop(self) -> None:
        if self._closing:
            return
        try:
            events = self._state.bridge.drain(max_items=100)
            for event in events:
                try:
                    self._handle_event(event)
                except Exception as exc:
                    logger.exception("Exception handling event: %s", exc)
                    self.report_ui_error("pump_loop", exc, log=False)
        finally:
            if not self._closing:
                try:
                    self._pump_after_id = self.after(50, self._pump_loop)
                except Exception:
                    pass

    def _handle_event(self, event: Event) -> None:
        if not hasattr(event, "kind"):
            raise ValueError(f"Malformed event object missing 'kind': {type(event)}")
        if isinstance(event, ProgressEvent):
            self._dock.set_progress(
                task=event.kind.capitalize(),
                stage=event.message,
                frac=event.fraction,
                eta_s=event.eta_s,
            )

        if event.kind == "startup":
            if isinstance(event, DoneEvent):
                if isinstance(event.payload, HardwareInfo):
                    self._state.hw = event.payload
                    has_hw = bool(event.payload.h264_encoder and event.payload.h264_encoder.hardware)
                    self._chip_gpu.set_content(
                        "GPU Accelerated" if has_hw else "CPU Mode",
                        kind="ok" if has_hw else "neutral",
                    )
                    self.set_status("Ready")
                    self.toasts.show("Ready to edit.", kind="ok")
                    self._refresh_all_panels()
            elif isinstance(event, ErrorEvent):
                self._chip_gpu.set_content("Tools Missing", kind="danger")
                self.set_status("Missing tools")
                for ws in self._workspaces.values():
                    ws.grid_forget()
                self._fatal_empty.grid(row=0, column=0, sticky="nsew")

        elif event.kind == "probe":
            self._ws_source.on_event(event)
            if isinstance(event, DoneEvent) and self._state.video:
                vid = self._state.video
                dur = fmt_duration(vid.duration)
                res = f"{vid.width}×{vid.height}"
                self._chip_project.set_content(f"{vid.path.name} ({dur} · {res})", kind="accent")
                self.set_status(f"Loaded: {vid.path.name}")
                self.toasts.show(f"Loaded {vid.path.name}", kind="info")
                self.show_tab("analyze")

        elif event.kind in ("analyze", "rank"):
            self._ws_analyze.on_event(event)
            if isinstance(event, DoneEvent):
                self.set_status("Analysis complete")
                self.toasts.show(f"Found {len(self._state.clips)} highlight clips!", kind="ok")
                self.show_tab("review")

        elif event.kind == "preview":
            self._ws_review.on_event(event)

        elif event.kind == "export":
            self._ws_export.on_event(event)
            if isinstance(event, DoneEvent):
                self.set_status("Export complete")
                self.toasts.show("All clips exported!", kind="ok")

        text_val = getattr(event, "text", None)
        if text_val is not None:
            self._log_drawer.append(f"[{time.strftime('%H:%M:%S')}] {text_val}", level=getattr(event, "level", "info"))

        if isinstance(event, (DoneEvent, ErrorEvent)):
            if self._state.task and self._state.task.kind == event.kind:
                self._state.task = None
            self._dock.reset("Ready")
            self._refresh_all_panels()
            self._update_rail_states()

    def _refresh_all_panels(self) -> None:
        for ws in self._workspaces.values():
            ws.refresh()
        self._update_rail_states()

    def _on_close(self) -> None:
        if self._state.busy():
            if not Dialog.confirm(
                self,
                "Confirm Exit",
                "A task is still running. Cancel it and quit?",
            ):
                return
            self.cancel_task()
            if self._state.task:
                self._state.task.join(timeout=2.0)

        self._closing = True
        if self._pump_after_id:
            try:
                self.after_cancel(self._pump_after_id)
            except Exception:
                pass
            self._pump_after_id = None

        geom = self.geometry()
        if geom:
            self._state.settings.window_geometry = geom
        self.save_settings()
        kill_active_processes()
        self.destroy()

    def destroy(self) -> None:
        self._closing = True
        if self._pump_after_id:
            try:
                self.after_cancel(self._pump_after_id)
            except Exception:
                pass
            self._pump_after_id = None
        super().destroy()


def run_app() -> int:
    """Entry point creating and running the desktop App."""
    app = App()
    app.mainloop()
    return 0
