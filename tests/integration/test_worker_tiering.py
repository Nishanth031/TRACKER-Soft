"""The worker's tier key and power handling, end to end with the real models."""

from __future__ import annotations

from pathlib import Path

import pytest

from focus_tracker.core.signals import SignalFrame
from focus_tracker.platform.power import FakePower
from focus_tracker.worker import child
from focus_tracker.worker.protocol import WorkerStatus, decode

ROOT = Path(__file__).resolve().parents[2]
MODELS = ROOT / "models"
FACE_FRAME = ROOT / "tests" / "fixtures" / "face" / "face_frame.png"

needs_models = pytest.mark.skipif(
    not FACE_FRAME.is_file() or not (MODELS / "manifest.toml").is_file(),
    reason="face fixture or models not committed yet",
)


class Recorder:
    def __init__(self) -> None:
        self.sent: list[bytes] = []

    def send_bytes(self, buf: bytes, /) -> None:
        self.sent.append(buf)

    def recv_bytes(self, maxlength: int | None = None, /) -> bytes:
        raise EOFError

    def poll(self, timeout: float | None = 0.0, /) -> bool:
        return False

    def close(self) -> None:
        return None


class ExplodingPower(FakePower):
    def lower_priority(self) -> bool:
        raise OSError("denied")

    def set_efficiency_mode(self, enabled: bool) -> bool:
        raise OSError("denied")


def _run(spec: dict[str, str | int | float], power: FakePower) -> list[SignalFrame | WorkerStatus]:
    conn = Recorder()
    child.main(conn, str(MODELS), spec, 2, power=power)
    return [decode(raw) for raw in conn.sent]


def _spec(**extra: str | int | float) -> dict[str, str | int | float]:
    return {
        "kind": "synthetic",
        "image_path": str(FACE_FRAME),
        "present": 3,
        "absent": 1,
        **extra,
    }


@needs_models
def test_power_calls_run_in_the_worker_main_and_the_tier_is_reported() -> None:
    power = FakePower()
    messages = _run(_spec(tier="eco"), power)
    assert power.priority_lowered
    assert power.efficiency is not True
    statuses = [m.code for m in messages if isinstance(m, WorkerStatus)]
    assert statuses == ["ok", "tier_eco", "released"]


@needs_models
def test_a_power_failure_does_not_stop_the_worker() -> None:
    messages = _run(_spec(tier="high"), ExplodingPower())
    frames = [m for m in messages if isinstance(m, SignalFrame)]
    assert len(frames) == 7
    assert messages[-1] == WorkerStatus("stopped", "released")


@needs_models
def test_an_unknown_tier_is_a_fixed_error_and_the_camera_never_opens() -> None:
    messages = _run(_spec(tier="turbo"), FakePower())
    assert messages == [WorkerStatus("error", "pipeline_failed")]
