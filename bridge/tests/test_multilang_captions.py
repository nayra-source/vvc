from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from bridge.handlers import BridgeContext
from bridge.task_handlers import handle_captions_events, handle_captions_retranscribe
from vvc.analysis.text import build_multilang_translations
from vvc.config import PIPELINE_VERSION
from vvc.models import AnalysisResult, ScoredClip, Segment, Transcript, VideoInfo, Word


class TestMultiLangCaptions(unittest.TestCase):
    def _sample_transcript(self) -> Transcript:
        return Transcript(
            language="en",
            segments=[
                Segment(
                    text="You say be greedy",
                    start=0.0,
                    end=2.5,
                    words=[
                        Word(text="You", start=0.0, end=0.5),
                        Word(text="say", start=0.5, end=1.0),
                        Word(text="be", start=1.0, end=1.5),
                        Word(text="greedy", start=1.5, end=2.5),
                    ],
                ),
            ],
        )

    def test_build_multilang_uses_nllb_fallback_and_never_stores_english_as_hindi(self) -> None:
        tr = self._sample_transcript()
        mock_nllb = MagicMock()
        mock_nllb.available.return_value = True
        mock_nllb.translate_segments.return_value = ["आप कहते हैं लालची बनो"]

        translations = build_multilang_translations(
            transcript=tr,
            target_languages=("en", "hi"),
            llm=None,
            nllb=mock_nllb,
        )
        self.assertIn("hi", translations)
        self.assertEqual(translations["hi"].segments[0].text, "आप कहते हैं लालची बनो")
        self.assertEqual(translations["hi"].segments[0].start, 0.0)
        self.assertEqual(translations["hi"].segments[0].end, 2.5)

        # When both Ollama and NLLB are unavailable, do NOT silently store English under "hi"
        mock_nllb.available.return_value = False
        offline_translations = build_multilang_translations(
            transcript=tr,
            target_languages=("en", "hi"),
            llm=None,
            nllb=mock_nllb,
        )
        self.assertNotIn("hi", offline_translations)

    def test_retranscribe_switches_to_cached_hindi_and_updates_clips_and_events(self) -> None:
        tr_en = self._sample_transcript()
        mock_nllb = MagicMock()
        mock_nllb.available.return_value = True
        mock_nllb.translate_segments.return_value = ["आप कहते हैं लालची बनो"]

        translations = build_multilang_translations(
            transcript=tr_en,
            target_languages=("en", "hi"),
            llm=None,
            nllb=mock_nllb,
        )

        video = VideoInfo(
            path=Path("/tmp/fake_video.mp4"),
            duration=10.0,
            fps=30.0,
            width=1920,
            height=1080,
            has_audio=True,
            video_codec="h264",
            audio_codec="aac",
            size_bytes=1024,
        )
        with tempfile.TemporaryDirectory() as td:
            analysis = AnalysisResult(
                video=video,
                transcript=tr_en,
                audio=None,
                visual=None,
                whisper_model="base",
                language_hint=None,
                pipeline_version=PIPELINE_VERSION,
                created_at=0.0,
                translations=translations,
            )
            clip = ScoredClip(
                id=1,
                rank=1,
                start=0.0,
                end=2.5,
                final_score=80,
                text_score=80.0,
                audio_score=70.0,
                visual_score=75.0,
                sentiment=0.2,
                wpm=120.0,
                boundary_quality=0.9,
                hook_text="You say be greedy",
                text="You say be greedy",
                hook_mode="heuristic",
                approved=True,
            )
            ctx = BridgeContext(
                notify_fn=lambda _m, _p: None,
                config_dir=str(Path(td) / "cfg"),
            )
            ctx.video = video
            ctx.analysis = analysis
            ctx.clips = [clip]

            with patch("vvc.analysis.translate.NllbTranslator.available", return_value=False):
                res = handle_captions_retranscribe(ctx, {"language": "hi"})
            self.assertTrue(res["updated"])
            self.assertEqual(res["language"], "hi")
            self.assertEqual(ctx.clips[0].hook_text, "आप कहते हैं लालची बनो")
            self.assertEqual(ctx.clips[0].text, "आप कहते हैं लालची बनो")
            self.assertEqual(res["clips"][0]["hook_text"], "आप कहते हैं लालची बनो")

            ev_res = handle_captions_events(ctx, {"clip_id": 1, "t0": 0.0, "t1": 2.5})
            events = ev_res.get("events", [])
            self.assertTrue(events)
            joined_words = " ".join(w["text"] for ev in events for w in ev.get("words", []))
            self.assertIn("आप", joined_words)
            self.assertNotIn("greedy", joined_words.lower())


if __name__ == "__main__":
    unittest.main()
