from __future__ import annotations

import dataclasses
import tempfile
import time
import unittest
from pathlib import Path

import numpy as np

from bridge.handlers import BridgeContext
from bridge.task_handlers import handle_analysis_is_cached, handle_cache_clear, handle_cache_info
from vvc.config import PIPELINE_VERSION
from vvc.core.cache import AnalysisCache
from vvc.models import (
    AnalysisResult,
    AudioFeatures,
    ScoredClip,
    Segment,
    Transcript,
    VideoInfo,
    VisualFeatures,
    Word,
)


class TestCacheClear(unittest.TestCase):
    def test_clear_cache_wipes_disk_and_memory_and_preserves_models(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            vid = root / "sample.mp4"
            vid.write_bytes(b"fake-video-bytes")

            ctx = BridgeContext(notify_fn=lambda _m, _p: None, config_dir=str(root / "cfg"))
            ctx.dirs = dataclasses.replace(
                ctx.dirs,
                cache=root / "cache",
                models=root / "models",
                bin=root / "bin",
                temp=root / "temp",
            )
            for d in (ctx.dirs.cache, ctx.dirs.models, ctx.dirs.bin, ctx.dirs.temp):
                d.mkdir(parents=True, exist_ok=True)
            ctx.cache = AnalysisCache(ctx.dirs.cache)

            # Seed models/ and bin/ (must NEVER be deleted by cache.clear)
            model_file = ctx.dirs.models / "base" / "model.bin"
            model_file.parent.mkdir(parents=True, exist_ok=True)
            model_file.write_bytes(b"whisper-model")
            ffmpeg_bin = ctx.dirs.bin / "ffmpeg"
            ffmpeg_bin.write_bytes(b"ffmpeg")

            # Seed cache subdirs (previews, camera_paths, thumbs, temp)
            for sub, fname in (
                ("previews", "prev_1.mp4"),
                ("camera_paths", "cam_1.npy"),
                ("thumbs", "thumb_1.jpg"),
            ):
                p = ctx.dirs.cache / sub / fname
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(b"12345")
            (ctx.dirs.temp / "captions.ass").write_text("Dialogue:", encoding="utf-8")

            # Seed AnalysisCache + in-memory ctx state
            vinfo = VideoInfo(
                path=vid, duration=10.0, width=1280, height=720, fps=30.0,
                video_codec="h264", audio_codec="aac", has_audio=True, size_bytes=16,
            )
            tr = Transcript(
                language="en",
                segments=[Segment(text="Hello", start=0.0, end=1.0, words=[Word("Hello", 0.0, 1.0)])],
            )
            af = AudioFeatures(
                hop_s=0.1, duration=10.0,
                rms_db=np.zeros(10, dtype=np.float32),
                silent=np.zeros(10, dtype=bool),
                spikes=np.zeros(10, dtype=bool),
                onset=np.zeros(10, dtype=np.float32),
            )
            vf = VisualFeatures(
                step_s=0.5, duration=10.0, frame_w=1280, frame_h=720,
                motion=np.zeros(10, dtype=np.float32), cuts=[],
                face_cx=np.zeros(10, dtype=np.float32), face_cy=np.zeros(10, dtype=np.float32),
                face_w=np.zeros(10, dtype=np.float32), face_h=np.zeros(10, dtype=np.float32),
                face_backend="none",
            )
            res = AnalysisResult(
                video=vinfo, transcript=tr, audio=af, visual=vf,
                whisper_model=ctx.settings.analysis.whisper_model,
                language_hint=ctx.settings.analysis.language,
                pipeline_version=PIPELINE_VERSION, created_at=time.time(),
            )
            ctx.cache.save(res, ctx.settings.analysis.language)
            ctx.video = vinfo
            ctx.analysis = res
            ctx.clips = [
                ScoredClip(
                    id=1, rank=1, start=0.0, end=5.0, final_score=80,
                    text_score=80.0, audio_score=80.0, visual_score=80.0,
                    sentiment=0.5, wpm=120.0, boundary_quality=1.0,
                    hook_text="Hello", text="Hello", hook_mode="heuristic", approved=True,
                )
            ]
            ctx.download_cache["https://example.com"] = object()

            self.assertTrue(handle_analysis_is_cached(ctx, {"path": str(vid)})["cached"])
            self.assertGreater(handle_cache_info(ctx, {})["size_bytes"], 0)

            cleared = handle_cache_clear(ctx, {})
            self.assertGreater(cleared["removed"], 0)
            self.assertEqual(cleared["size_bytes"], 0)

            # In-memory state reset
            self.assertIsNone(ctx.video)
            self.assertIsNone(ctx.analysis)
            self.assertEqual(ctx.clips, [])
            self.assertEqual(ctx.removed_clips, [])
            self.assertEqual(ctx.download_cache, {})

            # Disk caches wiped, models/bin preserved
            self.assertFalse(handle_analysis_is_cached(ctx, {"path": str(vid)})["cached"])
            self.assertEqual(list((ctx.dirs.cache / "previews").iterdir()), [])
            self.assertEqual(list((ctx.dirs.cache / "camera_paths").iterdir()), [])
            self.assertEqual(list((ctx.dirs.cache / "thumbs").iterdir()), [])
            self.assertEqual(list(ctx.dirs.temp.iterdir()), [])
            self.assertTrue(model_file.is_file())
            self.assertTrue(ffmpeg_bin.is_file())

            # Re-saving repopulates cache for normal operation
            ctx.cache.save(res, ctx.settings.analysis.language)
            self.assertTrue(handle_analysis_is_cached(ctx, {"path": str(vid)})["cached"])


if __name__ == "__main__":
    unittest.main()
