"""Specification of the injected clocks."""

from __future__ import annotations

import datetime
import math

import pytest

from focus_tracker.core.clock import FakeClock, MonotonicClock, SystemWallClock


def test_fake_clock_starts_where_told_and_advances() -> None:
    clock = FakeClock(start=5.0)
    clock.advance(2.5)
    assert clock.now() == 7.5


def test_fake_clock_rejects_negative_advance() -> None:
    with pytest.raises(ValueError, match="advance"):
        FakeClock().advance(-0.1)


def test_fake_clock_rejects_non_finite_advance() -> None:
    with pytest.raises(ValueError, match="advance"):
        FakeClock().advance(math.nan)


def test_fake_clock_wall_time_is_settable() -> None:
    clock = FakeClock()
    assert clock.local_time() == datetime.time(10, 0)
    clock.set_wall(datetime.time(23, 30))
    assert clock.local_time() == datetime.time(23, 30)


def test_real_clocks_return_plausible_values() -> None:
    mono = MonotonicClock()
    assert mono.now() <= mono.now()
    assert isinstance(SystemWallClock().local_time(), datetime.time)
