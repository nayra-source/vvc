from __future__ import annotations

import dataclasses
import hashlib
import socket
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from bridge.handlers import BridgeContext
from bridge.model_handlers import ensure_nllb_model, handle_nllb_status, verify_nllb_checksums
from vvc.analysis.text import OllamaClient, build_translations_with_status
from vvc.analysis.translate import NllbTranslator
from vvc.config import DEFAULT_TRANSLATION_MODEL, TRANSLATION_MODELS
from vvc.core.cache import AnalysisCache
from vvc.core.events import CancelToken
from vvc.models import Cancelled, Segment, Transcript, VVCError, Word
from vvc.platform_utils import get_app_dirs


def _installed_nllb_dir() -> Path | None:
    d = get_app_dirs().models / DEFAULT_TRANSLATION_MODEL
    tr = NllbTranslator(model_dir=d)
    return d if tr.available() else None


class TestOfflineTranslationChain(unittest.TestCase):
    def _make_transcript(self, lang: str = "en", count: int = 2) -> Transcript:
        segs = [
            Segment(
                text=f"Hello world {i}",
                start=float(i * 2),
                end=float(i * 2 + 1.8),
                words=[
                    Word(text="Hello", start=float(i * 2), end=float(i * 2 + 0.6)),
                    Word(text="world", start=float(i * 2 + 0.6), end=float(i * 2 + 1.2)),
                    Word(text=str(i), start=float(i * 2 + 1.2), end=float(i * 2 + 1.8)),
                ],
            )
            for i in range(count)
        ]
        return Transcript(language=lang, segments=segs)

    def test_no_non_loopback_network_calls_during_translation(self) -> None:
        tr = self._make_transcript("en", count=2)
        mock_nllb = MagicMock()
        mock_nllb.available.return_value = True
        mock_nllb.translate_segments.return_value = ["नमस्ते दुनिया 0", "नमस्ते दुनिया 1"]

        orig_connect = socket.socket.connect

        def _guarded_connect(sock: socket.socket, address: object) -> None:
            host = address[0] if isinstance(address, tuple) and address else ""
            if str(host) not in ("127.0.0.1", "localhost", "::1"):
                raise AssertionError(f"Non-loopback network call attempted: {address!r}")
            orig_connect(sock, address)

        with patch.object(socket.socket, "connect", _guarded_connect):
            outcome = build_translations_with_status(
                transcript=tr,
                target_languages=("hi",),
                llm=None,
                nllb=mock_nllb,
            )
        self.assertEqual(outcome.engine_used, "nllb")
        self.assertIsNone(outcome.unavailable_reason)
        self.assertIn("hi", outcome.translations)

    def test_quality_routing_prefers_nllb_for_indic_even_when_ollama_available(self) -> None:
        tr = self._make_transcript("en", count=1)
        mock_llm = MagicMock()
        mock_llm.translate_segments.return_value = ["ollama-hi"]
        mock_nllb = MagicMock()
        mock_nllb.available.return_value = True
        mock_nllb.translate_segments.return_value = ["nllb-hi"]

        outcome = build_translations_with_status(
            transcript=tr,
            target_languages=("hi",),
            llm=mock_llm,
            nllb=mock_nllb,
        )
        self.assertEqual(outcome.engine_used, "nllb")
        self.assertEqual(outcome.translations["hi"].segments[0].text, "nllb-hi")
        mock_nllb.translate_segments.assert_called_once()
        mock_llm.translate_segments.assert_not_called()

    def test_per_chunk_fallback_from_ollama_to_nllb_for_es(self) -> None:
        # 12 segments -> 2 chunks (10 + 2). Chunk 1 succeeds on Ollama, chunk 2 fails on Ollama -> NLLB.
        tr = self._make_transcript("en", count=12)
        mock_llm = MagicMock()
        mock_llm.translate_segments.side_effect = [
            [f"ollama-{i}" for i in range(10)],
            None,
        ]
        mock_nllb = MagicMock()
        mock_nllb.available.return_value = True
        mock_nllb.translate_segments.return_value = ["nllb-10", "nllb-11"]

        outcome = build_translations_with_status(
            transcript=tr,
            target_languages=("es",),
            llm=mock_llm,
            nllb=mock_nllb,
        )
        self.assertEqual(outcome.engine_used, "mixed")
        self.assertEqual(outcome.translations["es"].segments[0].text, "ollama-0")
        self.assertEqual(outcome.translations["es"].segments[10].text, "nllb-10")

    def test_ollama_malformed_json_retries_then_returns_none(self) -> None:
        client = OllamaClient(url="http://127.0.0.1:11434", model="qwen2.5:3b", log=lambda _m: None)
        bad_resp = MagicMock(status_code=200)
        bad_resp.json.return_value = {"response": '{"translations": ["only-one"]}'}
        with (
            patch("vvc.analysis.text.requests.post", return_value=bad_resp) as post_mock,
            patch("vvc.analysis.text.time.sleep") as sleep_mock,
        ):
            res = client.translate_segments(["one", "two"], target_lang="es", source_lang="en")
        self.assertIsNone(res)
        self.assertEqual(post_mock.call_count, 3)
        self.assertEqual(sleep_mock.call_count, 2)

    def test_unavailable_reasons_and_unsupported_language(self) -> None:
        tr_en = self._make_transcript("en", count=1)
        tr_unknown = self._make_transcript("", count=1)

        with tempfile.TemporaryDirectory() as td:
            missing_nllb = NllbTranslator(model_dir=Path(td) / "missing")
            out_no_nllb = build_translations_with_status(tr_en, ("hi",), llm=None, nllb=missing_nllb)
            self.assertEqual(out_no_nllb.engine_used, "none")
            self.assertEqual(out_no_nllb.unavailable_reason, "nllb_not_installed")

            out_offline = build_translations_with_status(tr_en, ("es",), llm=None, nllb=None)
            self.assertEqual(out_offline.engine_used, "none")
            self.assertEqual(out_offline.unavailable_reason, "ollama_offline")

            out_unsup = build_translations_with_status(tr_unknown, ("hi",), llm=None, nllb=missing_nllb)
            self.assertEqual(out_unsup.engine_used, "none")
            self.assertEqual(out_unsup.unavailable_reason, "unsupported_language")

    def test_retiming_preserves_monotonic_word_timestamps(self) -> None:
        tr = self._make_transcript("en", count=1)
        mock_nllb = MagicMock()
        mock_nllb.available.return_value = True
        mock_nllb.translate_segments.return_value = ["यह एक परीक्षण वाक्य है"]

        outcome = build_translations_with_status(tr, ("hi",), llm=None, nllb=mock_nllb)
        seg = outcome.translations["hi"].segments[0]
        self.assertEqual(seg.start, 0.0)
        self.assertEqual(seg.end, 1.8)
        self.assertGreater(len(seg.words), 1)
        for i, w in enumerate(seg.words):
            self.assertGreaterEqual(w.start, seg.start)
            self.assertLessEqual(w.end, seg.end)
            if i > 0:
                self.assertGreaterEqual(w.start, seg.words[i - 1].start)

    def test_separate_translation_cache_keyed_by_lang_and_engine(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            vid = root / "clip.mp4"
            vid.write_bytes(b"video")
            cache = AnalysisCache(root / "cache")
            tr_hi = self._make_transcript("hi", count=1)
            cache.save_translation(vid, "base", "hi", "nllb", tr_hi)

            loaded = cache.load_translation(vid, "base", "hi", "nllb")
            self.assertIsNotNone(loaded)
            assert loaded is not None
            self.assertEqual(loaded.segments[0].text, "Hello world 0")
            self.assertIsNone(cache.load_translation(vid, "base", "hi", "ollama"))

    def test_nllb_status_checksum_and_download_cancel(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ctx = BridgeContext(notify_fn=lambda _m, _p: None, config_dir=str(root / "cfg"))
            ctx.dirs = dataclasses.replace(ctx.dirs, models=root / "models")
            st = handle_nllb_status(ctx, {})
            self.assertFalse(st["installed"])
            self.assertEqual(st["license"], TRANSLATION_MODELS[DEFAULT_TRANSLATION_MODEL]["license"])

            # Checksum verification pass & mismatch
            mdir = root / "models" / DEFAULT_TRANSLATION_MODEL
            mdir.mkdir(parents=True, exist_ok=True)
            for fn in ("config.json", "model.bin", "shared_vocabulary.txt", "tokenizer.json"):
                (mdir / fn).write_bytes(b"abc")
            good_hash = hashlib.sha256(b"abc").hexdigest()
            verify_nllb_checksums(mdir, {"required_files": ("model.bin",), "file_sha256": {"model.bin": good_hash}})
            with self.assertRaises(VVCError):
                verify_nllb_checksums(mdir, {"required_files": ("model.bin",), "file_sha256": {}})
            with self.assertRaises(VVCError):
                verify_nllb_checksums(mdir, {"required_files": ("model.bin",), "file_sha256": {"model.bin": "0" * 64}})

            # Cancel before download
            tok = CancelToken()
            tok.cancel()
            with self.assertRaises(Cancelled):
                ensure_nllb_model(root / "models2", cancel=tok)

    @unittest.skipUnless(_installed_nllb_dir() is not None, "NLLB model not installed locally")
    def test_real_nllb_sentence_pairs(self) -> None:
        model_dir = _installed_nllb_dir()
        assert model_dir is not None
        tr = NllbTranslator(model_dir=model_dir)
        hi_en = tr.translate_segments(["नमस्ते दुनिया"], target_lang="en", source_lang="hi")
        self.assertIsNotNone(hi_en)
        self.assertTrue(any("hello" in x.lower() for x in (hi_en or [])))

        en_te = tr.translate_segments(["Hello friend"], target_lang="te", source_lang="en")
        self.assertIsNotNone(en_te)
        self.assertTrue(bool(en_te and en_te[0].strip()))

        es_en = tr.translate_segments(["Hola mundo"], target_lang="en", source_lang="es")
        self.assertIsNotNone(es_en)
        self.assertTrue(any("hello" in x.lower() for x in (es_en or [])))


if __name__ == "__main__":
    unittest.main()
