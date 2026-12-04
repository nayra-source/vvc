"""Regression tests for central language registry, Hinglish transliteration, explicit language passthrough, and caption formatting."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from vvc.analysis.hinglish import (
    transliterate_text_to_hinglish,
    transliterate_transcript_to_hinglish,
)
from vvc.core.events import CancelToken, Emitter
from vvc.core.pipeline import AnalysisPipeline
from vvc.hardware import EncoderChoice, HardwareInfo
from vvc.languages import (
    get_asr_code,
    get_nllb_code,
    is_cjk_language,
    is_rtl_language,
    recommended_model_for_language,
    tokenize_caption_text,
    validate_script,
)
from vvc.media.captions import build_ass, default_caption_font, plan_caption_events
from vvc.models import (
    AnalysisSettings,
    CaptionStyle,
    Segment,
    Transcript,
    VideoInfo,
    Word,
)
from vvc.platform_utils import AppDirs


class TestLanguageRegistry(unittest.TestCase):
    def test_codes_and_flags(self) -> None:
        self.assertEqual(get_asr_code("hi"), "hi")
        self.assertEqual(get_asr_code("ur"), "ur")
        self.assertEqual(get_asr_code("zh-tw"), "zh")
        self.assertIsNone(get_asr_code("auto"))
        self.assertIsNone(get_asr_code(None))

        self.assertEqual(get_nllb_code("hi"), "hin_Deva")
        self.assertEqual(get_nllb_code("ur"), "urd_Arab")
        self.assertEqual(get_nllb_code("ru"), "rus_Cyrl")
        self.assertEqual(get_nllb_code("ko"), "kor_Hang")
        self.assertEqual(get_nllb_code("ja"), "jpn_Jpan")
        self.assertEqual(get_nllb_code("zh"), "zho_Hans")
        self.assertEqual(get_nllb_code("ar"), "arb_Arab")

        self.assertTrue(is_rtl_language("ar"))
        self.assertTrue(is_rtl_language("ur"))
        self.assertFalse(is_rtl_language("hi"))
        self.assertFalse(is_rtl_language("en"))

        self.assertTrue(is_cjk_language("ja"))
        self.assertTrue(is_cjk_language("zh"))
        self.assertFalse(is_cjk_language("ko"))
        self.assertFalse(is_cjk_language("en"))

    def test_recommended_model_for_language(self) -> None:
        self.assertEqual(recommended_model_for_language("en", "base"), "base")
        self.assertEqual(recommended_model_for_language(None, "base"), "base")
        self.assertEqual(recommended_model_for_language("hi", "base"), "small")
        self.assertEqual(recommended_model_for_language("ru", "base"), "small")
        self.assertEqual(recommended_model_for_language("ar", "base"), "small")
        self.assertEqual(recommended_model_for_language("hi", "medium"), "medium")
        self.assertEqual(recommended_model_for_language("hi", "base", auto_upgrade=False), "base")

    def test_validate_script(self) -> None:
        ok, _, _ = validate_script("aapka naam kya hai", "hi", hindi_style="hinglish")
        self.assertTrue(ok)
        ok_deva, _, reason = validate_script("आपका नाम क्या है", "hi", hindi_style="hinglish")
        self.assertFalse(ok_deva)
        self.assertIn("unexpected_devanagari", reason)
        ok_urdu, _, _ = validate_script("آپ کا نام کیا ہے", "hi", hindi_style="hinglish")
        self.assertFalse(ok_urdu)

        self.assertTrue(validate_script("Привет, как дела?", "ru")[0])
        self.assertTrue(validate_script("안녕하세요, 반갑습니다", "ko")[0])
        self.assertTrue(validate_script("こんにちは、元気ですか", "ja")[0])
        self.assertTrue(validate_script("你好，很高兴认识你", "zh")[0])
        self.assertTrue(validate_script("مرحبا كيف حالك", "ar")[0])
        self.assertTrue(validate_script("آپ کا نام کیا ہے", "ur")[0])


class TestHinglishTransliteration(unittest.TestCase):
    def test_hinglish_table(self) -> None:
        cases = [
            ("आपका नाम क्या है", "aapka naam kya hai"),
            ("मुझे नहीं पता", "mujhe nahi pata"),
            ("कैसे हो", "kaise ho"),
            ("मैं ठीक हूँ", "main theek hoon"),
            ("यह video बहुत अच्छा है", "yeh video bahut accha hai"),
            ("नमस्ते दोस्त, क्या काम कर रहे हो?", "namaste dost, kya kaam kar rahe ho?"),
        ]
        for src, expected in cases:
            got = transliterate_text_to_hinglish(src)
            self.assertEqual(got, expected, f"Failed for {src!r}")

    def test_word_timestamps_preserved(self) -> None:
        tr = Transcript(
            language="hi",
            segments=[
                Segment(
                    text="आपका नाम क्या है",
                    start=1.0,
                    end=3.0,
                    words=[
                        Word(text="आपका", start=1.0, end=1.5, prob=0.95),
                        Word(text="नाम", start=1.5, end=2.0, prob=0.92),
                        Word(text="क्या", start=2.0, end=2.5, prob=0.99),
                        Word(text="है", start=2.5, end=3.0, prob=0.98),
                    ],
                )
            ],
        )
        out = transliterate_transcript_to_hinglish(tr)
        self.assertEqual(out.segments[0].text, "aapka naam kya hai")
        self.assertEqual(len(out.segments[0].words), 4)
        self.assertEqual([w.text for w in out.segments[0].words], ["aapka", "naam", "kya", "hai"])
        self.assertEqual([w.start for w in out.segments[0].words], [1.0, 1.5, 2.0, 2.5])
        self.assertEqual([w.end for w in out.segments[0].words], [1.5, 2.0, 2.5, 3.0])


class TestCaptionsAndPassthrough(unittest.TestCase):
    def test_cjk_tokenization_and_ass_no_spaces(self) -> None:
        tokens = tokenize_caption_text("今天天气真好我们去散步吧", "zh")
        self.assertGreater(len(tokens), 1)
        tr = Transcript(
            language="zh",
            segments=[Segment(text="今天天气真好", start=0.0, end=2.0, words=[Word("今天天气真好", 0.0, 2.0)])],
        )
        events = plan_caption_events(tr, 0.0, 2.0, CaptionStyle())
        self.assertGreater(len(events), 0)
        with tempfile.TemporaryDirectory() as td:
            ass = Path(td) / "zh.ass"
            build_ass(tr, 0.0, 2.0, 1080, 1920, CaptionStyle(highlight_active_word=False), ass)
            content = ass.read_text(encoding="utf-8")
            self.assertIn("今天天气真好", content)
            self.assertNotIn("今天天 气真好", content)

    def test_rtl_ass_prefix_and_font(self) -> None:
        tr = Transcript(
            language="ar",
            segments=[
                Segment(
                    text="مرحبا بكم",
                    start=0.0,
                    end=2.0,
                    words=[Word("مرحبا", 0.0, 1.0), Word("بكم", 1.0, 2.0)],
                )
            ],
        )
        with tempfile.TemporaryDirectory() as td:
            ass = Path(td) / "ar.ass"
            build_ass(tr, 0.0, 2.0, 1080, 1920, CaptionStyle(highlight_active_word=False), ass)
            content = ass.read_text(encoding="utf-8")
            self.assertIn("\u200F", content)
            self.assertIn(default_caption_font("ar"), content)

    def test_pipeline_explicit_language_passthrough(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            video = root / "sample.mp4"
            video.write_bytes(b"fake")
            dirs = AppDirs(
                config=root / "cfg",
                cache=root / "cache",
                logs=root / "logs",
                models=root / "models",
                temp=root / "tmp",
                bin=root / "bin",
            )
            for d in (dirs.config, dirs.cache, dirs.logs, dirs.models, dirs.temp, dirs.bin):
                d.mkdir(parents=True, exist_ok=True)
            hw = HardwareInfo(
                os_name="macos",
                arch="arm64",
                ffmpeg_path=Path("ffmpeg"),
                ffprobe_path=Path("ffprobe"),
                ffmpeg_version="7.0",
                encoders=frozenset({"libx264"}),
                has_libx264=True,
                has_subtitles_filter=True,
                cuda_available=False,
                cuda_device_name="",
                whisper_device="cpu",
                whisper_compute="int8",
                h264_encoder=EncoderChoice("libx264", hardware=False),
                notes=(),
            )
            fake_tr = MagicMock()
            fake_tr.transcribe.return_value = Transcript(
                language="hi",
                segments=[
                    Segment(
                        text="आपका नाम क्या है",
                        start=0.0,
                        end=2.0,
                        words=[
                            Word("आपका", 0.0, 0.5),
                            Word("नाम", 0.5, 1.0),
                            Word("क्या", 1.0, 1.5),
                            Word("है", 1.5, 2.0),
                        ],
                    )
                ],
            )
            info = VideoInfo(
                path=video, duration=4.0, fps=30.0, width=1080, height=1920,
                has_audio=True, video_codec="h264", audio_codec="aac", size_bytes=100,
            )
            import numpy as np
            from contextlib import nullcontext
            from unittest.mock import patch
            fake_audio = np.zeros(16000, dtype=np.float32)
            with (
                patch("vvc.core.pipeline.probe", return_value=info),
                patch("vvc.core.pipeline.temp_wav", return_value=nullcontext(root / "a.wav")),
                patch("vvc.core.pipeline.load_wav_mono", return_value=(fake_audio, 16000)),
                patch("vvc.core.pipeline.analyze_audio", return_value=MagicMock(spikes=np.zeros(0, dtype=bool), rms_db=np.zeros(0, dtype=np.float32), hop_s=0.1)),
                patch("vvc.core.pipeline.analyze_visual", return_value=MagicMock(motion_scores=None, motion=[], scene_cuts=[], faces=[])),
            ):
                pipe = AnalysisPipeline(
                    hw=hw,
                    settings=AnalysisSettings(language="hi", hindi_caption_style="hinglish"),
                    dirs=dirs,
                    cache=None,
                    emit=Emitter(kind="analyze", sink=lambda _ev: None),
                    cancel=CancelToken(),
                    transcriber=fake_tr,
                )
                res = pipe.analyze(video, force=True)

            # Verify explicit language="hi" was passed to transcriber (NOT None!)
            self.assertEqual(fake_tr.transcribe.call_args.kwargs["language"], "hi")
            # Verify Hinglish output
            self.assertEqual(res.transcript.segments[0].text, "aapka naam kya hai")


if __name__ == "__main__":
    unittest.main()
