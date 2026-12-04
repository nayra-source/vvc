"""Comprehensive test suite for reframing, export, face-aware crop, and preview helpers."""
from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path
import numpy as np

from vvc.config import (
    FIT_BARS,
    FIT_BLUR,
    FIT_CROP,
    _migrate_aspect,
    _migrate_fit,
)
from vvc.core.events import CancelToken, Emitter
from vvc.hardware import detect_hardware
from vvc.media.export import export_clips
from vvc.media.probe import probe
from vvc.media.reframe import (
    build_reframe,
    compute_crop_path,
    final_size,
    piecewise_linear_expr,
    preview_filter,
    static_reframe,
)
from vvc.models import (
    ExportSettings,
    ScoredClip,
    VisualFeatures,
    VVCError,
)
from vvc.platform_utils import popen_kwargs, require_tools


def generate_test_video(path: Path, width: int = 1920, height: int = 1080, duration: float = 4.0) -> None:
    ffmpeg, _ = require_tools()
    cmd = [
        str(ffmpeg),
        "-y",
        "-f", "lavfi",
        "-i", f"testsrc=size={width}x{height}:rate=30",
        "-f", "lavfi",
        "-i", "sine=frequency=1000:sample_rate=48000",
        "-t", f"{duration:.3f}",
        "-c:v", "libx264",
        "-preset", "ultrafast",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", "128k",
        str(path),
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **popen_kwargs())


def make_scored_clip(clip_id: int, start: float, end: float, title: str = "Test") -> ScoredClip:
    return ScoredClip(
        id=clip_id,
        rank=1,
        start=start,
        end=end,
        final_score=90,
        text_score=0.9,
        audio_score=0.9,
        visual_score=0.9,
        sentiment=0.5,
        wpm=150.0,
        boundary_quality=0.8,
        hook_text=title,
        text=title,
        hook_mode="heuristic",
        approved=True,
    )


class TestReframeExport(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp_class = tempfile.TemporaryDirectory()
        cls.source_path = Path(cls.tmp_class.name) / "source_1080p.mp4"
        generate_test_video(cls.source_path, 1920, 1080, 4.0)
        cls.hw = detect_hardware()
        cls.video_info = probe(cls.hw.ffprobe_path, cls.source_path)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.tmp_class.cleanup()

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_migration_helpers(self) -> None:
        self.assertEqual(_migrate_aspect("9:16"), "9:16 Vertical")
        self.assertEqual(_migrate_aspect("1:1"), "1:1 Square")
        self.assertEqual(_migrate_aspect("16:9"), "16:9 Landscape")
        self.assertEqual(_migrate_aspect("original"), "Original")
        self.assertEqual(_migrate_aspect("unknown_xyz"), "Original")

        self.assertEqual(_migrate_fit("crop-to-fill"), FIT_CROP)
        self.assertEqual(_migrate_fit("fit-with-pad"), FIT_BARS)
        self.assertEqual(_migrate_fit("blur"), FIT_BLUR)

    def test_reframe_plan_unknown_aspect_raises(self) -> None:
        with self.assertRaises(VVCError):
            static_reframe("unknown_aspect", FIT_CROP, 1920, 1080)
        with self.assertRaises(VVCError):
            build_reframe("unknown_aspect", FIT_CROP, self.video_info, None, 0.0, 2.0, False)

    def test_export_9_16_crop_to_fill(self) -> None:
        clip = make_scored_clip(1, 0.5, 2.5, "Clip 9:16")
        settings = ExportSettings(
            output_dir=self.tmp_path / "out_9_16",
            ext=".mp4",
            aspect="9:16 Vertical",
            fit=FIT_CROP,
            fast_copy=False,
            captions=False,
        )
        cancel = CancelToken()
        emit = Emitter("test", lambda _: None)

        results = export_clips(
            video=self.video_info,
            clips=[clip],
            settings=settings,
            transcript=None,
            visual=None,
            hw=self.hw,
            emit=emit,
            cancel=cancel,
        )
        self.assertEqual(len(results), 1)
        r = results[0]
        self.assertTrue(r.ok, f"Export failed: {r.error}")
        self.assertIsNotNone(r.path)
        assert r.path is not None
        self.assertTrue(r.path.exists())

        out_meta = probe(self.hw.ffprobe_path, r.path)
        self.assertGreater(out_meta.height, out_meta.width)
        ratio = out_meta.width / out_meta.height
        target_ratio = 9.0 / 16.0
        self.assertAlmostEqual(ratio, target_ratio, delta=0.015)
        self.assertEqual(out_meta.width % 2, 0)
        self.assertEqual(out_meta.height % 2, 0)

    def test_export_fit_blur(self) -> None:
        clip = make_scored_clip(2, 0.5, 2.5, "Clip Blur")
        settings = ExportSettings(
            output_dir=self.tmp_path / "out_blur",
            ext=".mp4",
            aspect="9:16 Vertical",
            fit=FIT_BLUR,
            fast_copy=False,
            captions=False,
        )
        cancel = CancelToken()
        emit = Emitter("test", lambda _: None)

        results = export_clips(
            video=self.video_info,
            clips=[clip],
            settings=settings,
            transcript=None,
            visual=None,
            hw=self.hw,
            emit=emit,
            cancel=cancel,
        )
        self.assertEqual(len(results), 1)
        r = results[0]
        self.assertTrue(r.ok, f"Export failed: {r.error}")
        self.assertIsNotNone(r.path)
        assert r.path is not None

        out_meta = probe(self.hw.ffprobe_path, r.path)
        ratio = out_meta.width / out_meta.height
        target_ratio = 9.0 / 16.0
        self.assertAlmostEqual(ratio, target_ratio, delta=0.015)

    def test_export_resolution_scaling(self) -> None:
        clip = make_scored_clip(3, 0.5, 2.0, "Clip Scaled")
        settings = ExportSettings(
            output_dir=self.tmp_path / "out_scale",
            ext=".mp4",
            aspect="9:16 Vertical",
            fit=FIT_CROP,
            output_height=1920,
            fast_copy=False,
            captions=False,
        )
        cancel = CancelToken()
        emit = Emitter("test", lambda _: None)

        results = export_clips(
            video=self.video_info,
            clips=[clip],
            settings=settings,
            transcript=None,
            visual=None,
            hw=self.hw,
            emit=emit,
            cancel=cancel,
        )
        self.assertEqual(len(results), 1)
        r = results[0]
        self.assertTrue(r.ok, f"Export failed: {r.error}")
        self.assertIsNotNone(r.path)
        assert r.path is not None

        out_meta = probe(self.hw.ffprobe_path, r.path)
        self.assertEqual(out_meta.height, 1920)
        self.assertEqual(out_meta.width, 1080)

    def test_face_aware_crop_path_and_eval(self) -> None:
        # Construct synthetic VisualFeatures with moving face
        step_s = 0.25
        n_samples = 40  # 10s
        # Face moving from left (0.2) to right (0.8)
        face_cx = np.linspace(0.2, 0.8, n_samples)
        face_cy = np.full(n_samples, 0.3)
        face_w = np.full(n_samples, 0.2)
        face_h = np.full(n_samples, 0.2)

        vis = VisualFeatures(
            step_s=step_s,
            duration=10.0,
            frame_w=1920,
            frame_h=1080,
            motion=np.zeros(n_samples),
            cuts=[],
            face_cx=face_cx,
            face_cy=face_cy,
            face_w=face_w,
            face_h=face_h,
            face_backend="yunet",
        )

        crop_w, crop_h = 608, 1080
        keypoints = compute_crop_path(vis, 0.0, 4.0, 1920, 1080, crop_w, crop_h)
        self.assertGreater(len(keypoints), 1)
        self.assertLessEqual(len(keypoints), 24)

        expr = piecewise_linear_expr([(p[0], float(p[1])) for p in keypoints])
        self.assertTrue(expr)

        # Test real ffmpeg execution of crop filter with this expression
        ffmpeg, _ = require_tools()
        out_test = self.tmp_path / "crop_test.mp4"
        cmd = [
            str(ffmpeg),
            "-y",
            "-ss", "0",
            "-i", str(self.source_path),
            "-t", "2.0",
            "-vf", f"crop={crop_w}:{crop_h}:x='{expr}':y=0",
            "-c:v", "libx264",
            "-preset", "ultrafast",
            "-an",
            str(out_test),
        ]
        res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, **popen_kwargs())
        self.assertEqual(res.returncode, 0, f"FFmpeg crop failed: {res.stderr.decode('utf-8', errors='replace')}")
        self.assertTrue(out_test.exists())
        meta = probe(self.hw.ffprobe_path, out_test)
        self.assertEqual(meta.width, crop_w)
        self.assertEqual(meta.height, crop_h)

    def test_face_aware_low_coverage_fallback(self) -> None:
        # Only 5% coverage
        n_samples = 40
        face_cx = np.full(n_samples, np.nan)
        face_cx[0] = 0.5
        face_cx[1] = 0.5
        vis = VisualFeatures(
            step_s=0.25,
            duration=10.0,
            frame_w=1920,
            frame_h=1080,
            motion=np.zeros(n_samples),
            cuts=[],
            face_cx=face_cx,
            face_cy=np.full(n_samples, np.nan),
            face_w=np.full(n_samples, np.nan),
            face_h=np.full(n_samples, np.nan),
            face_backend="yunet",
        )
        plan = build_reframe("9:16 Vertical", FIT_CROP, self.video_info, vis, 0.0, 4.0, face_aware=True)
        self.assertFalse(plan.dynamic)
        self.assertTrue(any("below 15% threshold" in n for n in plan.notes))

    def test_preview_helpers(self) -> None:
        vf_str, pw, ph = preview_filter("9:16 Vertical", FIT_CROP, self.video_info, None, 0.0, 2.0, False)
        self.assertTrue("crop=" in vf_str)
        self.assertEqual(pw, 606)
        self.assertEqual(ph, 1080)

        # final_size calculation
        fw, fh = final_size("9:16 Vertical", FIT_CROP, 1920, 1080, output_height=0)
        self.assertEqual((fw, fh), (606, 1080))

        fw_scaled, fh_scaled = final_size("9:16 Vertical", FIT_CROP, 1920, 1080, output_height=1920)
        self.assertEqual((fw_scaled, fh_scaled), (1080, 1920))

    def test_export_speaker_focus_no_debug_file(self) -> None:
        import os

        out_dir = self.tmp_path / "out_speaker_focus"
        clip = make_scored_clip(3, 0.5, 2.5, "Speaker Focus")
        settings = ExportSettings(
            output_dir=out_dir,
            ext=".mp4",
            aspect="9:16 Vertical",
            fit=FIT_CROP,
            fast_copy=False,
            captions=False,
            speaker_focus=True,
        )
        cancel = CancelToken()
        emit = Emitter("test", lambda _: None)
        prev = os.environ.pop("VVC_DEBUG_ASD", None)
        try:
            results = export_clips(
                video=self.video_info,
                clips=[clip],
                settings=settings,
                transcript=None,
                visual=None,
                hw=self.hw,
                emit=emit,
                cancel=cancel,
            )
        finally:
            if prev is not None:
                os.environ["VVC_DEBUG_ASD"] = prev

        self.assertEqual(len(results), 1)
        r = results[0]
        self.assertTrue(r.ok, f"Export failed: {r.error}")
        assert r.path is not None
        files = sorted(p.name for p in out_dir.iterdir())
        self.assertEqual(files, sorted([r.path.name, "viral_report.csv", "viral_report.json"]))
        self.assertFalse(any("_debug" in name for name in files))


if __name__ == "__main__":
    unittest.main()
