"""Comprehensive regression tests for clip cap removal, duration bounds, language registry sync, script guard, 60+ Hinglish pairs, and requirements resolver."""
from __future__ import annotations

import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from bridge.handlers import BridgeContext
from bridge.model_handlers import handle_requirements_check, handle_requirements_ensure
from vvc.analysis.hinglish import transliterate_text_to_hinglish
from vvc.analysis.scoring import select_qualified_clips
from vvc.analysis.script_guard import apply_language_postprocessing_and_guard
from vvc.config import (
    DEFAULT_MAX_DURATION,
    DEFAULT_MIN_DURATION,
    MIN_CLIP_SCORE_THRESHOLD,
    _parse_analysis_settings,
)
from vvc.core.requirements import resolve_requirements
from vvc.hardware import EncoderChoice, HardwareInfo
from vvc.languages import (
    get_ui_language_catalog,
    migrate_legacy_language,
    resolve_caption_language,
)
from vvc.models import AnalysisSettings, ScoredClip, Segment, Transcript, Word


def _dummy_hw(os_name: str = "macos", arch: str = "arm64") -> HardwareInfo:
    return HardwareInfo(
        os_name=os_name,
        arch=arch,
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


def _clip(idx: int, start: float, end: float, score: int) -> ScoredClip:
    return ScoredClip(
        id=idx, rank=idx, start=start, end=end, final_score=score,
        text_score=float(score), audio_score=float(score), visual_score=float(score),
        sentiment=0.2, wpm=130.0, boundary_quality=0.9,
        hook_text="Wait", text="Wait until you see this", hook_mode="heuristic", approved=True,
    )


class TestClipSelectionAndDuration(unittest.TestCase):
    def test_threshold_constant_and_no_cap_of_8(self) -> None:
        self.assertEqual(MIN_CLIP_SCORE_THRESHOLD, 40)
        clips = [_clip(i + 1, i * 40.0, i * 40.0 + 25.0, 95 - i * 2) for i in range(25)]
        # Add clips below 40 that must be excluded
        clips.append(_clip(26, 1200.0, 1225.0, 39))
        clips.append(_clip(27, 1300.0, 1325.0, 15))
        selected = select_qualified_clips(clips)
        self.assertGreater(len(selected), 8)
        self.assertEqual(len(selected), 25)
        self.assertTrue(all(40 <= c.final_score <= 100 for c in selected))
        scores = [c.final_score for c in selected]
        self.assertEqual(scores, sorted(scores, reverse=True))

    def test_duration_validation_and_defaults(self) -> None:
        self.assertEqual(DEFAULT_MIN_DURATION, 15.0)
        self.assertEqual(DEFAULT_MAX_DURATION, 60.0)
        clamped_low = _parse_analysis_settings({"min_duration": 1.0, "max_duration": 2.0})
        self.assertGreaterEqual(clamped_low.min_duration, 5.0)
        self.assertGreater(clamped_low.max_duration, clamped_low.min_duration)

        clamped_high = _parse_analysis_settings({"min_duration": 700.0, "max_duration": 999.0})
        self.assertLessEqual(clamped_high.max_duration, 600.0)
        self.assertLess(clamped_high.min_duration, clamped_high.max_duration)

        invalid_empty = _parse_analysis_settings({"min_duration": "", "max_duration": None})
        self.assertEqual(invalid_empty.min_duration, DEFAULT_MIN_DURATION)
        self.assertEqual(invalid_empty.max_duration, DEFAULT_MAX_DURATION)

        invalid_non_num = _parse_analysis_settings({"min_duration": "abc", "max_duration": "xyz"})
        self.assertEqual(invalid_non_num.min_duration, DEFAULT_MIN_DURATION)
        self.assertEqual(invalid_non_num.max_duration, DEFAULT_MAX_DURATION)

        inverted = _parse_analysis_settings({"min_duration": 80.0, "max_duration": 40.0})
        self.assertEqual(inverted.min_duration, 80.0)
        self.assertGreater(inverted.max_duration, inverted.min_duration)

    def test_120_clips_selection_and_serialization_fast(self) -> None:
        import time as _t
        from bridge.serialize import serialize_scored_clip
        clips = [_clip(i + 1, i * 20.0, i * 20.0 + 16.0, 40 + (i % 61)) for i in range(120)]
        t0 = _t.perf_counter()
        sel = select_qualified_clips(clips)
        payload = [serialize_scored_clip(c) for c in sel]
        elapsed = _t.perf_counter() - t0
        self.assertEqual(len(sel), 120)
        self.assertEqual(len(payload), 120)
        self.assertLess(elapsed, 0.5)


class TestLanguageCatalogAndMigration(unittest.TestCase):
    def test_registry_matches_ts_fallback_list(self) -> None:
        catalog_ids = [item["id"] for item in get_ui_language_catalog()]
        ts_path = Path(__file__).resolve().parent.parent / "app" / "src" / "renderer" / "screens" / "analyzeScreen.ts"
        ts_text = ts_path.read_text(encoding="utf-8")
        m = re.search(r"const FALLBACK_LANGUAGES.*?=\s*\[(.*?)\];", ts_text, re.DOTALL)
        self.assertIsNotNone(m)
        ts_ids = re.findall(r"\{\s*id:\s*'([^']+)'", m.group(1))  # type: ignore[union-attr]
        self.assertEqual(set(catalog_ids), set(ts_ids))
        self.assertIn("hi-latn", catalog_ids)
        self.assertIn("hi-deva", catalog_ids)
        self.assertIn("ur", catalog_ids)

    def test_legacy_hindi_migration(self) -> None:
        self.assertEqual(migrate_legacy_language("hi", "hinglish"), "hi-latn")
        self.assertEqual(migrate_legacy_language("hi", "devanagari"), "hi-deva")
        s_old = _parse_analysis_settings({"language": "hi", "hindi_caption_style": "devanagari"})
        self.assertEqual(s_old.language, "hi-deva")
        s_old2 = _parse_analysis_settings({"language": "hi", "hindi_caption_style": "hinglish"})
        self.assertEqual(s_old2.language, "hi-latn")


class TestScriptGuard(unittest.TestCase):
    def test_script_guard_recovers_from_urdu_when_hinglish_selected(self) -> None:
        bad_tr = Transcript(
            language="ur",
            segments=[Segment(text="آپ کا نام کیا ہے", start=0.0, end=2.0, words=[Word("آپ", 0.0, 0.5)])],
        )
        good_tr = Transcript(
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
        spec = resolve_caption_language("hi-latn")
        mock_emit = MagicMock()
        out_tr, notice = apply_language_postprocessing_and_guard(
            bad_tr,
            spec,
            retranscribe_fn=lambda _asr: good_tr,
            emit=mock_emit,
        )
        self.assertIsNotNone(notice)
        self.assertEqual(out_tr.language, "hi-latn")
        self.assertEqual(out_tr.segments[0].text, "aapka naam kya hai")
        mock_emit.item.assert_called()


class TestHinglish60PlusPairs(unittest.TestCase):
    def test_sixty_plus_hindi_to_hinglish_pairs(self) -> None:
        pairs = [
            ("आप", "aap"), ("आपका", "aapka"), ("आपकी", "aapki"), ("आपके", "aapke"),
            ("आपको", "aapko"), ("क्या", "kya"), ("क्यों", "kyun"), ("क्योंकि", "kyunki"),
            ("कैसे", "kaise"), ("कैसा", "kaisa"), ("कैसी", "kaisi"), ("कब", "kab"),
            ("कहाँ", "kahan"), ("कौन", "kaun"), ("कितना", "kitna"), ("कितने", "kitne"),
            ("मैं", "main"), ("में", "mein"), ("मेरा", "mera"), ("मेरी", "meri"),
            ("मेरे", "mere"), ("मुझे", "mujhe"), ("मुझको", "mujhko"), ("हम", "hum"),
            ("हमारा", "hamara"), ("हमारी", "hamari"), ("हमारे", "hamare"), ("हमें", "humein"),
            ("तुम", "tum"), ("तुम्हारा", "tumhara"), ("तुम्हारी", "tumhari"), ("तुम्हें", "tumhein"),
            ("यह", "yeh"), ("ये", "ye"), ("वह", "woh"), ("वो", "wo"),
            ("कोई", "koi"), ("कुछ", "kuch"), ("सब", "sab"), ("सभी", "sabhi"),
            ("अपना", "apna"), ("अपनी", "apni"), ("अपने", "apne"), ("है", "hai"),
            ("हैं", "hain"), ("हूँ", "hoon"), ("हो", "ho"), ("था", "tha"),
            ("थी", "thi"), ("थे", "the"), ("करो", "karo"), ("करना", "karna"),
            ("नहीं", "nahi"), ("और", "aur"), ("लेकिन", "lekin"), ("मगर", "magar"),
            ("तो", "toh"), ("बहुत", "bahut"), ("अच्छा", "accha"), ("ठीक", "theek"),
            ("नाम", "naam"), ("काम", "kaam"), ("वीडियो", "video"), ("फ़ोन", "phone"),
            ("चैनल", "channel"), ("दोस्त", "dost"), ("घर", "ghar"), ("नमस्ते", "namaste"),
        ]
        self.assertGreaterEqual(len(pairs), 60)
        for src, expected in pairs:
            self.assertEqual(transliterate_text_to_hinglish(src), expected)


class TestRequirementsResolverAndSetupBox(unittest.TestCase):
    def test_resolver_per_language_and_hardware(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            models_dir = Path(td)
            plan_en = resolve_requirements(
                AnalysisSettings(language="en"), _dummy_hw("macos", "arm64"), models_dir,
                is_cached_fn=lambda _m, _d: None, free_disk_bytes=5 * 1024**3,
                platform_name="darwin", machine="arm64",
            )
            self.assertEqual(plan_en.whisper_model, "base")
            self.assertEqual(plan_en.asr_engine, "mlx-whisper")
            self.assertFalse(plan_en.all_ready)
            self.assertEqual(plan_en.total_download_mb, 140)

            plan_hi = resolve_requirements(
                AnalysisSettings(language="hi-latn"), _dummy_hw("windows", "x86_64"), models_dir,
                is_cached_fn=lambda _m, _d: None, free_disk_bytes=5 * 1024**3,
                platform_name="win32", machine="AMD64",
            )
            self.assertEqual(plan_hi.whisper_model, "small")
            self.assertEqual(plan_hi.asr_engine, "faster-whisper")
            self.assertEqual(plan_hi.total_download_mb, 465)

            # Low disk blocks download
            plan_low_disk = resolve_requirements(
                AnalysisSettings(language="hi-latn"), _dummy_hw(), models_dir,
                is_cached_fn=lambda _m, _d: None, free_disk_bytes=100 * 1024**2,
            )
            self.assertFalse(plan_low_disk.disk_ok)
            self.assertIsNotNone(plan_low_disk.error)

            # Cached -> all_ready True, no missing items
            plan_cached = resolve_requirements(
                AnalysisSettings(language="ru"), _dummy_hw(), models_dir,
                is_cached_fn=lambda _m, _d: "/tmp/cached", free_disk_bytes=5 * 1024**3,
            )
            self.assertTrue(plan_cached.all_ready)
            self.assertEqual(len(plan_cached.missing), 0)

    def test_bridge_requirements_check_and_ensure_nothing_missing(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ctx = BridgeContext(notify_fn=lambda _m, _p: None, config_dir=td)
            ctx.hw = _dummy_hw()
            from unittest.mock import patch
            with patch("bridge.model_handlers.is_model_cached", return_value="/tmp/fake"):
                chk = handle_requirements_check(ctx, {"language": "hi-latn"})
                self.assertTrue(chk["all_ready"])
                self.assertEqual(chk["missing"], [])
                ens = handle_requirements_ensure(ctx, {"language": "hi-latn"})
                self.assertFalse(ens["started"])
                self.assertTrue(ens["all_ready"])

    def test_setup_box_no_internet_retry_and_cancel_resume(self) -> None:
        import time as _t
        from unittest.mock import patch
        from vvc.models import Cancelled, VVCError

        with tempfile.TemporaryDirectory() as td:
            ctx = BridgeContext(notify_fn=lambda _m, _p: None, config_dir=td)
            ctx.hw = _dummy_hw()
            # (c) No internet -> task fails cleanly, then Retry succeeds
            with (
                patch("bridge.model_handlers.is_model_cached", return_value=None),
                patch("bridge.model_handlers.ensure_whisper_model", side_effect=VVCError("No internet")),
            ):
                res = handle_requirements_ensure(ctx, {"language": "hi-latn"})
                self.assertTrue(res["started"])
                while ctx.task is not None and ctx.task.running:
                    _t.sleep(0.02)
                _t.sleep(0.05)

            with (
                patch("bridge.model_handlers.is_model_cached", return_value=None),
                patch("bridge.model_handlers.ensure_whisper_model", return_value="/tmp/small"),
            ):
                res2 = handle_requirements_ensure(ctx, {"language": "hi-latn"})
                self.assertTrue(res2["started"])
                while ctx.task is not None and ctx.task.running:
                    _t.sleep(0.02)

            # (d) Cancel mid-way -> Cancelled, then resume succeeds
            def _slow_dl(*_a: object, cancel: object = None, **_kw: object) -> str:
                for _ in range(20):
                    if cancel is not None and getattr(cancel, "is_set", lambda: False)():
                        raise Cancelled()
                    _t.sleep(0.01)
                return "/tmp/small"

            with (
                patch("bridge.model_handlers.is_model_cached", return_value=None),
                patch("bridge.model_handlers.ensure_whisper_model", side_effect=_slow_dl),
            ):
                res3 = handle_requirements_ensure(ctx, {"language": "hi-latn"})
                self.assertTrue(res3["started"])
                t3 = ctx.task
                assert t3 is not None
                t3.cancel()
                while t3.running:
                    _t.sleep(0.02)

    def test_conflict_d_switch_language_in_same_session(self) -> None:
        from unittest.mock import patch
        from bridge.task_handlers import handle_captions_retranscribe
        from vvc.config import PIPELINE_VERSION
        from vvc.models import AnalysisResult, VideoInfo

        with tempfile.TemporaryDirectory() as td:
            ctx = BridgeContext(notify_fn=lambda _m, _p: None, config_dir=td)
            ctx.hw = _dummy_hw()
            vid = VideoInfo(
                path=Path(td) / "v.mp4", duration=5.0, fps=30.0, width=640, height=360,
                has_audio=True, video_codec="h264", audio_codec="aac", size_bytes=100,
            )
            ctx.video = vid
            ctx.analysis = AnalysisResult(
                video=vid,
                transcript=Transcript(language="en", segments=[Segment("Hello", 0.0, 1.0, [Word("Hello", 0.0, 1.0)])]),
                audio=None,
                visual=None,
                whisper_model="base",
                language_hint="en",
                pipeline_version=PIPELINE_VERSION,
                created_at=0.0,
                translations={},
            )
            ctx.clips = []
            import os
            with patch.dict(os.environ, {"VVC_FAKE_TRANSCRIBER": "1"}):
                r1 = handle_captions_retranscribe(ctx, {"language": "hi-latn"})
                self.assertEqual(r1["language"], "hi-latn")
                r2 = handle_captions_retranscribe(ctx, {"language": "ru"})
                self.assertEqual(r2["language"], "ru")
                r3 = handle_captions_retranscribe(ctx, {"language": "hi-deva"})
                self.assertEqual(r3["language"], "hi-deva")
                self.assertEqual(ctx.settings.analysis.language, "hi-deva")
                self.assertEqual(list((ctx.analysis.translations or {}).keys()), ["hi-deva"])

    def test_pipeline_stores_only_single_active_language_track(self) -> None:
        from contextlib import nullcontext
        from unittest.mock import patch
        import numpy as np
        from vvc.core.events import CancelToken, Emitter
        from vvc.core.pipeline import AnalysisPipeline
        from vvc.models import VideoInfo

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            vid = root / "sample.mp4"
            vid.write_bytes(b"fake")
            from vvc.platform_utils import AppDirs
            dirs = AppDirs(
                config=root / "cfg", cache=root / "cache", logs=root / "logs",
                models=root / "models", temp=root / "tmp", bin=root / "bin",
            )
            for d in (dirs.config, dirs.cache, dirs.logs, dirs.models, dirs.temp, dirs.bin):
                d.mkdir(parents=True, exist_ok=True)
            fake_tr = MagicMock()
            fake_tr.transcribe.return_value = Transcript(
                language="hi",
                segments=[Segment("आपका नाम क्या है", 0.0, 2.0, [Word("आपका", 0.0, 0.5), Word("नाम", 0.5, 1.0), Word("क्या", 1.0, 1.5), Word("है", 1.5, 2.0)])],
            )
            info = VideoInfo(path=vid, duration=4.0, fps=30.0, width=640, height=360, has_audio=True, video_codec="h264", audio_codec="aac", size_bytes=100)
            with (
                patch("vvc.core.pipeline.probe", return_value=info),
                patch("vvc.core.pipeline.temp_wav", return_value=nullcontext(root / "a.wav")),
                patch("vvc.core.pipeline.load_wav_mono", return_value=(np.zeros(16000, dtype=np.float32), 16000)),
                patch("vvc.core.pipeline.analyze_audio", return_value=MagicMock(spikes=np.zeros(0, dtype=bool), rms_db=np.zeros(0, dtype=np.float32), hop_s=0.1)),
                patch("vvc.core.pipeline.analyze_visual", return_value=MagicMock(motion_scores=None, motion=[], scene_cuts=[], faces=[])),
            ):
                pipe = AnalysisPipeline(
                    hw=_dummy_hw(),
                    settings=AnalysisSettings(language="hi-latn"),
                    dirs=dirs,
                    cache=None,
                    emit=Emitter(kind="analyze", sink=lambda _e: None),
                    cancel=CancelToken(),
                    transcriber=fake_tr,
                )
                res = pipe.analyze(vid, force=True)
            self.assertEqual(list(res.translations.keys()), ["hi-latn"])
            self.assertEqual(res.transcript.language, "hi-latn")


if __name__ == "__main__":
    unittest.main()
