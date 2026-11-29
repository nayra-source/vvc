"""Comprehensive matrix tests verifying reframing: aspects × fits × face-aware × formats.

Tests real video generation via FFmpeg lavfi, reframe execution through export_clips,
and asserts output video dimensions, container format, and notes via ffprobe.
"""
from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path
from typing import Any
import numpy as np

from vvc.config import default_settings
from vvc.core.events import CancelToken, Emitter
from vvc.hardware import detect_hardware
from vvc.media.export import export_clips
from vvc.media.probe import probe
from vvc.models import (
    ExportSettings,
    ScoredClip,
    Segment,
    Transcript,
    VisualFeatures,
    Word,
)
from vvc.platform_utils import resolve_tool


def test_reframe_matrix() -> None:
    ffmpeg_bin = resolve_tool("ffmpeg") or Path("ffmpeg")
    ffprobe_bin = resolve_tool("ffprobe") or Path("ffprobe")

    with tempfile.TemporaryDirectory() as td:
        temp_dir = Path(td)
        src_video = temp_dir / "matrix_src.mp4"

        # Generate a 3-second 1920x1080 source video with sine audio
        cmd = [
            str(ffmpeg_bin),
            "-y",
            "-f", "lavfi",
            "-i", "testsrc=size=1920x1080:rate=25:duration=3",
            "-f", "lavfi",
            "-i", "sine=frequency=440:duration=3",
            "-c:v", "libx264",
            "-pix_fmt", "yuv420p",
            "-c:a", "aac",
            str(src_video),
        ]
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        info = probe(ffprobe_bin, src_video)

        # Create synthetic visual features with face in center
        visual = VisualFeatures(
            step_s=0.5,
            duration=info.duration,
            frame_w=info.width,
            frame_h=info.height,
            motion=np.zeros(6, dtype=np.float32) + 0.5,
            cuts=[],
            face_cx=np.zeros(6, dtype=np.float32) + 0.5,
            face_cy=np.zeros(6, dtype=np.float32) + 0.5,
            face_w=np.zeros(6, dtype=np.float32) + 0.3,
            face_h=np.zeros(6, dtype=np.float32) + 0.3,
            face_backend="none",
        )

        transcript = Transcript(
            language="en",
            segments=[
                Segment(
                    text="Testing viral subtitles",
                    start=0.5,
                    end=2.5,
                    words=[
                        Word("Testing", 0.5, 1.2, 0.99),
                        Word("viral", 1.2, 1.8, 0.99),
                        Word("subtitles", 1.8, 2.5, 0.99),
                    ],
                )
            ],
        )

        clip = ScoredClip(
            id=1,
            rank=1,
            start=0.5,
            end=2.5,
            final_score=90,
            text_score=0.9,
            audio_score=0.9,
            visual_score=0.9,
            sentiment=0.5,
            wpm=150.0,
            boundary_quality=0.9,
            hook_text="Testing viral subtitles",
            text="Testing viral subtitles",
            hook_mode="heuristic",
            approved=True,
        )

        settings = default_settings()
        hw = detect_hardware(settings)

        # Matrix combinations to test
        # Format, Aspect, Fit, Face-Aware, Expected (w, h)
        test_cases = [
            # 1. 9:16 Vertical, Crop to fill, face-aware True -> MP4
            (".mp4", "9:16 Vertical", "Crop to fill", True, 606, 1080),
            # 2. 9:16 Vertical, Fit with bars -> MOV (1080x1920 canvas)
            (".mov", "9:16 Vertical", "Fit with bars", False, 1080, 1920),
            # 3. 1:1 Square, Crop to fill -> MKV
            (".mkv", "1:1 Square", "Crop to fill", False, 1080, 1080),
            # 4. 1:1 Square, Blur background -> WEBM
            (".webm", "1:1 Square", "Blur background", False, 1080, 1080),
            # 5. 4:5 Vertical, Crop to fill -> MP4
            (".mp4", "4:5 Vertical", "Crop to fill", True, 864, 1080),
            # 6. Original aspect, Fast copy -> MP4
            (".mp4", "Original", "Crop to fill", False, 1920, 1080),
        ]

        emitter = Emitter("export", lambda e: None)

        for ext, aspect, fit, face_aware, exp_w, exp_h in test_cases:
            out_subdir = temp_dir / f"out_{aspect.replace(':', '_').replace(' ', '_')}_{fit.replace(' ', '_')}_{ext.lstrip('.')}"
            out_subdir.mkdir(parents=True, exist_ok=True)

            exp_settings = ExportSettings(
                output_dir=out_subdir,
                ext=ext,
                quality=1,
                fast_copy=(aspect == "Original"),
                aspect=aspect,
                fit=fit,
                face_aware=face_aware,
                captions=(aspect != "Original" and hw.has_subtitles_filter),
                use_hw_encoder=False,  # Test software baseline across all formats
            )

            cancel = CancelToken()
            results = export_clips(
                video=info,
                clips=[clip],
                settings=exp_settings,
                transcript=transcript if exp_settings.captions else None,
                visual=visual,
                hw=hw,
                emit=emitter,
                cancel=cancel,
            )

            assert len(results) == 1, f"Expected 1 result for {aspect} {fit} {ext}"
            r = results[0]
            assert r.ok is True, f"Export failed for {aspect} {fit} {ext}: {r.error}"
            assert r.path is not None and r.path.exists()
            assert r.path.suffix.lower() == ext

            out_info = probe(ffprobe_bin, r.path)
            assert out_info.width == exp_w, f"Width mismatch for {aspect} {fit}: got {out_info.width}, expected {exp_w}"
            assert out_info.height == exp_h, f"Height mismatch for {aspect} {fit}: got {out_info.height}, expected {exp_h}"

            # If aspect was non-original, assert reframing note is present
            if aspect != "Original":
                assert any(f"Aspect ratio {aspect}" in note for note in r.notes), f"Missing aspect note in {r.notes}"

            print(f"  [OK] Matrix case {aspect} ({fit}) -> {ext} ({out_info.width}x{out_info.height})")


def test_hardware_encoder_fallback() -> None:
    """Assert export_clips catches primary encoder failure and retries with software fallback."""
    import vvc.media.export as exp_mod
    from vvc.models import VVCError

    ffprobe_bin = resolve_tool("ffprobe") or Path("ffprobe")
    ffmpeg_bin = resolve_tool("ffmpeg") or Path("ffmpeg")

    with tempfile.TemporaryDirectory() as td:
        temp_dir = Path(td)
        src_video = temp_dir / "fallback_src.mp4"
        cmd = [
            str(ffmpeg_bin), "-y",
            "-f", "lavfi", "-i", "testsrc=size=640x360:rate=25:duration=2",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
            str(src_video),
        ]
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        info = probe(ffprobe_bin, src_video)

        clip = ScoredClip(
            id=1, rank=1, start=0.0, end=1.5, final_score=95,
            text_score=0.9, audio_score=0.9, visual_score=0.9,
            sentiment=0.5, wpm=140.0, boundary_quality=0.9,
            hook_text="Fallback test", text="Fallback test",
            hook_mode="heuristic", approved=True,
        )

        settings = default_settings()
        hw = detect_hardware(settings)
        out_subdir = temp_dir / "out_fallback"
        out_subdir.mkdir(parents=True, exist_ok=True)

        exp_settings = ExportSettings(
            output_dir=out_subdir,
            ext=".mp4",
            quality=1,
            fast_copy=False,
            aspect="9:16 Vertical",
            fit="Crop to fill",
            face_aware=False,
            captions=False,
            use_hw_encoder=True,
        )

        real_run_ffmpeg = exp_mod.run_ffmpeg
        calls = []

        def failing_run_ffmpeg(*args: Any, **kwargs: Any) -> None:
            calls.append(True)
            if len(calls) == 1:
                # Primary encode fails simulated hardware encoder error
                raise VVCError("Simulated hardware encoder error: videotoolbox crashed")
            return real_run_ffmpeg(*args, **kwargs)

        exp_mod.run_ffmpeg = failing_run_ffmpeg
        try:
            results = export_clips(
                video=info,
                clips=[clip],
                settings=exp_settings,
                transcript=None,
                visual=None,
                hw=hw,
                emit=Emitter("export", lambda e: None),
                cancel=CancelToken(),
            )
        finally:
            exp_mod.run_ffmpeg = real_run_ffmpeg

        assert len(results) == 1
        r = results[0]
        assert r.ok is True, f"Fallback export should succeed, but got error: {r.error}"
        assert any("software fallback" in n.lower() for n in r.notes), f"Expected fallback note, got: {r.notes}"
        assert r.path is not None and r.path.exists()
        print("  [OK] Hardware encoder retry fallback succeeded")


if __name__ == "__main__":
    test_reframe_matrix()
    test_hardware_encoder_fallback()
    print("PASS test_reframe_matrix")
