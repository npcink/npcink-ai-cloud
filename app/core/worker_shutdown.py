"""Cooperative shutdown for the synchronous worker entrypoints only."""

from __future__ import annotations

import signal
import time
from collections.abc import Iterator
from contextlib import contextmanager
from types import FrameType

# None outside the daemon: API calls, manual tasks and imports keep their own policies.
_stopping: bool | None = None


def stop_requested() -> bool:
    return _stopping is True


def _request_stop(signum: int, frame: FrameType | None) -> None:
    # Never raise through a claim, callback, database commit or cleanup, or take a lock.
    global _stopping
    _stopping = True


@contextmanager
def worker_signals() -> Iterator[None]:
    global _stopping
    original = _stopping
    _stopping = False
    previous = signal.signal(signal.SIGTERM, _request_stop)
    try:
        yield
    finally:
        signal.signal(signal.SIGTERM, previous)
        _stopping = original


def idle_wait(seconds: float) -> None:
    if _stopping is None:
        time.sleep(seconds)
        return
    deadline = time.monotonic() + seconds
    while not stop_requested() and (remaining := deadline - time.monotonic()) > 0:
        time.sleep(min(remaining, 0.25))
