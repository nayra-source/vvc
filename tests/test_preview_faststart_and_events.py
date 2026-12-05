"""Tests for preview MP4 faststart, keyframe-at-start, preview_ready events, and cache cleanup."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from bridge.handlers import BridgeContext
from bridge.task_handlers import _emit_preview_ready, _preview_cache_key, cleanup_preview_cache
from vvc.media.preview import render_preview_clip
from vvc.models import CaptionStyle, ScoredClip


class PreviewFaststartAndEventsTests(unittest.TestCase):
    def test_render_preview_clip_has_faststart_keyframe_and_resolution(self) -> None:
        ffmpeg = shutil.which("ffmpeg")
        ffprobe = shutil.which("ffprobe")
        if not ffmpeg or not ffprobe:
            self.skipTest("ffmpeg/ffprobe not available")

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = root / "src.mp4"
            out = root / "prev.mp4"
            subprocess.run(
                [
                    ffmpeg, "-y", "-v", "error",
                    "-f", "lavfi", "-i", "testsrc=size=1280x720:rate=30:d=8",
                    "-f", "lavfi", "-i", "sine=frequency=440:d=8",
                    "-c:v", "libx264", "-preset", "ultrafast", "-g", "90", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", str(src),
                ],
                check=True,
            )

            render_preview_clip(Path(ffmpeg), src, 2.5, 5.5, out, max_height=480)
            self.assertTrue(out.is_file() and out.stat().st_size > 0)

            # Verify faststart: moov atom appears before mdat atom
            raw = out.read_bytes()
            moov_idx = raw.find(b"moov")
            mdat_idx = raw.find(b"mdat")
            self.assertGreater(moov_idx, 0)
            self.assertGreater(mdat_idx, 0)
            self.assertLess(moov_idx, mdat_idx, "moov must precede mdat (+faststart)")

            # Verify resolution <= 480p and keyframe at start
            probe_out = subprocess.check_output(
                [
                    ffprobe, "-v", "error", "-select_streams", "v:0",
                    "-show_entries", "stream=height,codec_name:format=duration",
                    "-of", "json", str(out),
                ],
                text=True,
            )
            info = json.loads(probe_out)
            self.assertEqual(info["streams"][0]["codec_name"], "h264")
            self.assertLessEqual(int(info["streams"][0]["height"]), 480)
            dur = float(info["format"]["duration"])
            self.assertGreater(dur, 2.5)
            self.assertLess(dur, 3.6)

            frame0 = subprocess.check_output(
                [
                    ffprobe, "-v", "error", "-select_streams", "v:0",
                    "-read_intervals", "%+#1", "-show_entries", "frame=key_frame",
                    "-of", "json", str(out),
                ],
                text=True,
            )
            frames = json.loads(frame0)["frames"]
            self.assertEqual(int(frames[0]["key_frame"]), 1)

    def test_preview_key_changes_on_trim_and_cleanup_age_size(self) -> None:
        p = Path("/tmp/video.mp4")
        st = CaptionStyle()
        k1 = _preview_cache_key(p, 1.0, 5.0, 480, "9:16 Vertical", "Crop to fill", True, True, st, None)
        k_trim = _preview_cache_key(p, 1.5, 5.0, 480, "9:16 Vertical", "Crop to fill", True, True, st, None)
        self.assertNotEqual(k1, k_trim)

        with tempfile.TemporaryDirectory() as td:
            cache_dir = Path(td)
            prev_dir = cache_dir / "previews"
            prev_dir.mkdir(parents=True)
            old_f = prev_dir / "prev_old.mp4"
            new_f = prev_dir / "prev_new.mp4"
            old_f.write_bytes(b"x" * 100)
            new_f.write_bytes(b"y" * 200)
            old_t = time.time() - (8 * 86400)
            os.utime(old_f, (old_t, old_t))

            res1 = cleanup_preview_cache(cache_dir, max_age_days=7.0, max_bytes=10_000_000, inflight_keys=set())
            self.assertEqual(res1["removed_ttl"], 1)
            self.assertFalse(old_f.exists())
            self.assertTrue(new_f.exists())

            res2 = cleanup_preview_cache(cache_dir, max_age_days=7.0, max_bytes=50, inflight_keys=set())
            self.assertEqual(res2["removed_lru"], 1)
            self.assertFalse(new_f.exists())

    def test_emit_preview_ready_puts_item_event(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ctx = BridgeContext(notify_fn=lambda _m, _p: None, config_dir=str(Path(td) / "cfg"))
            clip = ScoredClip(
                id=1, rank=1, start=1.0, end=5.0, final_score=90,
                text_score=90.0, audio_score=80.0, visual_score=85.0,
                sentiment=0.5, wpm=120.0, boundary_quality=0.9,
                hook_text="Wait", text="Wait", hook_mode="heuristic",
            )
            _emit_preview_ready(ctx, Path("/tmp/v.mp4"), clip, ctx.settings.export, Path("/tmp/prev.mp4"))
            evs = ctx.bridge.drain()
            self.assertEqual(len(evs), 1)
            self.assertEqual(evs[0].name, "preview_ready")
            self.assertEqual(evs[0].payload["path"], "/tmp/prev.mp4")
