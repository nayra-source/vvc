import sys
import tempfile
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np

from vvc.analysis.transcribe import (
    FasterWhisperTranscriber,
    MlxWhisperTranscriber,
    clear_model_cache,
    create_transcriber,
    is_apple_silicon,
)
from vvc.core.events import CancelToken
from vvc.hardware import EncoderChoice, HardwareInfo
from vvc.models import AnalysisSettings


def _dummy_hw(cuda: bool = False) -> HardwareInfo:
    return HardwareInfo(
        os_name="macos" if not cuda else "linux",
        arch="arm64",
        ffmpeg_path=Path("ffmpeg"),
        ffprobe_path=Path("ffprobe"),
        ffmpeg_version="7.0",
        encoders=frozenset({"libx264"}),
        has_libx264=True,
        has_subtitles_filter=True,
        cuda_available=cuda,
        cuda_device_name="RTX" if cuda else "",
        whisper_device="cuda" if cuda else "cpu",
        whisper_compute="float16" if cuda else "int8",
        h264_encoder=EncoderChoice("libx264", hardware=False),
        notes=(),
    )


class TestTranscribeOptimization(unittest.TestCase):
    def setUp(self) -> None:
        clear_model_cache()

    def tearDown(self) -> None:
        clear_model_cache()

    def test_model_cache_reused_and_batched_ndarray_used(self) -> None:
        fake_word = SimpleNamespace(word="hello", start=0.1, end=0.5, probability=0.95)
        fake_seg = SimpleNamespace(text="hello", start=0.1, end=0.5, words=[fake_word])
        fake_info = SimpleNamespace(language="en", duration=1.0)

        mock_batched_inst = MagicMock()
        mock_batched_inst.transcribe.return_value = ([fake_seg], fake_info)

        mock_fw_mod = types.ModuleType("faster_whisper")
        mock_model_cls = MagicMock(return_value=MagicMock())
        mock_batched_cls = MagicMock(return_value=mock_batched_inst)
        mock_fw_mod.WhisperModel = mock_model_cls  # type: ignore[attr-defined]
        mock_fw_mod.BatchedInferencePipeline = mock_batched_cls  # type: ignore[attr-defined]

        with tempfile.TemporaryDirectory() as tmp, patch.dict(sys.modules, {"faster_whisper": mock_fw_mod}):
            hw = _dummy_hw(cuda=False)
            t1 = FasterWhisperTranscriber("base", hw, "auto", Path(tmp), lambda _m: None)
            t2 = FasterWhisperTranscriber("base", hw, "auto", Path(tmp), lambda _m: None)

            audio = np.zeros(16000, dtype=np.float32)
            tr1 = t1.transcribe(audio, None, CancelToken())
            tr2 = t2.transcribe(audio, None, CancelToken())

            self.assertEqual(mock_model_cls.call_count, 1)
            self.assertEqual(tr1.segments[0].words[0].text, "hello")
            self.assertEqual(tr2.segments[0].text, "hello")
            _, kwargs = mock_batched_inst.transcribe.call_args
            self.assertEqual(kwargs["batch_size"], 4)
            self.assertTrue(kwargs["word_timestamps"])
            self.assertTrue(kwargs["vad_filter"])
            self.assertFalse(kwargs["condition_on_previous_text"])

    def test_platform_routing_and_mlx_fallback(self) -> None:
        self.assertTrue(is_apple_silicon("darwin", "arm64"))
        self.assertFalse(is_apple_silicon("win32", "AMD64"))
        self.assertFalse(is_apple_silicon("linux", "x86_64"))

        settings = AnalysisSettings(whisper_model="base", device="auto")
        hw_win = _dummy_hw(cuda=True)

        with tempfile.TemporaryDirectory() as tmp:
            # Windows/Linux always get FasterWhisperTranscriber
            tr_win = create_transcriber(settings, hw_win, Path(tmp), lambda _m: None, platform_name="win32", machine="AMD64")
            self.assertIsInstance(tr_win, FasterWhisperTranscriber)

            # macOS arm64 with mlx_whisper present uses MlxWhisperTranscriber and falls back on error
            with patch("importlib.util.find_spec", return_value=object()):
                tr_mac = create_transcriber(settings, _dummy_hw(False), Path(tmp), lambda _m: None, platform_name="darwin", machine="arm64")
                self.assertIsInstance(tr_mac, MlxWhisperTranscriber)
                assert isinstance(tr_mac, MlxWhisperTranscriber)
                tr_mac.fallback = MagicMock()
                tr_mac.fallback.transcribe.return_value = SimpleNamespace(language="en", segments=[])

                bad_mlx = types.ModuleType("mlx_whisper")
                bad_mlx.transcribe = MagicMock(side_effect=RuntimeError("metal failed"))  # type: ignore[attr-defined]
                with patch.dict(sys.modules, {"mlx_whisper": bad_mlx}):
                    audio = np.zeros(16000, dtype=np.float32)
                    tr_mac.transcribe(audio, None, CancelToken())
                    tr_mac.fallback.transcribe.assert_called_once()


if __name__ == "__main__":
    unittest.main()
