from __future__ import annotations

import logging
import subprocess
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from vvc.models import Cancelled
from vvc.platform_utils import (
    register_process as global_register_process,
    unregister_process as global_unregister_process,
)

LogFn = Callable[[str], None]
ProgressFn = Callable[[float, str], None]  # (fraction 0..1 within a stage, message)


# --------------------------------------------------------------------------- #
# Cooperative Cancellation Token
# --------------------------------------------------------------------------- #
class CancelToken:
    """Cooperative cancellation token that sets a flag and terminates child subprocesses."""

    def __init__(self) -> None:
        self._event = threading.Event()
        self._lock = threading.Lock()
        self._processes: set[subprocess.Popen[Any]] = set()

    def cancel(self) -> None:
        """Signal cancellation and terminate/kill all registered subprocesses."""
        self._event.set()
        with self._lock:
            procs = list(self._processes)

        for proc in procs:
            try:
                if proc.poll() is None:
                    proc.terminate()
                    # Schedule a hard kill after 2 seconds if still alive
                    def _force_kill(p: subprocess.Popen[Any]) -> None:
                        try:
                            if p.poll() is None:
                                p.kill()
                        except Exception:
                            pass

                    timer = threading.Timer(2.0, _force_kill, args=(proc,))
                    timer.daemon = True
                    timer.start()
            except Exception:
                pass

    def is_set(self) -> bool:
        """Return True if cancellation has been requested."""
        return self._event.is_set()

    def raise_if_cancelled(self) -> None:
        """Raise Cancelled if cancellation has been requested."""
        if self._event.is_set():
            raise Cancelled()

    def wait(self, timeout: float | None = None) -> bool:
        """Wait for cancellation up to timeout seconds. Return True if set."""
        return self._event.wait(timeout=timeout)

    def register_process(self, proc: subprocess.Popen[Any]) -> None:
        """Register an active subprocess for termination if cancelled."""
        with self._lock:
            self._processes.add(proc)
        global_register_process(proc)
        if self._event.is_set():
            try:
                proc.terminate()
            except Exception:
                pass

    def unregister_process(self, proc: subprocess.Popen[Any]) -> None:
        """Unregister a finished subprocess."""
        with self._lock:
            self._processes.discard(proc)
        global_unregister_process(proc)


# --------------------------------------------------------------------------- #
# Event Definitions
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class LogEvent:
    kind: str
    level: str
    text: str


@dataclass(frozen=True)
class ProgressEvent:
    kind: str
    stage: str
    fraction: float  # OVERALL 0..1
    message: str
    eta_s: float | None = None
    telemetry: dict[str, Any] | None = None


@dataclass(frozen=True)
class ItemEvent:
    kind: str
    name: str
    payload: Any  # e.g. name="clip_exported", payload=ExportResult


@dataclass(frozen=True)
class DoneEvent:
    kind: str
    payload: Any
    cancelled: bool = False


@dataclass(frozen=True)
class ErrorEvent:
    kind: str
    message: str
    traceback: str = ""
    code: str = "UNKNOWN"
    user_message: str = ""
    user_hint: str = ""
    retryable: bool = True
    technical_detail: str = ""


Event = LogEvent | ProgressEvent | ItemEvent | DoneEvent | ErrorEvent


# --------------------------------------------------------------------------- #
# Event Emitter
# --------------------------------------------------------------------------- #
class Emitter:
    """Thread-safe event dispatcher for a background task or pipeline stage."""

    def __init__(self, kind: str, sink: Callable[[Event], None]) -> None:
        self.kind = kind
        self.sink = sink
        self._logger = logging.getLogger(f"vvc.{kind}")

    def log(self, text: str, level: str = "info") -> None:
        """Emit a LogEvent and write to the corresponding vvc logger."""
        lvl = level.lower()
        if lvl == "debug":
            self._logger.debug(text)
        elif lvl == "warning":
            self._logger.warning(text)
        elif lvl == "error":
            self._logger.error(text)
        elif lvl == "critical":
            self._logger.critical(text)
        else:
            self._logger.info(text)

        self.sink(LogEvent(kind=self.kind, level=lvl, text=text))

    def progress(
        self,
        stage: str,
        fraction: float,
        message: str = "",
        eta_s: float | None = None,
        telemetry: dict[str, Any] | None = None,
    ) -> None:
        """Emit a ProgressEvent with fraction clamped to [0.0, 1.0]."""
        clamped = max(0.0, min(1.0, float(fraction)))
        self.sink(
            ProgressEvent(
                kind=self.kind,
                stage=stage,
                fraction=clamped,
                message=message,
                eta_s=eta_s,
                telemetry=telemetry,
            )
        )

    def item(self, name: str, payload: Any) -> None:
        """Emit an ItemEvent with arbitrary payload."""
        self.sink(ItemEvent(kind=self.kind, name=name, payload=payload))

    def done(self, payload: Any = None, cancelled: bool = False) -> None:
        """Emit a DoneEvent indicating task completion."""
        self.sink(DoneEvent(kind=self.kind, payload=payload, cancelled=cancelled))

    def error(
        self,
        message: str,
        traceback: str = "",
        *,
        code: str = "UNKNOWN",
        user_message: str = "",
        user_hint: str = "",
        retryable: bool = True,
        technical_detail: str = "",
    ) -> None:
        """Emit an ErrorEvent indicating a failure."""
        self.sink(
            ErrorEvent(
                kind=self.kind,
                message=message,
                traceback=traceback,
                code=code,
                user_message=user_message or message,
                user_hint=user_hint,
                retryable=retryable,
                technical_detail=technical_detail,
            )
        )

    def log_fn(self) -> LogFn:
        """Return a callable LogFn adapter suitable for analysis and media helpers."""
        return lambda text: self.log(text, level="info")

    def stage_progress(self, stage: str, start: float, end: float) -> ProgressFn:
        """Return a ProgressFn mapping a stage-local 0..1 into overall [start, end]."""
        def on_progress(local_frac: float, message: str = "") -> None:
            clamped = max(0.0, min(1.0, float(local_frac)))
            overall = start + clamped * (end - start)
            self.progress(stage=stage, fraction=overall, message=message)

        return on_progress
