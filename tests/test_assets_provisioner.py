"""Unit tests for vvc.core.assets (asset provisioner) and hardware fallback."""
from __future__ import annotations

import hashlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from vvc.core.assets import (
    download_file,
    ensure_light_asd_model,
    ensure_yunet_model,
)
from vvc.hardware import detect_hardware
from vvc.models import VVCError


class _FakeResponse:
    def __init__(self, data: bytes, status_code: int = 200) -> None:
        self._data = data
        self.status_code = status_code
        self.headers = {"Content-Length": str(len(data))}

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def iter_content(self, chunk_size: int = 65536):
        for i in range(0, len(self._data), chunk_size):
            yield self._data[i : i + chunk_size]


class TestAssetProvisioner(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_refuses_non_https_url(self) -> None:
        dest = self.tmp_path / "model.bin"
        with self.assertRaises(VVCError):
            download_file(("http://example.com/model.bin",), dest)

    def test_idempotent_skip_and_corrupt_redownload(self) -> None:
        payload = b"valid-model-bytes-" * 10
        sha = hashlib.sha256(payload).hexdigest()
        dest = self.tmp_path / "model.bin"
        dest.write_bytes(payload)

        with patch("vvc.core.assets.requests.get") as mock_get:
            res = download_file(("https://example.com/m.bin",), dest, sha256=sha, min_bytes=10)
            self.assertEqual(res, dest)
            mock_get.assert_not_called()

        # Corrupt the file -> must re-download
        dest.write_bytes(b"corrupt")
        with patch("vvc.core.assets.requests.get", return_value=_FakeResponse(payload)) as mock_get:
            res = download_file(("https://example.com/m.bin",), dest, sha256=sha, min_bytes=10)
            self.assertEqual(res, dest)
            self.assertEqual(dest.read_bytes(), payload)
            mock_get.assert_called_once()

    def test_graceful_fallback_returns_none_offline(self) -> None:
        empty_assets = self.tmp_path / "no_assets"
        empty_models = self.tmp_path / "models"
        with patch("vvc.core.assets.time.sleep"), patch("vvc.core.assets.requests.get", side_effect=OSError("offline")):
            self.assertIsNone(ensure_yunet_model(empty_models, assets=empty_assets))
            self.assertIsNone(ensure_light_asd_model(empty_models, assets=empty_assets))

    def test_hardware_encoder_falls_back_to_libx264_when_hw_fails(self) -> None:
        with patch("vvc.hardware.test_encoder", return_value=(False, "no gpu")):
            hw = detect_hardware()
            self.assertEqual(hw.h264_encoder.name, "libx264")
            self.assertFalse(hw.h264_encoder.hardware)


if __name__ == "__main__":
    unittest.main()
