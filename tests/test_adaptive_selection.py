import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np

from vvc.analysis.scoring import select_adaptive_clips
from vvc.analysis.text import OllamaClient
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


def _make_clip(cid: int, start: float, end: float, score: int) -> ScoredClip:
    return ScoredClip(
        id=cid,
        rank=cid,
        start=start,
        end=end,
        final_score=score,
        text_score=float(score),
        audio_score=float(score),
        visual_score=float(score),
        sentiment=0.5,
        wpm=150.0,
        boundary_quality=0.9,
        hook_text="WAIT FOR THIS",
        text="Wait for this moment",
        hook_mode="heuristic",
        approved=True,
    )


class TestAdaptiveSelection(unittest.TestCase):
    def test_strong_long_video_returns_multiple_clips(self) -> None:
        clips = [_make_clip(i + 1, i * 40.0, i * 40.0 + 30.0, 82 - i * 3) for i in range(8)]
        selected = select_adaptive_clips(clips, video_duration=360.0)
        self.assertGreaterEqual(len(selected), 4)
        self.assertLessEqual(len(selected), 8)
        self.assertEqual([c.rank for c in selected], list(range(1, len(selected) + 1)))

    def test_weak_video_returns_only_best_clips(self) -> None:
        clips = [
            _make_clip(1, 0.0, 25.0, 42),
            _make_clip(2, 35.0, 60.0, 22),
            _make_clip(3, 70.0, 95.0, 18),
        ]
        selected = select_adaptive_clips(clips, video_duration=120.0)
        self.assertEqual(len(selected), 1)
        self.assertEqual(selected[0].final_score, 42)

    def test_always_returns_at_least_one_clip_when_any_exists(self) -> None:
        clips = [_make_clip(1, 0.0, 15.0, 10)]
        selected = select_adaptive_clips(clips, video_duration=20.0)
        self.assertEqual(len(selected), 1)


class TestAnalysisCache(unittest.TestCase):
    def test_cache_hit_and_invalidation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            vid_path = tmp_path / "sample.mp4"
            vid_path.write_bytes(b"fake-video-bytes-1234")

            cache = AnalysisCache(tmp_path / "cache")
            video = VideoInfo(
                path=vid_path,
                duration=20.0,
                width=1920,
                height=1080,
                fps=30.0,
                video_codec="h264",
                audio_codec="aac",
                has_audio=True,
                size_bytes=vid_path.stat().st_size,
                bit_rate=1000000,
                rotation=0,
            )
            result = AnalysisResult(
                video=video,
                transcript=Transcript("en", [Segment("hello world", 0.0, 2.0, [Word("hello", 0.0, 1.0, 0.9)])]),
                audio=AudioFeatures(0.1, 20.0, np.zeros(10), np.zeros(10, dtype=bool), np.zeros(10, dtype=bool), np.zeros(10)),
                visual=VisualFeatures(0.5, 20.0, 1920, 1080, np.zeros(10), [], np.zeros(10), np.zeros(10), np.zeros(10), np.zeros(10), "none"),
                whisper_model="base",
                language_hint=None,
                pipeline_version=PIPELINE_VERSION,
                created_at=1234.0,
            )

            cache.save(result, None)
            hit = cache.load(vid_path, "base", None)
            self.assertIsNotNone(hit)
            assert hit is not None
            self.assertEqual(hit.transcript.language, "en")

            # Miss when model changes
            self.assertIsNone(cache.load(vid_path, "small", None))

            # Miss when file content changes
            vid_path.write_bytes(b"different-video-bytes-567890")
            self.assertIsNone(cache.load(vid_path, "base", None))


class TestOllamaAutoDetect(unittest.TestCase):
    def test_ollama_present_picks_installed_model(self) -> None:
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"models": [{"name": "llama3.2:latest"}]}
        with patch("vvc.analysis.text.requests.get", return_value=mock_resp):
            client = OllamaClient("http://localhost:11434", "qwen2.5:3b", lambda _m: None)
            self.assertTrue(client.available())
            self.assertEqual(client.model, "llama3.2:latest")

    def test_ollama_absent_returns_false(self) -> None:
        with patch("vvc.analysis.text.requests.get", side_effect=ConnectionError("refused")):
            client = OllamaClient("http://localhost:11434", "qwen2.5:3b", lambda _m: None)
            self.assertFalse(client.available())


if __name__ == "__main__":
    unittest.main()
