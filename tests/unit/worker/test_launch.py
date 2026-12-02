"""How the worker is launched, and what a misbehaving child can and cannot do to the parent."""

from __future__ import annotations

import importlib
import subprocess
import sys
import time
from pathlib import Path

import pytest

from focus_tracker.worker import child, handle
from focus_tracker.worker.handle import WORKER_COMMAND, WorkerHandle
from focus_tracker.worker.protocol import WorkerStatus

from . import fakes


def _spawned(mode: str, **spec: str | int | float) -> WorkerHandle:
    return WorkerHandle("models", {"mode": mode, **spec}, threads=1, target=fakes.command())


def test_the_default_command_is_an_isolated_interpreter_running_the_worker_module() -> None:
    assert (sys.executable, "-I", "-B", "-m", "focus_tracker.worker") == WORKER_COMMAND


def test_the_frozen_command_is_the_executable_with_the_worker_flag(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    importlib.reload(handle)
    try:
        assert (sys.executable, "--worker") == handle.WORKER_COMMAND
    finally:
        monkeypatch.undo()
        importlib.reload(handle)


def test_launch_uses_an_argument_list_without_a_shell_and_silences_stderr(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, object] = {}
    real_popen = subprocess.Popen

    def spy(argv: list[str], **kwargs: object) -> subprocess.Popen[bytes]:
        seen.update(argv=argv, **kwargs)
        return real_popen(argv, **kwargs)  # type: ignore[call-overload,no-any-return]

    monkeypatch.setattr(handle.subprocess, "Popen", spy)
    worker = _spawned("run_stub", frames=1)
    worker.start()
    worker.stop()
    assert isinstance(seen["argv"], list)
    assert seen["argv"][:3] == [*fakes.command()][:3]
    assert seen["argv"][-3] == "models"
    assert seen["argv"][-1] == "1"
    assert not seen.get("shell")
    assert seen["stderr"] is subprocess.DEVNULL
    assert seen["stdin"] is subprocess.PIPE
    assert seen["stdout"] is subprocess.PIPE


def test_print_and_raw_writes_in_the_child_cannot_corrupt_the_frame_stream() -> None:
    worker = _spawned("chatty", frames=2)
    worker.start()
    try:
        messages = list(worker.frames(timeout_s=20.0))
    finally:
        worker.stop()
    assert [m.kind for m in messages if isinstance(m, WorkerStatus)] == ["ready", "stopped"]
    assert len(messages) == 4


def test_a_base_exception_in_the_child_becomes_a_fixed_status_and_a_nonzero_exit() -> None:
    worker = _spawned("crash")
    worker.start()
    try:
        messages = list(worker.frames(timeout_s=20.0))
    finally:
        clean = worker.stop()
    statuses = [(m.kind, m.code) for m in messages if isinstance(m, WorkerStatus)]
    assert statuses[0] == ("error", "worker_crashed")
    assert "secret" not in repr(messages)
    assert clean


def test_a_parent_that_stops_reading_makes_the_child_release_the_camera_in_bounded_time(
    tmp_path: Path,
) -> None:
    marker = tmp_path / "released"
    worker = _spawned("run_stub", frames=0, delay=0.001, marker=str(marker))
    worker.start()
    started = time.monotonic()
    try:
        while worker.running and time.monotonic() - started < 15.0:
            time.sleep(0.1)
        assert not worker.running
        assert marker.read_text(encoding="utf-8") == "released"
        assert time.monotonic() - started < 10.0
    finally:
        worker.stop()


def test_closing_the_parent_end_of_stdin_makes_the_child_release_and_exit(tmp_path: Path) -> None:
    marker = tmp_path / "released"
    process, channel = handle.launch(
        fakes.command(),
        "models",
        {"mode": "run_stub", "frames": 0, "delay": 0.01, "marker": str(marker)},
        1,
    )
    try:
        assert channel.poll(20.0)
        assert process.stdin is not None
        channel.close()
        process.wait(timeout=5.0)
        assert marker.read_text(encoding="utf-8") == "released"
    finally:
        process.kill()
        process.wait()


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (["models", "{}"], "expected"),
        (["models", "[1]", "1"], "object"),
        (["models", '{"a": [1]}', "1"], "str, int or float"),
        (["models", '{"a": true}', "1"], "str, int or float"),
        (["models", '{"a": NaN}', "1"], "non-finite"),
        (["models", "{}", "-1"], "threads"),
        (["models", "{}", "1.5"], "threads"),
    ],
)
def test_the_child_refuses_malformed_arguments(argv: list[str], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        child.parse_args(argv)


def test_the_child_accepts_well_formed_arguments() -> None:
    assert child.parse_args(["models", '{"kind": "blank", "frames": 2, "x": 0.5}', "2"]) == (
        "models",
        {"kind": "blank", "frames": 2, "x": 0.5},
        2,
    )
