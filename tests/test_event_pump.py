from __future__ import annotations

import logging
import sys
import unittest
from pathlib import Path

# Add project root to sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from vvc.core.events import ItemEvent
from vvc.models import ExportResult


def test_pump_resilience() -> None:
    try:
        import tkinter as tk
        test_tk = tk.Tk()
        test_tk.withdraw()
        test_tk.destroy()
    except Exception as e:
        raise unittest.SkipTest(f"No graphical display available ({e})") from e

    from vvc.gui.app import App

    # Capture logs to verify error logging
    logger = logging.getLogger("vvc.gui")
    log_records: list[logging.LogRecord] = []

    class TestLogHandler(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            log_records.append(record)

    handler = TestLogHandler()
    logger.addHandler(handler)

    app = App()
    app.update()

    # 1. Inject ExportResult with path=None (failed clip)
    res_failed = ExportResult(
        clip_id=101,
        ok=False,
        path=None,
        mode="encode",
        encoder="libx264",
        seconds=1.5,
        error="Encoder failure",
        notes=[],
    )
    event_failed = ItemEvent(kind="export", name="clip_exported", payload=res_failed)
    app._handle_event(event_failed)
    app.update()

    # 2. Inject ExportResult with a real Path (successful clip)
    res_ok = ExportResult(
        clip_id=102,
        ok=True,
        path=Path("/tmp/clip_102.mp4"),
        mode="copy",
        encoder="copy",
        seconds=0.5,
        error=None,
        notes=["1080x1920"],
    )
    event_ok = ItemEvent(kind="export", name="clip_exported", payload=res_ok)
    app._handle_event(event_ok)
    app.update()

    # 3. Inject a malformed event payload into the bridge
    # An event whose handling causes an error (or a custom bad event)
    class BrokenEvent:
        @property
        def kind(self) -> str:
            raise RuntimeError("Corrupted event payload test")

    broken_event = BrokenEvent()

    # Drain bridge and process via _pump_loop
    app._state.bridge.put(broken_event)  # type: ignore[arg-type]

    # Explicitly run pump loop
    app._pump_loop()
    app.update()

    # Verify pump didn't crash and status was updated
    status_text = app._lbl_status.cget("text")
    print("Status text after malformed event:", status_text)

    # Verify log output recorded the handled error
    error_logs = [r for r in log_records if r.levelno >= logging.ERROR]
    print(f"Recorded {len(error_logs)} error log(s).")
    for r in error_logs:
        print("  - Logged error:", r.getMessage())

    assert len(error_logs) == 1, f"Expected exactly 1 handled error log, got {len(error_logs)}"
    assert "Corrupted event payload test" in error_logs[0].getMessage() or (
        error_logs[0].exc_info and "Corrupted event payload test" in str(error_logs[0].exc_info[1])
    )

    logger.removeHandler(handler)
    app.destroy()
    print("Pump resilience test: PASS")


test_event_pump_resilience = test_pump_resilience

if __name__ == "__main__":
    test_pump_resilience()
