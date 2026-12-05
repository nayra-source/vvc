from __future__ import annotations

import logging
import queue
import threading
import traceback
from collections.abc import Callable
from typing import Any

from vvc.core.events import CancelToken, Emitter, Event
from vvc.errors import map_exception
from vvc.models import Cancelled, VVCError


class UiBridge:
    """Thread-safe FIFO bridge connecting worker background threads to the UI thread."""

    def __init__(self) -> None:
        self._queue: queue.Queue[Event] = queue.Queue()

    def put(self, event: Event) -> None:
        """Enqueue an event from any thread."""
        self._queue.put(event)

    def drain(self, max_items: int = 200) -> list[Event]:
        """Non-blocking drain of up to max_items events from the queue."""
        events: list[Event] = []
        for _ in range(max_items):
            try:
                events.append(self._queue.get_nowait())
            except queue.Empty:
                break
        return events

    def clear(self) -> None:
        """Discard all pending events in the queue."""
        while True:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break


class BackgroundTask:
    """Runs a task function in a dedicated daemon thread with cancellation and exception routing."""

    def __init__(
        self,
        kind: str,
        target: Callable[[CancelToken, Emitter], Any],
        bridge: UiBridge,
    ) -> None:
        self._kind = kind
        self._target = target
        self._bridge = bridge
        self._cancel_token = CancelToken()
        self._emitter = Emitter(kind=kind, sink=bridge.put)
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    @property
    def kind(self) -> str:
        """Return the task kind identifier."""
        return self._kind

    @property
    def cancel_token(self) -> CancelToken:
        """Return the associated CancelToken."""
        return self._cancel_token

    @property
    def running(self) -> bool:
        """Return True if the background thread is currently running."""
        with self._lock:
            return self._thread.is_alive() if self._thread is not None else False

    def start(self) -> None:
        """Start the background daemon thread."""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._thread = threading.Thread(
                target=self._run,
                name=f"vvc-task-{self._kind}",
                daemon=True,
            )
            self._thread.start()

    def cancel(self) -> None:
        """Request cooperative cancellation."""
        self._cancel_token.cancel()

    def join(self, timeout: float | None = None) -> None:
        """Wait for the worker thread to terminate."""
        with self._lock:
            t = self._thread
        if t is not None:
            t.join(timeout=timeout)

    def _run(self) -> None:
        """Execute target and guarantee exactly one terminal event (DoneEvent or ErrorEvent)."""
        logger = logging.getLogger(f"vvc.worker.{self._kind}")
        try:
            result = self._target(self._cancel_token, self._emitter)
            self._emitter.done(payload=result, cancelled=False)
        except Cancelled:
            logger.info(f"Task '{self._kind}' cancelled by user.")
            self._emitter.done(payload=None, cancelled=True)
        except VVCError as exc:
            logger.warning(f"Task '{self._kind}' user error: {exc}")
            friendly = map_exception(exc, context=self._kind)
            self._emitter.error(
                message=friendly.user_message,
                code=friendly.code,
                user_message=friendly.user_message,
                user_hint=friendly.user_hint,
                retryable=friendly.retryable,
                technical_detail=friendly.technical_detail,
            )
        except Exception as exc:
            tb = traceback.format_exc()
            logger.error(f"Task '{self._kind}' unexpected error: {exc}\n{tb}")
            friendly = map_exception(exc, context=self._kind)
            self._emitter.error(
                message=friendly.user_message,
                traceback=tb,
                code=friendly.code,
                user_message=friendly.user_message,
                user_hint=friendly.user_hint,
                retryable=friendly.retryable,
                technical_detail=friendly.technical_detail,
            )
