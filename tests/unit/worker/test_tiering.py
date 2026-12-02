"""Worker-side tiering: spec parsing, pacing, the once-a-second feed and power calls."""

from __future__ import annotations

import logging
import subprocess
import sys
from dataclasses import replace

import pytest

from focus_tracker.core.signals import SignalFrame, StageTiming
from focus_tracker.core.tiers import Tier, TierController, TierProfile
from focus_tracker.platform.power import FakePower
from focus_tracker.worker import child, tiering
from focus_tracker.worker.protocol import STATUS_CODES, WorkerStatus

from .fakes import StubPipeline, StubSource, make_signal
from .test_serve import RecordingChannel


class Clock:
    def __init__(self) -> None:
        self.now = 100.0
        self.slept: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


def _signal(**ms: float) -> SignalFrame:
    timings = tuple(StageTiming(stage, value) for stage, value in ms.items())
    return replace(make_signal(0), timings=timings)


def _governor(
    pinned: Tier | None = None, power: FakePower | None = None
) -> tuple[tiering.TierGovernor, Clock, list[TierProfile]]:
    clock = Clock()
    applied: list[TierProfile] = []
    controller = TierController()
    controller.set_override(pinned)
    gov = tiering.TierGovernor(
        controller, power or FakePower(), applied.append, clock=clock, sleep=clock.sleep
    )
    return gov, clock, applied


@pytest.mark.parametrize(
    ("spec", "expected"),
    [
        ({}, None),
        ({"tier": "auto"}, None),
        ({"tier": "eco"}, Tier.ECO),
        ({"tier": " Balanced "}, Tier.BALANCED),
        ({"tier": "HIGH"}, Tier.HIGH),
    ],
)
def test_the_tier_key_defaults_to_auto_and_accepts_the_three_tiers(
    spec: dict[str, str], expected: Tier | None
) -> None:
    assert tiering.parse_tier(spec) is expected


@pytest.mark.parametrize("bad", ["turbo", "", 3])
def test_a_bad_tier_value_is_rejected(bad: str | int) -> None:
    with pytest.raises(ValueError):
        tiering.parse_tier({"tier": bad})


def test_a_pinned_tier_is_applied_at_once_and_ignores_load() -> None:
    gov, clock, applied = _governor(Tier.HIGH)
    assert [p.tier for p in applied] == [Tier.HIGH]
    for _ in range(40):
        clock.now += 1.0
        assert not gov.observe(_signal(detect=900.0, landmarks=900.0))
    assert gov.tier is Tier.HIGH


def test_auto_starts_balanced_and_steps_down_under_sustained_load() -> None:
    gov, clock, applied = _governor(None)
    assert gov.tier is Tier.BALANCED
    changes = 0
    for _ in range(15):
        clock.now += 1.0
        changes += gov.observe(_signal(detect=200.0, landmarks=200.0))
    assert changes == 1
    assert gov.tier is Tier.ECO
    assert applied[-1].tier is Tier.ECO


def test_pacing_sleeps_the_remainder_of_the_frame_budget() -> None:
    gov, clock, _ = _governor(Tier.BALANCED)
    start = clock.now
    clock.now += 0.03
    gov.pace()
    assert clock.slept == [pytest.approx(1 / 12 - 0.03)]
    assert clock.now == pytest.approx(start + 1 / 12)


def test_pacing_does_not_sleep_when_a_frame_ran_late() -> None:
    gov, clock, _ = _governor(Tier.HIGH)
    clock.now += 0.5
    gov.pace()
    assert clock.slept == []
    clock.now += 0.01
    gov.pace()
    assert clock.slept == [pytest.approx(1 / 30 - 0.01)]


def test_pacing_follows_the_pinned_tier_rate() -> None:
    gov, clock, _ = _governor(Tier.ECO)
    for _ in range(5):
        gov.pace()
    assert clock.now == pytest.approx(101.0)


def test_the_phone_cadence_comes_from_the_profile() -> None:
    _, _, balanced = _governor(Tier.BALANCED)
    _, _, eco = _governor(Tier.ECO)
    assert balanced[0].phone_every == 4
    assert eco[0].phone_every == 3


def test_a_power_probe_that_raises_or_refuses_is_logged_with_fixed_text(
    caplog: pytest.LogCaptureFixture,
) -> None:
    class Hostile(FakePower):
        def lower_priority(self) -> bool:
            raise OSError("C:/secret/path")

    with caplog.at_level(logging.WARNING):
        tiering.lower_footprint(Hostile(supported=False))
    text = " ".join(r.getMessage() for r in caplog.records)
    assert "secret" not in text
    assert "priority call failed" in text


def test_the_worker_lowers_priority_but_does_not_request_efficiency_mode() -> None:
    power = FakePower()
    tiering.lower_footprint(power)
    assert power.priority_lowered
    assert power.efficiency is not True


def test_serve_reports_the_tier_and_paces_every_frame() -> None:
    gov, clock, _ = _governor(Tier.ECO)
    conn, source = RecordingChannel(), StubSource(3, 0.0, "")
    child.serve(conn, source, StubPipeline(-1), governor=gov)
    codes = [m.code for m in conn.messages() if isinstance(m, WorkerStatus)]
    assert codes == ["ok", "tier_eco", "released"]
    assert clock.now == pytest.approx(100.0 + 3 / 5)


def test_serve_reports_a_tier_change_once() -> None:
    gov, clock, _ = _governor(None)
    conn, source = RecordingChannel(), StubSource(0, 0.0, "")

    class Heavy(StubPipeline):
        def process(self, frame: int) -> SignalFrame:
            clock.now += 1.0
            if frame > 20:
                raise RuntimeError("enough")
            return _signal(detect=300.0, landmarks=300.0)

    child.serve(conn, source, Heavy(-1), governor=gov)
    codes = [m.code for m in conn.messages() if isinstance(m, WorkerStatus)]
    assert codes[:3] == ["ok", "tier_balanced", "tier_eco"]
    assert codes.count("tier_eco") == 1


def test_every_tier_has_a_status_code() -> None:
    assert {f"tier_{t.label}" for t in Tier} <= STATUS_CODES
    for tier in Tier:
        WorkerStatus("ready", tiering.tier_code(tier))


def test_the_ui_process_never_imports_the_power_module() -> None:
    probe = (
        "import sys\n"
        "import focus_tracker.worker.handle, focus_tracker.worker.protocol\n"
        "assert 'focus_tracker.platform.power' not in sys.modules\n"
        "assert 'focus_tracker.worker.tiering' not in sys.modules\n"
    )
    done = subprocess.run(  # noqa: S603 - fixed interpreter and code string, no shell
        [sys.executable, "-I", "-c", probe], capture_output=True, check=False
    )
    assert done.returncode == 0, done.stderr.decode()[-300:]
