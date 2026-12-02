"""End to end: the real worker process runs a synthetic clip through the real models."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from focus_tracker.core.signals import SignalFrame
from focus_tracker.worker.handle import WorkerHandle
from focus_tracker.worker.protocol import WorkerStatus
from tests.security.worker_probe import run_probe_from_hostile_parent

ROOT = Path(__file__).resolve().parents[2]
PARENT_SCRIPT = ROOT / "tests" / "unit" / "worker" / "parent_script.py"
MODELS = ROOT / "models"
FACE_FRAME = ROOT / "tests" / "fixtures" / "face" / "face_frame.png"
PRESENT, ABSENT = 8, 4

needs_models = pytest.mark.skipif(
    not FACE_FRAME.is_file() or not (MODELS / "manifest.toml").is_file(),
    reason="face fixture or models not committed yet",
)

type Message = SignalFrame | WorkerStatus


def _run(models_dir: str, spec: dict[str, str | int | float]) -> list[Message]:
    handle = WorkerHandle(models_dir, spec, threads=2)
    handle.start()
    try:
        return list(handle.frames(timeout_s=120.0))
    finally:
        handle.stop()


@pytest.fixture(scope="module")
def clip() -> list[Message]:
    spec = {
        "kind": "synthetic",
        "image_path": str(FACE_FRAME),
        "present": PRESENT,
        "absent": ABSENT,
    }
    return _run(str(MODELS), spec)


@needs_models
def test_the_worker_reports_ready_first_and_a_released_stop_last(clip: list[Message]) -> None:
    assert clip[0] == WorkerStatus(kind="ready", code="ok")
    assert clip[-1] == WorkerStatus(kind="stopped", code="released")


@needs_models
def test_frames_with_a_face_are_seen_as_present(clip: list[Message]) -> None:
    frames = [m for m in clip if isinstance(m, SignalFrame)]
    assert any(f.face_present for f in frames[:PRESENT])


@needs_models
def test_blanked_frames_are_seen_as_absent(clip: list[Message]) -> None:
    frames = [m for m in clip if isinstance(m, SignalFrame)]
    absent = frames[PRESENT : PRESENT + ABSENT]
    assert len(absent) == ABSENT
    assert not any(f.face_present for f in absent)


@needs_models
def test_sequence_numbers_increase_by_one(clip: list[Message]) -> None:
    seqs = [m.seq for m in clip if isinstance(m, SignalFrame)]
    assert seqs == list(range(seqs[0], seqs[0] + len(seqs)))


@needs_models
def test_no_error_or_security_status_appears(clip: list[Message]) -> None:
    kinds = {m.kind for m in clip if isinstance(m, WorkerStatus)}
    assert kinds == {"ready", "stopped"}


@needs_models
def test_a_tampered_model_stops_the_worker_before_the_camera_opens(tmp_path: Path) -> None:
    copy = tmp_path / "models"
    shutil.copytree(MODELS, copy)
    target = next(copy.glob("*.onnx"))
    data = bytearray(target.read_bytes())
    data[len(data) // 2] ^= 0xFF
    target.write_bytes(bytes(data))
    spec = {"kind": "synthetic", "image_path": str(FACE_FRAME)}
    messages = _run(str(copy), spec)
    statuses = [(m.kind, m.code) for m in messages if isinstance(m, WorkerStatus)]
    assert ("error", "model_integrity") in statuses
    assert not any(isinstance(m, SignalFrame) for m in messages)
    assert ("stopped", "released") not in statuses


@needs_models
def test_an_unopenable_camera_is_reported_with_a_fixed_code() -> None:
    messages = _run(str(MODELS), {"kind": "no_such_source"})
    statuses = [(m.kind, m.code) for m in messages if isinstance(m, WorkerStatus)]
    assert ("error", "camera_open_failed") in statuses


@needs_models
def test_a_worker_launched_from_a_parent_full_of_banned_imports_inherits_none_of_them() -> None:
    spec = {"kind": "synthetic", "image_path": str(FACE_FRAME)}
    result = run_probe_from_hostile_parent("network", str(MODELS), spec)
    assert result.parent_forbidden_loaded != []
    assert result.parent_loaded_pathlib
    assert result.run.statuses[-1] == ("stopped", "released")
    assert result.run.probe["forbidden_loaded"] == []
    assert not result.run.probe["pathlib_loaded"]
    assert result.run.probe["attempts"] == 0


def _process_alive(pid: int) -> bool:
    if sys.platform == "win32":
        import ctypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
        kernel32.OpenProcess.restype = ctypes.c_void_p
        handle = kernel32.OpenProcess(0x00100000, 0, pid)
        if not handle:
            return False
        try:
            return bool(kernel32.WaitForSingleObject(ctypes.c_void_p(handle), 0) == 0x102)
        finally:
            kernel32.CloseHandle(ctypes.c_void_p(handle))
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def test_a_hard_killed_parent_does_not_leave_the_worker_holding_the_camera(
    tmp_path: Path,
) -> None:
    marker = tmp_path / "camera_released"
    parent = subprocess.Popen(  # noqa: S603 - fixed interpreter and script, no shell
        [sys.executable, str(PARENT_SCRIPT), str(marker)],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )
    assert parent.stdout is not None
    try:
        worker_pid = int(parent.stdout.readline())
        time.sleep(0.5)
        assert _process_alive(worker_pid)
        assert not marker.exists()
        parent.kill()
        parent.wait(timeout=5)
        deadline = time.monotonic() + 5.0
        while _process_alive(worker_pid) and time.monotonic() < deadline:
            time.sleep(0.05)
        assert not _process_alive(worker_pid)
        assert marker.read_text(encoding="utf-8") == "released"
    finally:
        parent.kill()
        parent.wait()
        parent.stdout.close()
