"""Worker lifecycle through the real spawn path, with a stub camera and pipeline in the child."""

from __future__ import annotations

import time

import pytest

from focus_tracker.core.signals import SignalFrame
from focus_tracker.worker.handle import WorkerHandle
from focus_tracker.worker.protocol import WorkerStatus

from . import fakes


def _handle(mode: str, stop_timeout_s: float = 2.0, **spec: str | int | float) -> WorkerHandle:
    return WorkerHandle(
        "models",
        {"mode": mode, **spec},
        threads=1,
        target=fakes.command(),
        stop_timeout_s=stop_timeout_s,
    )


def _collect(handle: WorkerHandle) -> list[SignalFrame | WorkerStatus]:
    return list(handle.frames(timeout_s=20.0))


def _statuses(messages: list[SignalFrame | WorkerStatus]) -> list[tuple[str, str]]:
    return [(m.kind, m.code) for m in messages if isinstance(m, WorkerStatus)]


def test_a_finite_source_yields_ready_frames_then_a_released_stop() -> None:
    handle = _handle("run_stub", frames=3)
    handle.start()
    try:
        messages = _collect(handle)
    finally:
        handle.stop()
    frames = [m for m in messages if isinstance(m, SignalFrame)]
    assert [f.seq for f in frames] == [1, 2, 3]
    assert _statuses(messages) == [("ready", "ok"), ("stopped", "released")]


def test_stop_ends_an_endless_worker_within_two_seconds_and_releases_the_camera() -> None:
    handle = _handle("run_stub", frames=0, delay=0.01)
    handle.start()
    iterator = handle.frames(timeout_s=20.0)
    assert next(iterator) == WorkerStatus(kind="ready", code="ok")
    started = time.monotonic()
    clean = handle.stop()
    assert time.monotonic() - started < 2.5
    assert clean
    assert handle.last_status == WorkerStatus(kind="stopped", code="released")
    assert not handle.running


def test_a_pipeline_crash_reports_an_error_and_still_releases_the_camera() -> None:
    handle = _handle("run_stub", frames=5, fail_at=2)
    handle.start()
    try:
        messages = _collect(handle)
    finally:
        handle.stop()
    assert _statuses(messages) == [
        ("ready", "ok"),
        ("error", "pipeline_failed"),
        ("stopped", "released"),
    ]
    assert [m.seq for m in messages if isinstance(m, SignalFrame)] == [1]


def test_a_child_that_dies_without_a_word_becomes_a_worker_died_error() -> None:
    handle = _handle("die_hard")
    handle.start()
    try:
        messages = _collect(handle)
    finally:
        handle.stop()
    assert _statuses(messages) == [("ready", "ok"), ("error", "worker_died")]


def test_a_worker_that_ignores_stop_is_terminated() -> None:
    handle = _handle("ignore_stop", stop_timeout_s=0.3)
    handle.start()
    assert next(handle.frames(timeout_s=20.0)) == WorkerStatus(kind="ready", code="ok")
    assert handle.stop() is False
    assert not handle.running


def test_an_oversize_message_marks_the_worker_failed_and_ends_it() -> None:
    handle = _handle("send_oversize")
    handle.start()
    try:
        messages = _collect(handle)
    finally:
        handle.stop()
    assert _statuses(messages) == [("error", "message_too_large")]
    assert list(handle.frames(timeout_s=0.1)) == []


def test_an_invalid_message_marks_the_worker_failed_and_ends_it() -> None:
    handle = _handle("send_garbage")
    handle.start()
    try:
        messages = _collect(handle)
    finally:
        handle.stop()
    assert _statuses(messages) == [("error", "message_invalid")]


def test_a_network_attempt_in_the_child_is_reported_as_a_security_status() -> None:
    handle = _handle("dial_out")
    handle.start()
    try:
        messages = _collect(handle)
    finally:
        handle.stop()
    assert ("security", "network_attempt") in _statuses(messages)


def test_frames_gives_up_quietly_when_nothing_arrives() -> None:
    handle = _handle("ignore_stop", stop_timeout_s=0.3)
    handle.start()
    try:
        iterator = handle.frames(timeout_s=0.3)
        assert next(iterator) == WorkerStatus(kind="ready", code="ok")
        assert list(iterator) == []
    finally:
        handle.stop()


def test_stop_before_start_and_twice_is_harmless() -> None:
    handle = _handle("run_stub", frames=1)
    assert handle.stop() is True
    handle.start()
    handle.stop()
    assert handle.stop() is True


def test_starting_twice_is_refused() -> None:
    handle = _handle("run_stub", frames=1)
    handle.start()
    try:
        with pytest.raises(RuntimeError, match="already"):
            handle.start()
    finally:
        handle.stop()


def test_non_primitive_process_arguments_are_refused_before_spawning() -> None:
    bad_spec: dict[str, object] = {"callback": print}
    handle = WorkerHandle("models", bad_spec, target=fakes.command())  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="callback"):
        handle.start()
    assert not handle.running


def test_a_non_int_thread_count_is_refused() -> None:
    handle = WorkerHandle("models", {}, threads=True, target=fakes.command())
    with pytest.raises(TypeError, match="threads"):
        handle.start()


def test_string_subclasses_are_not_accepted_as_primitives() -> None:
    class Sneaky(str):
        pass

    for handle in (
        WorkerHandle(Sneaky("models"), {}, target=fakes.command()),
        WorkerHandle("models", {Sneaky("k"): 1}, target=fakes.command()),
        WorkerHandle("models", {"k": Sneaky("v")}, target=fakes.command()),
    ):
        with pytest.raises(TypeError):
            handle.start()
        assert not handle.running
