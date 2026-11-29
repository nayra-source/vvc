"""Unit tests for frozen-bundle path resolution and VVC_BRIDGE_CMD support."""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path
from unittest import mock

from bridge.frozen import is_frozen, resource_dir
from vvc.platform_utils import assets_dir


def test_assets_dir_non_frozen() -> None:
    d = assets_dir()
    assert d.is_dir(), f"Expected assets dir to exist: {d}"
    assert (d / "face_detection_yunet_2023mar.onnx").is_file()


def test_assets_dir_frozen_meipass() -> None:
    with tempfile.TemporaryDirectory() as td:
        mp = Path(td)
        (mp / "assets").mkdir()
        (mp / "assets" / "face_detection_yunet_2023mar.onnx").write_bytes(b"onnx")
        with mock.patch.object(sys, "frozen", True, create=True), mock.patch.object(
            sys, "_MEIPASS", str(mp), create=True
        ):
            assert is_frozen() is True
            assert resource_dir() == mp or os.environ.get("VVC_RESOURCES")
            resolved = assets_dir()
            assert resolved == mp / "assets"
            assert (resolved / "face_detection_yunet_2023mar.onnx").is_file()


if __name__ == "__main__":
    test_assets_dir_non_frozen()
    test_assets_dir_frozen_meipass()
    print("PASS: bridge/tests/test_frozen_bridge.py")
