from __future__ import annotations

import dataclasses
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from bridge.handlers import BridgeContext
from bridge.task_handlers import (
    _cancel_prewarm,
    _prewarm_clips_async,
    handle_cache_clear,
    handle_export_start,
)
from vvc.config import PIPELINE_VERSION
from vvc.models import (
    AnalysisResult,
    ScoredClip,
    Segment,
    Transcript,
    VideoInfo,
    Word,
)


class TestPreviewPrewarmAndCache(unittest.TestCase):
    def _make_ctx(self, root: Path) -> BridgeContext:
        vid = root / "sample.mp4"
        vid.write_bytes(b"fake-video")
        ctx = BridgeContext(notify_fn=lambda _m, _p: None, config_dir=str(root / "cfg"))
        ctx.dirs = dataclasses.replace(
            ctx.dirs,
            cache=root / "cache",
            temp=root / "temp",
            models=root / "models",
            bin=root / "bin",
        )
        ctx.dirs.cache.mkdir(parents=True, exist_ok=True)
        ctx.dirs.temp.mkdir(parents=True, exist_ok=True)
        ctx.hw = object()
        vinfo = VideoInfo(
            path=vid,
            duration=10.0,
            fps=30.0,
            width=1280,
            height=720,
            has_audio=True,
            video_codec="h264",
            audio_codec="aac",
            size_bytes=16,
        )
        tr = Transcript(
            language="en",
            segments=[Segment(text="hello world", start=0.0, end=2.0, words=[Word("hello", 0.0, 0.5)])],
        )
        ctx.video = vinfo
        ctx.analysis = AnalysisResult(
            video=vinfo,
            transcript=tr,
            audio=None,
            visual=None,
            whisper_model="base",
            language_hint=None,
            pipeline_version=PIPELINE_VERSION,
            created_at=time.time(),
        )
        ctx.clips = [
            ScoredClip(
                id=1,
                rank=1,
                start=0.0,
                end=3.0,
                final_score=85,
                text_score=80.0,
                audio_score=80.0,
                visual_score=80.0,
                sentiment=0.1,
                wpm=120.0,
                boundary_quality=0.9,
                hook_text="hello world",
                text="hello world",
                hook_mode="heuristic",
                approved=True,
            ),
            ScoredClip(
                id=2,
                rank=2,
                start=3.0,
                end=6.0,
                final_score=75,
                text_score=70.0,
                audio_score=70.0,
                visual_score=70.0,
                sentiment=0.1,
                wpm=120.0,
                boundary_quality=0.9,
                hook_text="second clip",
                text="second clip",
                hook_mode="heuristic",
                approved=True,
            ),
        ]
        return ctx

    def test_export_start_preserves_previews_and_cache_clear_wipes_them(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ctx = self._make_ctx(Path(td))
            prev_dir = ctx.dirs.cache / "previews"
            prev_dir.mkdir(parents=True, exist_ok=True)
            prev_file = prev_dir / "prev_abc123.mp4"
            prev_file.write_bytes(b"mp4-preview-data")

            with patch("bridge.export_helpers.run_export_with_conflicts", return_value=[]):
                res = handle_export_start(ctx, {"settings": {"output_dir": td}})
                self.assertIn("task_id", res)
                if ctx.task is not None:
                    # Wait briefly for background export task thread to finish
                    deadline = time.time() + 2.0
                    while ctx.busy() and time.time() < deadline:
                        time.sleep(0.02)

            self.assertTrue(prev_file.is_file(), "handle_export_start must not delete previews")

            handle_cache_clear(ctx, {})
            self.assertFalse(prev_file.exists(), "handle_cache_clear must wipe previews")

    def test_prewarm_cancels_on_export_and_cache_clear(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ctx = self._make_ctx(Path(td))
            started = threading.Event()
            release = threading.Event()

            def _slow_render(**kwargs: object) -> Path:
                started.set()
                release.wait(timeout=2.0)
                return Path(str(kwargs["out_path"]))

            with patch("bridge.task_handlers._render_clip_preview_file", side_effect=_slow_render):
                tok = _prewarm_clips_async(ctx, ctx.hw, ctx.analysis, ctx.clips)
                self.assertTrue(started.wait(timeout=1.0))
                self.assertFalse(tok.is_set())

                with patch("bridge.export_helpers.run_export_with_conflicts", return_value=[]):
                    handle_export_start(ctx, {"settings": {"output_dir": td}})
                    self.assertTrue(tok.is_set(), "prewarm must be cancelled when export starts")
                    deadline = time.time() + 2.0
                    while ctx.busy() and time.time() < deadline:
                        time.sleep(0.02)

                tok2 = _prewarm_clips_async(ctx, ctx.hw, ctx.analysis, ctx.clips)
                self.assertFalse(tok2.is_set())
                handle_cache_clear(ctx, {})
                self.assertTrue(tok2.is_set(), "prewarm must be cancelled when cache is cleared")
                release.set()
                _cancel_prewarm()


if __name__ == "__main__":
    unittest.main()
