"""Verification tests for Phase 5 Export Workspace and GUI components."""
from __future__ import annotations

import importlib.util
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any

if importlib.util.find_spec("customtkinter") is None:
    raise unittest.SkipTest("Legacy CustomTkinter GUI removed")

import customtkinter as ctk

from vvc.config import default_settings
from vvc.core.cache import AnalysisCache
from vvc.core.events import CancelToken, DoneEvent, Emitter, ItemEvent, ProgressEvent
from vvc.core.workers import UiBridge
from vvc.gui.controllers import ExportController
from vvc.gui.panels.export_panel import ExportPanel
from vvc.gui.state import AppState
from vvc.hardware import detect_hardware
from vvc.media.export import export_clips
from vvc.media.probe import probe
from vvc.media.reframe import final_size, preview_filter
from vvc.models import (
    AnalysisResult,
    AudioFeatures,
    ScoredClip,
    Segment,
    Transcript,
    VisualFeatures,
    Word,
)
from vvc.platform_utils import get_app_dirs, resolve_tool


class MockHost:
    """Mock host implementing PanelHost interface for test harness."""

    def __init__(self) -> None:
        self.tasks: list[tuple[str, Any]] = []
        self.tabs_shown: list[str] = []
        self.errors: list[tuple[str, str]] = []
        self.saved_settings_count = 0

    def start_task(self, kind: str, target: Any) -> None:
        self.tasks.append((kind, target))

    def cancel_task(self) -> None:
        pass

    def show_tab(self, name: str) -> None:
        self.tabs_shown.append(name)

    def show_error(self, title: str, message: str) -> None:
        self.errors.append((title, message))

    def set_status(self, text: str) -> None:
        pass

    def save_settings(self) -> None:
        self.saved_settings_count += 1

    def request_probe(self, path: Path) -> None:
        pass

    def report_ui_error(self, context: str, exc: BaseException) -> None:
        pass


def generate_synthetic_video_and_data(temp_dir: Path) -> tuple[AppState, list[ScoredClip]]:
    import subprocess
    import numpy as np

    ffmpeg = resolve_tool("ffmpeg") or Path("ffmpeg")
    ffprobe = resolve_tool("ffprobe") or Path("ffprobe")

    video_path = temp_dir / "test_synth.mp4"
    # Generate 4-second 1920x1080 test video with audio
    cmd = [
        str(ffmpeg),
        "-y",
        "-f", "lavfi",
        "-i", "testsrc=size=1920x1080:rate=25:duration=4",
        "-f", "lavfi",
        "-i", "sine=frequency=440:duration=4",
        "-c:v", "libx264",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        str(video_path),
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    info = probe(ffprobe, video_path)

    # Synthetic transcript
    seg = Segment(
        text="This is an awesome test clip with high viral potential.",
        start=0.5,
        end=3.5,
        words=[
            Word("This", 0.5, 0.8, 0.99),
            Word("is", 0.8, 1.0, 0.99),
            Word("an", 1.0, 1.2, 0.99),
            Word("awesome", 1.2, 1.8, 0.99),
            Word("test", 1.8, 2.2, 0.99),
            Word("clip", 2.2, 2.6, 0.99),
            Word("moment", 2.6, 3.5, 0.99),
        ],
    )
    transcript = Transcript(language="en", segments=[seg])

    audio = AudioFeatures(
        hop_s=0.1,
        duration=info.duration,
        rms_db=np.zeros(40, dtype=np.float32) - 20.0,
        silent=np.zeros(40, dtype=bool),
        spikes=np.zeros(40, dtype=bool),
        onset=np.zeros(40, dtype=np.float32),
    )

    visual = VisualFeatures(
        step_s=0.5,
        duration=info.duration,
        frame_w=info.width,
        frame_h=info.height,
        motion=np.zeros(8, dtype=np.float32) + 0.5,
        cuts=[],
        face_cx=np.zeros(8, dtype=np.float32) + 0.5,
        face_cy=np.zeros(8, dtype=np.float32) + 0.5,
        face_w=np.zeros(8, dtype=np.float32) + 0.2,
        face_h=np.zeros(8, dtype=np.float32) + 0.2,
        face_backend="none",
    )

    analysis = AnalysisResult(
        video=info,
        transcript=transcript,
        audio=audio,
        visual=visual,
        whisper_model="base",
        language_hint="en",
        pipeline_version=1,
        created_at=time.time(),
    )

    # 2 synthetic clips
    clip1 = ScoredClip(
        id=1,
        rank=1,
        start=0.5,
        end=2.5,
        final_score=85,
        text_score=80.0,
        audio_score=82.0,
        visual_score=88.0,
        sentiment=0.5,
        wpm=150.0,
        boundary_quality=0.9,
        hook_text="This is an awesome test clip",
        text="This is an awesome test clip",
        hook_mode="heuristic",
        approved=True,
    )
    clip2 = ScoredClip(
        id=2,
        rank=2,
        start=1.5,
        end=3.5,
        final_score=78,
        text_score=75.0,
        audio_score=80.0,
        visual_score=75.0,
        sentiment=0.4,
        wpm=140.0,
        boundary_quality=0.85,
        hook_text="Test clip moment",
        text="Test clip moment",
        hook_mode="heuristic",
        approved=True,
    )

    settings = default_settings()
    settings.export.output_dir = temp_dir / "output"
    settings.export.output_dir.mkdir(parents=True, exist_ok=True)

    dirs = get_app_dirs()
    hw = detect_hardware(settings)
    cache = AnalysisCache(temp_dir / "cache")
    bridge = UiBridge()

    state = AppState(
        settings=settings,
        hw=hw,
        dirs=dirs,
        cache=cache,
        bridge=bridge,
    )
    state.video = info
    state.analysis = analysis
    state.clips = [clip1, clip2]

    return state, [clip1, clip2]


def test_export_controller_aspect_and_preview_filters() -> None:
    """Test 1: Drive ExportController through aspects and verify preview filter changes."""
    with tempfile.TemporaryDirectory() as td:
        temp_dir = Path(td)
        state, clips = generate_synthetic_video_and_data(temp_dir)
        ctrl = ExportController(state=state)

        # 1. Default Original
        ctrl.set_aspect_by_label("Original")
        assert state.settings.export.aspect == "Original"
        vf, out_w, out_h = preview_filter(
            aspect="Original",
            fit=state.settings.export.fit,
            info=state.video,  # type: ignore
            visual=state.analysis.visual,  # type: ignore
            t0=0.5,
            t1=2.5,
            face_aware=state.settings.export.face_aware,
        )
        assert out_w == 1920
        assert out_h == 1080

        # 2. Switch to 9:16 Vertical
        ctrl.set_aspect_by_label("9:16 Vertical")
        assert state.settings.export.aspect == "9:16 Vertical"
        fw, fh = final_size("9:16 Vertical", "Crop to fill", 1920, 1080, output_height=0)
        assert fw == 606
        assert fh == 1080

        vf_916, out_w_916, out_h_916 = preview_filter(
            aspect="9:16 Vertical",
            fit="Crop to fill",
            info=state.video,  # type: ignore
            visual=state.analysis.visual,  # type: ignore
            t0=0.5,
            t1=2.5,
            face_aware=False,
        )
        assert "crop=606:1080" in vf_916
        assert out_w_916 == 606
        assert out_h_916 == 1080

        # 3. Switch to 1:1 Square with Blur background
        ctrl.set_aspect_by_label("1:1 Square")
        ctrl.set_fit("Blur background")
        assert state.settings.export.aspect == "1:1 Square"
        assert state.settings.export.fit == "Blur background"
        fw_sq, fh_sq = final_size("1:1 Square", "Blur background", 1920, 1080, output_height=0)
        assert fw_sq == 1080
        assert fh_sq == 1080

        # 4. Face-aware toggle eligibility
        ctrl.set_fit("Crop to fill")
        assert ctrl.can_enable_face_aware() is True
        ctrl.set_aspect_by_label("16:9 Landscape")
        assert ctrl.can_enable_face_aware() is False


def test_export_panel_gui_interaction_and_export_run() -> None:
    """Test 2: Instantiate ExportPanel, verify controls and run synthetic clip export."""
    with tempfile.TemporaryDirectory() as td:
        temp_dir = Path(td)
        state, clips = generate_synthetic_video_and_data(temp_dir)
        host = MockHost()

        try:
            root = ctk.CTk()
            root.geometry("1200x800")
            root.title("Export Panel Test")
            root.update_idletasks()
            root.update()
        except Exception as exc:
            print(f"SKIP: Display unavailable ({exc})")
            return

        panel = ExportPanel(root, state=state, host=host)
        panel.pack(fill="both", expand=True)
        panel.refresh()
        root.update_idletasks()
        root.update()

        # Check export button text shows 2 approved clips
        assert "Export 2 Approved Clip(s)" in panel._btn_export.cget("text")
        assert panel._btn_export.cget("state") == "normal"

        # Click 9:16 aspect button
        panel._on_aspect_clicked("9:16 Vertical")
        assert state.settings.export.aspect == "9:16 Vertical"

        # Check chip text
        panel._update_preview()
        chip_text = panel._chip_output_spec.lbl.cget("text")
        assert "9:16 Vertical" in chip_text
        assert "606×1080" in chip_text

        # Now test real export execution of the 2 synthetic clips
        out_dir = state.settings.export.output_dir
        assert out_dir is not None

        cancel = CancelToken()
        emitter = Emitter("export", lambda e: None)
        exported = export_clips(
            video=state.video,  # type: ignore
            clips=clips,
            settings=state.settings.export,
            transcript=state.analysis.transcript if state.analysis else None,
            visual=state.analysis.visual if state.analysis else None,
            hw=state.hw,  # type: ignore
            emit=emitter,
            cancel=cancel,
        )

        assert len(exported) == 2
        for r in exported:
            assert r.ok is True
            assert r.path is not None
            assert r.path.exists()
            assert any("Aspect ratio 9:16 Vertical" in n for n in r.notes)

            # Probe exported clip to assert portrait dimensions
            p_info = probe(resolve_tool("ffprobe") or Path("ffprobe"), r.path)
            assert p_info.width == 606
            assert p_info.height == 1080

        # Simulate ItemEvent and DoneEvent to GUI panel
        for r in exported:
            panel.on_event(ItemEvent(kind="export", name="clip_exported", payload=r))
        panel.on_event(DoneEvent(kind="export", payload=exported))
        panel.on_event(ProgressEvent(kind="export", stage="export", fraction=1.0, message="Export complete"))
        panel.refresh()
        root.update_idletasks()
        root.update()

        assert panel._card_summary.winfo_ismapped()
        print("PASS test_export_panel_gui_interaction_and_export_run")
        root.destroy()


if __name__ == "__main__":
    test_export_controller_aspect_and_preview_filters()
    print("PASS test_export_controller_aspect_and_preview_filters")
    test_export_panel_gui_interaction_and_export_run()
