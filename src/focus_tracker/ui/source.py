"""The UI's only view of perception: a source that yields SignalFrames.

The UI never sees a camera frame. It depends on ``FrameSource``, so tests run with
a fake and the live app plugs in ``WorkerSource``, which wraps anything with the
``WorkerHandle`` start/stop/frames shape without importing worker internals.
"""

from __future__ import annotations

import threading
from collections import deque
from collections.abc import Callable, Iterator
from typing import Final, Protocol

from focus_tracker.core.signals import SignalFrame

_READ_SLICE_S: Final = 0.1
_JOIN_S: Final = 1.0
_MAX_QUEUED: Final = 256


class FrameSource(Protocol):
    """Start and stop perception, and hand over frames received since the last poll."""

    @property
    def active(self) -> bool: ...

    @property
    def failed(self) -> bool: ...

    def start(self) -> None: ...

    def stop(self) -> None: ...

    def poll(self) -> list[SignalFrame]: ...


class HandleLike(Protocol):
    def start(self) -> None: ...

    def stop(self) -> bool: ...

    def frames(self, timeout_s: float | None = None) -> Iterator[object]: ...


class WorkerSource:
    """Runs a worker handle's blocking reader on a thread and queues its frames.

    A fresh handle is made on every ``start`` because a stopped worker process
    cannot be restarted, and pause must release the camera. ``stop`` releases the
    handle first, so the camera is freed even if the reader is slow to notice;
    the reader only blocks for one short read slice at a time, so it exits within
    about that long. Each run has its own halt flag, so a reader that outlives its
    run can never mark a later run as failed. Queued frames are bounded (oldest
    dropped) and cleared on every start and stop so nothing leaks between runs.
    """

    def __init__(self, make_handle: Callable[[], HandleLike]) -> None:
        self._make_handle = make_handle
        self._handle: HandleLike | None = None
        self._thread: threading.Thread | None = None
        self._halt = threading.Event()
        self._queue: deque[SignalFrame] = deque(maxlen=_MAX_QUEUED)
        self._failed = False

    @property
    def active(self) -> bool:
        return self._handle is not None

    @property
    def failed(self) -> bool:
        return self._failed

    def start(self) -> None:
        if self._handle is not None:
            return
        self._failed = False
        self._queue.clear()
        handle = self._make_handle()
        handle.start()
        self._handle = handle
        self._halt = halt = threading.Event()
        self._thread = threading.Thread(target=self._read, args=(handle, halt), daemon=True)
        self._thread.start()

    def stop(self) -> None:
        handle, thread = self._handle, self._thread
        self._handle = self._thread = None
        self._halt.set()
        try:
            if handle is not None:
                handle.stop()
        finally:
            if thread is not None:
                thread.join(_JOIN_S)
            self._queue.clear()

    def poll(self) -> list[SignalFrame]:
        out: list[SignalFrame] = []
        while True:
            try:
                out.append(self._queue.popleft())
            except IndexError:
                return out

    def _read(self, handle: HandleLike, halt: threading.Event) -> None:
        try:
            while not halt.is_set():
                for message in handle.frames(timeout_s=_READ_SLICE_S):
                    if isinstance(message, SignalFrame):
                        self._queue.append(message)
                    elif getattr(message, "kind", None) in ("error", "security", "stopped"):
                        return
                    if halt.is_set():
                        return
        except Exception:
            return
        finally:
            if not halt.is_set():
                self._failed = True
