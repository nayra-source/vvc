import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from vvc.analysis.transcribe import FasterWhisperTranscriber, clear_model_cache
from vvc.hardware import EncoderChoice, HardwareInfo
from vvc.platform_utils import assets_dir, resolve_bundled_whisper_model


def _dummy_hw() -> HardwareInfo:
    return HardwareInfo(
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


class TestBundledResources(unittest.TestCase):
    def setUp(self) -> None:
        clear_model_cache()

    def tearDown(self) -> None:
        clear_model_cache()

    def test_resolve_bundled_whisper_model_direct_and_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            models_root = Path(tmp) / "models"
            # Direct layout
            direct = models_root / "base"
            direct.mkdir(parents=True)
            (direct / "model.bin").write_bytes(b"123")
            self.assertEqual(resolve_bundled_whisper_model("base", models_root), direct)

            # HF snapshot layout
            snap = models_root / "small" / "models--Systran--faster-whisper-small" / "snapshots" / "abc"
            snap.mkdir(parents=True)
            (snap / "model.bin").write_bytes(b"456")
            self.assertEqual(resolve_bundled_whisper_model("small", models_root), snap)

            # Missing model
            self.assertIsNone(resolve_bundled_whisper_model("medium", models_root))

    def test_assets_dir_frozen_windows_linux_layout(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            resources_dir = Path(tmp) / "resources"
            bridge_dir = resources_dir / "vvc-bridge"
            assets = resources_dir / "assets"
            bridge_dir.mkdir(parents=True)
            assets.mkdir(parents=True)
            fake_exe = bridge_dir / "vvc-bridge"
            fake_exe.write_text("", encoding="utf-8")

            with patch.object(sys, "frozen", True, create=True), patch.object(sys, "executable", str(fake_exe)):
                self.assertEqual(assets_dir().resolve(), assets.resolve())

    def test_transcriber_uses_bundled_model_offline(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_model_dir = Path(tmp) / "models" / "base"
            fake_model_dir.mkdir(parents=True)
            (fake_model_dir / "model.bin").write_bytes(b"123")

            mock_fw = types.ModuleType("faster_whisper")
            mock_cls = MagicMock(return_value=MagicMock())
            mock_fw.WhisperModel = mock_cls  # type: ignore[attr-defined]

            with (
                patch("vvc.analysis.transcribe.resolve_bundled_whisper_model", return_value=fake_model_dir),
                patch.dict(sys.modules, {"faster_whisper": mock_fw}),
            ):
                t = FasterWhisperTranscriber("base", _dummy_hw(), "auto", Path(tmp) / "cache", lambda _m: None)
                t._load_model()
                mock_cls.assert_called_once()
                args, kwargs = mock_cls.call_args
                self.assertEqual(args[0], str(fake_model_dir))
                self.assertTrue(kwargs["local_files_only"])


if __name__ == "__main__":
    unittest.main()
