"""Tests for caption events precomputation, events.json disk cache, cleanup, and invalidation."""
from __future__ import annotations

import json
import os
import tempfile
import time
import unittest
from pathlib import Path

import numpy as np

from bridge.caption_helpers import (
    build_caption_events_payload,
    compute_caption_events_key,
    compute_transcript_hash,
    precompute_caption_events_for_clips,
)
from bridge.handlers import BridgeContext
from bridge.task_handlers import handle_captions_events, handle_clips_update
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


def _make_sample_analysis(video_path: Path, lang: str = "en") -> tuple[AnalysisResult, list[ScoredClip]]:
    info = VideoInfo(
        path=video_path,
        duration=10.0,
        width=1920,
        height=1080,
        fps=30.0,
        video_codec="h264",
        audio_codec="aac",
        has_audio=True,
        size_bytes=1000,
        bit_rate=100_000,
    )
    words = [
        Word("Wait", 0.5, 1.0, 0.98),
        Word("until", 1.0, 1.5, 0.98),
        Word("you", 1.5, 2.0, 0.98),
        Word("see", 2.0, 2.5, 0.98),
        Word("this", 2.5, 3.0, 0.98),
    ]
    tr = Transcript(language=lang, segments=[Segment(text="Wait until you see this", start=0.5, end=3.0, words=words)])
    audio = AudioFeatures(
        hop_s=0.1,
        duration=10.0,
        rms_db=np.zeros(10, dtype=np.float32),
        silent=np.zeros(10, dtype=bool),
        spikes=np.zeros(10, dtype=bool),
        onset=np.zeros(10, dtype=np.float32),
    )
    visual = VisualFeatures(
        step_s=0.5,
        duration=10.0,
        frame_w=1920,
        frame_h=1080,
        motion=np.zeros(10, dtype=np.float32),
        cuts=[],
        face_cx=np.full(10, np.nan, dtype=np.float32),
        face_cy=np.full(10, np.nan, dtype=np.float32),
        face_w=np.zeros(10, dtype=np.float32),
        face_h=np.zeros(10, dtype=np.float32),
        face_backend="none",
    )
    res = AnalysisResult(
        video=info,
        transcript=tr,
        audio=audio,
        visual=visual,
        whisper_model="base",
        language_hint=lang,
        pipeline_version=PIPELINE_VERSION,
        created_at=100.0,
    )
    clips = [
        ScoredClip(
            id=1,
            rank=1,
            start=0.5,
            end=3.0,
            final_score=90,
            text_score=90.0,
            audio_score=80.0,
            visual_score=85.0,
            sentiment=0.5,
            wpm=120.0,
            boundary_quality=0.9,
            hook_text="Wait until you see this",
            text="Wait until you see this",
            hook_mode="heuristic",
            approved=True,
        )
    ]
    return res, clips


class CaptionEventsCacheTests(unittest.TestCase):
    def test_key_ignores_position_and_colors_but_changes_with_event_inputs(self) -> None:
        base = dict(
            transcript_hash="abc123",
            t0=0.5,
            t1=3.0,
            video_w=1920,
            video_h=1080,
            aspect="9:16 Vertical",
            fit="Crop to fill",
            output_height=0,
            raw_style={"position": "bottom", "primary_color": "#FFFFFF", "highlight_color": "#FFD400", "words_per_line": 4},
            word_edits=None,
        )
        k_base = compute_caption_events_key(**base)
        k_pos_col = compute_caption_events_key(
            **{**base, "raw_style": {"position": "top", "primary_color": "#00FF00", "highlight_color": "#FF0000", "words_per_line": 4}}
        )
        self.assertEqual(k_base, k_pos_col)

        k_trim = compute_caption_events_key(**{**base, "t1": 2.5})
        k_wpl = compute_caption_events_key(**{**base, "raw_style": {"words_per_line": 2}})
        k_lang = compute_caption_events_key(**{**base, "transcript_hash": "xyz789"})
        self.assertNotEqual(k_base, k_trim)
        self.assertNotEqual(k_base, k_wpl)
        self.assertNotEqual(k_base, k_lang)

    def test_events_json_roundtrip_lazy_load_corrupt_fallback_and_cleanup(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            vid = root / "clip.mp4"
            vid.write_bytes(b"fake-video")
            cache = AnalysisCache(root / "cache")
            res, clips = _make_sample_analysis(vid)
            cache.save(res, "en")
            cache.save_clips(vid, "base", "en", clips)

            # Old v4 cache without events.json loads cleanly
            loaded = cache.load(vid, "base", "en")
            self.assertIsNotNone(loaded)
            edir = cache.entry_dir(vid, "base", "en")
            self.assertFalse((edir / "events.json").exists())

            # Lazy compute via handle_captions_events matches on-demand payload and writes events.json
            ctx = BridgeContext(notify_fn=lambda _m, _p: None, config_dir=str(root / "cfg"))
            ctx.cache = cache
            ctx.video = res.video
            ctx.analysis = res
            ctx.clips = clips
            got = handle_captions_events(ctx, {"clip_id": 1})
            expected = build_caption_events_payload(
                transcript=res.transcript,
                t0=0.5,
                t1=3.0,
                video_w=1920,
                video_h=1080,
                aspect=ctx.settings.export.aspect,
                fit=ctx.settings.export.fit,
                output_height=ctx.settings.export.output_height,
                raw_style=None,
                word_edits=None,
            )
            self.assertEqual(got, expected)
            self.assertTrue((edir / "events.json").is_file())

            # Corrupted events.json falls back to compute without raising
            (edir / "events.json").write_text("{corrupt-json", encoding="utf-8")
            got_after_corrupt = handle_captions_events(ctx, {"clip_id": 1})
            self.assertEqual(got_after_corrupt, expected)

            # clips.update prunes stale clip entries
            handle_clips_update(
                ctx,
                {
                    "clips": [
                        {
                            "id": 1,
                            "rank": 1,
                            "start": 0.5,
                            "end": 2.0,
                            "final_score": 90,
                            "text_score": 90.0,
                            "audio_score": 80.0,
                            "visual_score": 85.0,
                            "hook_text": "Wait",
                            "text": "Wait",
                        }
                    ]
                },
            )
            ev_doc = json.loads((edir / "events.json").read_text(encoding="utf-8"))
            self.assertEqual(ev_doc["entries"], {})

            # delete_video removes events.json along with entry dir
            self.assertEqual(cache.delete_video(vid), 1)
            self.assertFalse(edir.exists())

    def test_cleanup_by_age_and_total_size_and_clear(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cache = AnalysisCache(root / "cache")
            d1 = cache._analysis_dir / "old_entry"
            d2 = cache._analysis_dir / "new_entry"
            d1.mkdir(parents=True)
            d2.mkdir(parents=True)
            p1 = d1 / "events.json"
            p2 = d2 / "events.json"
            p1.write_text('{"version":1,"entries":{}}', encoding="utf-8")
            p2.write_text('{"version":1,"entries":{"a":"' + ("x" * 200) + '"}}', encoding="utf-8")

            old_t = time.time() - (8 * 86400)
            os.utime(p1, (old_t, old_t))
            removed = cache.cleanup_caption_events(max_age_days=7.0, max_total_bytes=10_000_000)
            self.assertEqual(removed, 1)
            self.assertFalse(p1.exists())
            self.assertTrue(p2.exists())

            # Size cap removes remaining entry when max_total_bytes is smaller than p2
            removed2 = cache.cleanup_caption_events(max_age_days=7.0, max_total_bytes=10)
            self.assertEqual(removed2, 1)
            self.assertFalse(p2.exists())

            # Clear Cache wipes events.json
            p2.write_text("{}", encoding="utf-8")
            cache.clear()
            self.assertFalse(d2.exists())

    def test_precompute_caption_events_for_clips(self) -> None:
        vid = Path("/tmp/dummy.mp4")
        res, clips = _make_sample_analysis(vid)
        disk_entries, by_clip_id = precompute_caption_events_for_clips(
            transcript=res.transcript,
            clips=clips,
            video_w=1920,
            video_h=1080,
            aspect="9:16 Vertical",
            fit="Crop to fill",
            output_height=0,
            raw_style={},
        )
        self.assertEqual(len(disk_entries), 1)
        self.assertIn("1", by_clip_id)
        self.assertEqual(len(by_clip_id["1"]["events"]), 5)
