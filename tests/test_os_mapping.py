import unittest
from pathlib import Path

from vvc.os_mapping import (
    default_export_ext,
    default_videos_dir,
    modifier_key_label,
    normalize_os,
    preferred_hw_encoders,
)


class TestOsMapping(unittest.TestCase):
    def test_normalize_os(self) -> None:
        self.assertEqual(normalize_os("darwin"), "macos")
        self.assertEqual(normalize_os("macos"), "macos")
        self.assertEqual(normalize_os("win32"), "windows")
        self.assertEqual(normalize_os("windows"), "windows")
        self.assertEqual(normalize_os("linux"), "linux")

    def test_default_export_ext(self) -> None:
        self.assertEqual(default_export_ext("darwin"), ".mov")
        self.assertEqual(default_export_ext("win32"), ".mp4")
        self.assertEqual(default_export_ext("linux"), ".mp4")

    def test_preferred_hw_encoders(self) -> None:
        self.assertEqual(preferred_hw_encoders("darwin"), ("h264_videotoolbox",))
        self.assertIn("h264_nvenc", preferred_hw_encoders("win32"))
        self.assertIn("h264_vaapi", preferred_hw_encoders("linux"))

    def test_modifier_key_label(self) -> None:
        self.assertEqual(modifier_key_label("darwin"), "Cmd")
        self.assertEqual(modifier_key_label("win32"), "Ctrl")
        self.assertEqual(modifier_key_label("linux"), "Ctrl")

    def test_default_videos_dir(self) -> None:
        fake_home = Path("/tmp/testuser")
        self.assertEqual(default_videos_dir("darwin", fake_home), fake_home / "Movies")
        self.assertEqual(default_videos_dir("win32", fake_home), fake_home / "Videos")


if __name__ == "__main__":
    unittest.main()
