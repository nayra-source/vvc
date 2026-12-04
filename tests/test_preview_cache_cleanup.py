"""Unit tests for preview & camera_path cache TTL and LRU eviction."""
from __future__ import annotations

import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from bridge.task_handlers import _PREVIEW_INFLIGHT, _PREVIEW_INFLIGHT_LOCK, cleanup_preview_cache


def _write_sized_file(path: Path, size: int, mtime: float) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    os.utime(path, (mtime, mtime))


class TestPreviewCacheCleanup(unittest.TestCase):
    def test_ttl_expiration_removes_only_old_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache_dir = Path(tmp)
            now = 1_700_000_000.0
            old_ts = now - (8 * 86400.0)
            fresh_ts = now - (2 * 86400.0)

            old_prev = cache_dir / "previews" / "prev_old.mp4"
            fresh_prev = cache_dir / "previews" / "prev_fresh.mp4"
            old_cam = cache_dir / "camera_paths" / "cam_old.npy"
            fresh_cam = cache_dir / "camera_paths" / "cam_fresh.npy"

            _write_sized_file(old_prev, 100, old_ts)
            _write_sized_file(fresh_prev, 100, fresh_ts)
            _write_sized_file(old_cam, 50, old_ts)
            _write_sized_file(fresh_cam, 50, fresh_ts)

            stats = cleanup_preview_cache(cache_dir, max_age_days=7.0, max_bytes=10_000, now=now)

            self.assertFalse(old_prev.exists())
            self.assertFalse(old_cam.exists())
            self.assertTrue(fresh_prev.exists())
            self.assertTrue(fresh_cam.exists())
            self.assertEqual(stats["removed_ttl"], 2)
            self.assertEqual(stats["removed_lru"], 0)
            self.assertEqual(stats["freed_bytes"], 150)

    def test_lru_eviction_drops_below_80_percent_oldest_first(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache_dir = Path(tmp)
            now = 1_700_000_000.0

            f1 = cache_dir / "previews" / "prev_1.mp4"
            f2 = cache_dir / "camera_paths" / "cam_2.npy"
            f3 = cache_dir / "previews" / "prev_3.mp4"
            f4 = cache_dir / "previews" / "prev_4.mp4"

            # Total = 1000 bytes; max_bytes = 500 -> target = 400 (80%)
            _write_sized_file(f1, 250, now - 400)
            _write_sized_file(f2, 250, now - 300)
            _write_sized_file(f3, 250, now - 200)
            _write_sized_file(f4, 250, now - 100)

            stats = cleanup_preview_cache(cache_dir, max_age_days=7.0, max_bytes=500, now=now)

            self.assertFalse(f1.exists())
            self.assertFalse(f2.exists())
            self.assertFalse(f3.exists())
            self.assertTrue(f4.exists())
            self.assertEqual(stats["removed_lru"], 3)
            self.assertLessEqual(stats["remaining_bytes"], 400)

    def test_protects_tmp_and_inflight_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache_dir = Path(tmp)
            now = 1_700_000_000.0
            old_ts = now - (10 * 86400.0)

            tmp_prev = cache_dir / "previews" / ".prev_abc.123.tmp.mp4"
            tmp_cam = cache_dir / "camera_paths" / "cam_xyz.tmp.npy"
            inflight_prev = cache_dir / "previews" / "prev_activekey123.mp4"
            stale_prev = cache_dir / "previews" / "prev_stale.mp4"

            _write_sized_file(tmp_prev, 200, old_ts)
            _write_sized_file(tmp_cam, 200, old_ts)
            _write_sized_file(inflight_prev, 200, old_ts)
            _write_sized_file(stale_prev, 200, old_ts)

            with _PREVIEW_INFLIGHT_LOCK:
                _PREVIEW_INFLIGHT["activekey123"] = threading.Event()
            try:
                stats = cleanup_preview_cache(cache_dir, max_age_days=7.0, max_bytes=100, now=now)
            finally:
                with _PREVIEW_INFLIGHT_LOCK:
                    _PREVIEW_INFLIGHT.pop("activekey123", None)

            self.assertTrue(tmp_prev.exists())
            self.assertTrue(tmp_cam.exists())
            self.assertTrue(inflight_prev.exists())
            self.assertFalse(stale_prev.exists())
            self.assertEqual(stats["removed_ttl"], 1)

    def test_unlink_oserror_does_not_crash(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache_dir = Path(tmp)
            now = 1_700_000_000.0
            old_prev = cache_dir / "previews" / "prev_locked.mp4"
            _write_sized_file(old_prev, 100, now - (9 * 86400.0))

            with patch.object(Path, "unlink", side_effect=OSError("locked")):
                stats = cleanup_preview_cache(cache_dir, max_age_days=7.0, max_bytes=1000, now=now)

            self.assertEqual(stats["removed_ttl"], 0)
            self.assertTrue(old_prev.exists())


if __name__ == "__main__":
    unittest.main()
