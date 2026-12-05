"""Tests for Emitter.item() arity regression, vvc.errors.map_exception, and bridge error serialization."""
from __future__ import annotations

import errno
import socket
import unittest

from bridge.serialize import serialize_event
from vvc.core.events import CancelToken, Emitter, ErrorEvent
from vvc.core.workers import BackgroundTask, UiBridge
from vvc.errors import ERROR_CODES, make_friendly_error, map_exception
from vvc.models import Cancelled, ToolMissingError, VVCError

_FORBIDDEN_SUBSTRINGS = (
    "Traceback",
    "Error:",
    "TypeError",
    "OSError",
    "VVCError",
    "KeyError",
    "positional argument",
    "/Users/",
    "C:\\",
)


class EmitterAndErrorsTests(unittest.TestCase):
    def test_emitter_item_arity_regression(self) -> None:
        bridge = UiBridge()
        emit = Emitter("analyze", bridge.put)
        emit.item("events_ready", {"events_ready": True, "caption_events": {}})
        events = bridge.drain()
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].name, "events_ready")
        with self.assertRaises(TypeError):
            emit.item("captions", "events_ready", {})  # type: ignore[misc]

    def test_map_exception_table(self) -> None:
        cases: list[tuple[BaseException, str, str]] = [
            (Cancelled(), "", "CANCELLED"),
            (MemoryError("cannot allocate"), "", "OUT_OF_MEMORY"),
            (OSError(errno.ENOSPC, "No space left on device"), "", "DISK_FULL"),
            (PermissionError(errno.EACCES, "Permission denied"), "", "PERMISSION_DENIED"),
            (FileNotFoundError(errno.ENOENT, "No such file or directory"), "", "FILE_NOT_FOUND"),
            (TimeoutError("timed out"), "", "NETWORK_OFFLINE"),
            (socket.gaierror("nodename nor servname provided"), "", "NETWORK_OFFLINE"),
            (ToolMissingError("ffmpeg not found"), "", "BACKEND_UNAVAILABLE"),
            (VVCError("moov atom not found in /Users/alice/video.mp4"), "", "UNSUPPORTED_FORMAT"),
            (VVCError("file is corrupt or truncated"), "", "FILE_UNREADABLE"),
            (VVCError("Ollama is not running"), "", "OLLAMA_UNAVAILABLE"),
            (VVCError("NLLB translation failed"), "", "TRANSLATION_FAILED"),
            (VVCError("video unavailable (private_or_removed)"), "download", "DOWNLOAD_UNAVAILABLE"),
            (VVCError("yt-dlp failed"), "download", "DOWNLOAD_FAILED"),
            (VVCError("Could not download whisper model"), "assets", "ASSET_DOWNLOAD_FAILED"),
            (VVCError("ffmpeg exited with code 1"), "", "FFMPEG_FAILED"),
            (VVCError("clip failed"), "export", "EXPORT_FAILED"),
            (VVCError("'clip_ids' list is required."), "", "INVALID_INPUT"),
            (TypeError("Emitter.item() takes 3 positional arguments but 4 were given"), "", "UNKNOWN"),
            (KeyError("missing_key"), "", "UNKNOWN"),
        ]
        for exc, ctx, expected_code in cases:
            f = map_exception(exc, context=ctx)
            self.assertEqual(f.code, expected_code, f"Failed for {exc!r} (ctx={ctx!r})")
            self.assertTrue(f.user_message)
            self.assertTrue(f.user_hint)
            self.assertTrue(f.technical_detail)
            for bad in _FORBIDDEN_SUBSTRINGS:
                self.assertNotIn(bad, f.user_message, f"Forbidden {bad!r} in user_message for {expected_code}")
                self.assertNotIn(bad, f.user_hint, f"Forbidden {bad!r} in user_hint for {expected_code}")

    def test_all_error_codes_have_clean_copy(self) -> None:
        for code in ERROR_CODES:
            f = make_friendly_error(code, "raw detail")
            self.assertEqual(f.code, code)
            for bad in _FORBIDDEN_SUBSTRINGS:
                self.assertNotIn(bad, f.user_message)
                self.assertNotIn(bad, f.user_hint)

    def test_background_task_maps_unexpected_exception_and_preserves_traceback(self) -> None:
        bridge = UiBridge()

        def boom(_cancel: CancelToken, _emit: Emitter) -> None:
            raise TypeError("Emitter.item() takes 3 positional arguments but 4 were given")

        task = BackgroundTask(kind="analyze", target=boom, bridge=bridge)
        task.start()
        task.join(timeout=5.0)
        events = bridge.drain()
        err_events = [e for e in events if isinstance(e, ErrorEvent)]
        self.assertEqual(len(err_events), 1)
        ev = err_events[0]
        self.assertEqual(ev.code, "UNKNOWN")
        self.assertIn("Something went wrong on our side", ev.user_message)
        self.assertNotIn("positional argument", ev.user_message)
        self.assertIn("TypeError", ev.traceback)

        serialized = serialize_event(ev, task_id="t1")
        self.assertEqual(serialized["code"], "UNKNOWN")
        self.assertEqual(serialized["user_message"], ev.user_message)
        self.assertIn("TypeError", serialized["technical_detail"])
