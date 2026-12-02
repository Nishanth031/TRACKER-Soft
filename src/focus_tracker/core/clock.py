"""Injected time sources.

The core never reads the system clock directly. Durations come from a monotonic
``Clock`` and quiet hours from a separate ``WallClock``, so tests and replay can
drive both deterministically with ``FakeClock``.
"""

from __future__ import annotations

import datetime
import math
import time
from typing import Protocol


class Clock(Protocol):
    def now(self) -> float:
        """Monotonic seconds; only differences are meaningful."""
        ...


class WallClock(Protocol):
    def local_time(self) -> datetime.time:
        """Local time of day, used only to decide quiet hours."""
        ...


class MonotonicClock:
    """Real monotonic clock."""

    def now(self) -> float:
        return time.monotonic()


class SystemWallClock:
    """Real local time of day."""

    def local_time(self) -> datetime.time:
        return datetime.datetime.now().time()


class FakeClock:
    """Manually advanced clock implementing both protocols.

    Lives in the package rather than under ``tests`` so that offline replay can
    reuse it.
    """

    def __init__(self, start: float = 0.0, wall: datetime.time = datetime.time(10, 0)) -> None:
        self._now = start
        self._wall = wall

    def now(self) -> float:
        return self._now

    def local_time(self) -> datetime.time:
        return self._wall

    def advance(self, seconds: float) -> None:
        """Move monotonic time forward; going backwards would hide ordering bugs."""
        if not math.isfinite(seconds) or seconds < 0:
            raise ValueError(f"advance: seconds must be finite and >= 0, got {seconds!r}")
        self._now += seconds

    def set_wall(self, t: datetime.time) -> None:
        self._wall = t
