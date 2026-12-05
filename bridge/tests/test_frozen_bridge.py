"""Unit tests for frozen-bundle path resolution, startup hints, and environment logging."""
from __future__ import annotations

import logging
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from bridge.frozen import is_frozen, resource_dir
from bridge.server import _startup_error_hint
from vvc.logging_setup import log_environment
from vvc.platform_utils import assets_dir


class FrozenBridgeTests(unittest.TestCase):
    def test_assets_dir_non_frozen(self) -> None:
        d = assets_dir()
        self.assertTrue(d.is_dir(), f"Expected assets dir to exist: {d}")
        self.assertTrue((d / "face_detection_yunet_2023mar.onnx").is_file())

    def test_assets_dir_frozen_meipass(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            mp = Path(td)
            (mp / "assets").mkdir()
            (mp / "assets" / "face_detection_yunet_2023mar.onnx").write_bytes(b"onnx")
            with mock.patch.object(sys, "frozen", True, create=True), mock.patch.object(
                sys, "_MEIPASS", str(mp), create=True
            ):
                self.assertTrue(is_frozen())
                self.assertTrue(resource_dir() == mp or bool(os.environ.get("VVC_RESOURCES")))
                resolved = assets_dir()
                self.assertEqual(resolved, mp / "assets")
                self.assertTrue((resolved / "face_detection_yunet_2023mar.onnx").is_file())

    def test_startup_error_hint_frozen_vs_dev(self) -> None:
        with mock.patch("bridge.server.is_frozen", return_value=True):
            hint = _startup_error_hint()
            self.assertIn("reinstall", hint.lower())
            self.assertIn("log", hint.lower())
            self.assertNotIn(".venv", hint)
            self.assertNotIn("PYTHONPATH", hint)

        with mock.patch("bridge.server.is_frozen", return_value=False):
            dev_hint = _startup_error_hint()
            self.assertIn("PYTHONPATH", dev_hint)
            self.assertIn(".venv", dev_hint)
            ver_hint = _startup_error_hint(version_too_old=True)
            self.assertIn(".venv", ver_hint)

    def test_log_environment_logs_frozen_and_numpy(self) -> None:
        records: list[str] = []

        class _ListHandler(logging.Handler):
            def emit(self, record: logging.LogRecord) -> None:
                records.append(record.getMessage())

        test_logger = logging.getLogger("vvc.test_frozen_env")
        test_logger.setLevel(logging.INFO)
        handler = _ListHandler()
        test_logger.addHandler(handler)
        try:
            log_environment(test_logger)
        finally:
            test_logger.removeHandler(handler)

        joined = "\n".join(records)
        self.assertIn("sys.executable=", joined)
        self.assertIn("sys.frozen=", joined)
        self.assertIn("numpy (runtime):", joined)


if __name__ == "__main__":
    unittest.main()
