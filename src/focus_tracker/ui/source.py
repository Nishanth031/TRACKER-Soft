"""The UI's only view of perception: a source that yields SignalFrames.

The UI never sees a camera frame. It depends on ``FrameSource``, so tests run with
a fake and the live app plugs in ``WorkerSource``, which wraps anything with the
``WorkerHandle`` start/stop/frames shape without importing worker internals.
"""

from __future__ import annotations

import queue
import threading
from collections.abc import Callable, Iterator
from typing import Final, Protocol

from focus_tracker.core.signals import SignalFrame

_READ_SLICE_S: Final = 0.2
_JOIN_S: Final = 1.0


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
    cannot be restarted, and pause must release the camera. The reader thread is
    joined before ``stop`` is called on the handle, so the two never read the
    pipe at the same time.
    """

    def __init__(self, make_handle: Callable[[], HandleLike]) -> None:
        self._make_handle = make_handle
        self._handle: HandleLike | None = None
        self._thread: threading.Thread | None = None
        self._halt = threading.Event()
        self._queue: queue.SimpleQueue[SignalFrame] = queue.SimpleQueue()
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
        self._halt.clear()
        handle = self._make_handle()
        handle.start()
        self._handle = handle
        self._thread = threading.Thread(target=self._read, args=(handle,), daemon=True)
        self._thread.start()

    def stop(self) -> None:
        handle, thread = self._handle, self._thread
        self._handle = self._thread = None
        self._halt.set()
        if thread is not None:
            thread.join(_JOIN_S)
        if handle is not None:
            handle.stop()

    def poll(self) -> list[SignalFrame]:
        out: list[SignalFrame] = []
        while True:
            try:
                out.append(self._queue.get_nowait())
            except queue.Empty:
                return out

    def _read(self, handle: HandleLike) -> None:
        while not self._halt.is_set():
            for message in handle.frames(timeout_s=_READ_SLICE_S):
                if isinstance(message, SignalFrame):
                    self._queue.put(message)
                elif getattr(message, "kind", None) in ("error", "security", "stopped"):
                    self._failed = not self._halt.is_set()
                    return
                if self._halt.is_set():
                    return
