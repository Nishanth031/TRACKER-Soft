"""WorkerSource turns a worker handle into frames, notices a dead reader and always releases."""

from __future__ import annotations

import time
from collections.abc import Callable

from focus_tracker.ui.source import WorkerSource
from focus_tracker.worker.protocol import WorkerStatus
from tests.ui.conftest import FakeCameraHandle, frame


def wait_for(condition: Callable[[], bool], seconds: float = 3.0) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.01)
    return condition()


def test_an_error_status_marks_the_source_failed_and_stop_releases_the_handle() -> None:
    handle = FakeCameraHandle(status=WorkerStatus(kind="error", code="worker_died"))
    source = WorkerSource(lambda: handle)
    source.start()
    assert wait_for(lambda: source.failed)
    source.stop()
    assert handle.released
    assert not source.active


def test_an_exception_in_the_reader_marks_the_source_failed() -> None:
    handle = FakeCameraHandle(raises=RuntimeError("pipe broke"))
    source = WorkerSource(lambda: handle)
    source.start()
    assert wait_for(lambda: source.failed)
    source.stop()
    assert handle.released


def test_a_normal_stop_is_not_a_failure() -> None:
    source = WorkerSource(FakeCameraHandle)
    source.start()
    assert wait_for(lambda: bool(source.poll()))
    source.stop()
    assert not source.failed


def test_frames_from_one_run_do_not_leak_into_the_next() -> None:
    source = WorkerSource(FakeCameraHandle)
    source.start()
    assert wait_for(lambda: len(source._queue) > 0)
    source.stop()
    assert source.poll() == []
    source.stop()


def test_the_queue_is_bounded_and_drops_the_oldest() -> None:
    source = WorkerSource(FakeCameraHandle)
    limit = source._queue.maxlen or 0
    for seq in range(limit + 50):
        source._queue.append(frame(0.0, True, seq))
    polled = source.poll()
    assert [f.seq for f in polled] == list(range(50, limit + 50))
