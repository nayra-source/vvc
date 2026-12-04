"""Tests verifying Export workspace widget interactions mutate AppSettings and round-trip to disk."""
from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path
from typing import Any

if importlib.util.find_spec("customtkinter") is None:
    raise unittest.SkipTest("Legacy CustomTkinter GUI removed")

import customtkinter as ctk

from vvc.config import default_settings, load_settings, save_settings
from vvc.core.cache import AnalysisCache
from vvc.core.workers import UiBridge
from vvc.gui.panels.export_panel import ExportPanel
from vvc.gui.state import AppState
from vvc.hardware import detect_hardware
from vvc.models import (
    ScoredClip,
    VideoInfo,
)
from vvc.platform_utils import get_app_dirs


class MockHost:
    def __init__(self, config_dir: Path, state: AppState) -> None:
        self.config_dir = config_dir
        self.state = state
        self.saved_count = 0

    def busy(self) -> bool:
        return False

    def start_task(self, kind: str, target: Any) -> None:
        pass

    def cancel_task(self) -> None:
        pass

    def show_tab(self, name: str) -> None:
        pass

    def show_error(self, title: str, message: str) -> None:
        pass

    def set_status(self, text: str) -> None:
        pass

    def save_settings(self) -> None:
        save_settings(self.state.settings, self.config_dir)
        self.saved_count += 1

    def request_probe(self, path: Path) -> None:
        pass

    def report_ui_error(self, context: str, exc: BaseException) -> None:
        pass


def test_export_ui_binding() -> None:
    try:
        import tkinter as tk
        test_tk = tk.Tk()
        test_tk.withdraw()
        test_tk.destroy()
    except Exception as e:
        raise unittest.SkipTest(f"No graphical display available ({e})") from e

    with tempfile.TemporaryDirectory() as td:
        temp_dir = Path(td)
        config_dir = temp_dir / "config"
        config_dir.mkdir(parents=True, exist_ok=True)
        out_dir = temp_dir / "output"
        out_dir.mkdir(parents=True, exist_ok=True)

        settings = default_settings()
        settings.export.output_dir = out_dir
        hw = detect_hardware(settings)
        dirs = get_app_dirs()
        cache = AnalysisCache(temp_dir / "cache")
        bridge = UiBridge()

        state = AppState(
            settings=settings,
            hw=hw,
            dirs=dirs,
            cache=cache,
            bridge=bridge,
        )

        dummy_vid = VideoInfo(
            path=temp_dir / "dummy.mp4",
            duration=30.0,
            width=1920,
            height=1080,
            fps=30.0,
            video_codec="h264",
            audio_codec="aac",
            has_audio=True,
            size_bytes=10000,
        )
        state.video = dummy_vid

        clip = ScoredClip(
            id=1,
            rank=1,
            start=2.0,
            end=12.0,
            final_score=90,
            text_score=0.9,
            audio_score=0.9,
            visual_score=0.9,
            sentiment=0.5,
            wpm=150.0,
            boundary_quality=0.95,
            hook_text="Binding test clip hook",
            text="Binding test clip transcript",
            hook_mode="heuristic",
            approved=True,
        )
        state.clips = [clip]

        host = MockHost(config_dir, state)

        root = ctk.CTk()
        root.geometry("1200x800")
        root.withdraw()

        panel = ExportPanel(root, state=state, host=host)
        panel.pack(fill="both", expand=True)
        panel.refresh()
        root.update()

        # 1. Test Aspect change via button widget
        panel._on_aspect_clicked("9:16 Vertical")
        assert state.settings.export.aspect == "9:16 Vertical"
        panel._update_preview()
        chip_lbl = panel._chip_output_spec.lbl.cget("text")
        assert "9:16 Vertical" in chip_lbl

        # 2. Test Fit mode change via SegmentedControl
        panel._seg_fit.set("Fit with bars", notify=True)
        assert state.settings.export.fit == "Fit with bars"

        # 3. Test Format change via SegmentedControl
        panel._seg_format.set("MOV", notify=True)
        assert state.settings.export.ext == ".mov"

        # 4. Test Quality change via SegmentedControl
        panel._seg_qual.set("Maximum", notify=True)
        assert state.settings.export.quality == 2

        # 5. Test Fast Copy toggle
        panel._seg_mode.set("Fast Copy (Keyframes)", notify=True)
        assert state.settings.export.fast_copy is True

        # 6. Test Captions toggle
        panel._toggle_captions.set(True)
        panel._toggle_captions._on_toggled()
        assert state.settings.export.captions is True

        # 7. Test Caption Position
        panel._seg_cap_pos.set("Top", notify=True)
        assert state.settings.export.caption_style.position == "top"

        # 8. Test Name Template entry
        panel._entry_tmpl.delete(0, "end")
        panel._entry_tmpl.insert(0, "viral_{id}_{score}")
        panel._on_tmpl_focus_out()
        assert state.settings.export.name_template == "viral_{id}_{score}"

        # 9. Verify persistence and round-trip through save_settings / load_settings
        host.save_settings()
        loaded = load_settings(config_dir)
        assert loaded.export.aspect == "9:16 Vertical"
        assert loaded.export.fit == "Fit with bars"
        assert loaded.export.ext == ".mov"
        assert loaded.export.quality == 2
        assert loaded.export.fast_copy is True
        assert loaded.export.captions is True
        assert loaded.export.caption_style.position == "top"
        assert loaded.export.name_template == "viral_{id}_{score}"

        root.destroy()
        print("PASS test_export_ui_binding (all UI bindings and disk round-trips verified)")


if __name__ == "__main__":
    test_export_ui_binding()
