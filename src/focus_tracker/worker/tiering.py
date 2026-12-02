"""Adaptive pacing inside the worker: measure, ask the controller, sleep.

Why here: only the worker process knows the true per-stage cost and its own CPU use,
and only it may call the power APIs. The UI sees the result as a fixed status code.
Everything takes injected clocks so pacing and the once-a-second feed are testable
without sleeping.
"""

from __future__ import annotations

import logging
import os
import time
from collections.abc import Callable, Mapping
from typing import Final

from focus_tracker.core.signals import SignalFrame
from focus_tracker.core.tiers import (
    DEFAULT_TIER,
    LoadSample,
    PhoneModel,
    Tier,
    TierController,
    TierProfile,
)
from focus_tracker.platform.power import CpuMeter, PowerProbe

FEED_INTERVAL_S: Final = 1.0
TIER_KEY: Final = "tier"
AUTO: Final = "auto"

log = logging.getLogger(__name__)


def parse_tier(spec: Mapping[str, str | int | float]) -> Tier | None:
    """The pinned tier from a source spec, or None for ``auto`` (the default)."""
    raw = spec.get(TIER_KEY, AUTO)
    if not isinstance(raw, str):
        raise ValueError("source spec 'tier' must be a string")
    text = raw.strip().lower()
    return None if text == AUTO else Tier.parse(text)


def tier_code(tier: Tier) -> str:
    return f"tier_{tier.label}"


def small_model_fetched(models_dir: str) -> bool:
    """YOLOX-S is optional and git-ignored; it counts as available when its file exists."""
    from focus_tracker.vision.models import read_manifest

    spec = read_manifest(models_dir).get(PhoneModel.SMALL.value)
    return spec is not None and os.path.isfile(os.path.join(models_dir, spec.file))


def lower_footprint(power: PowerProbe) -> None:
    """Below-normal priority; a refusal is logged and ignored.

    Efficiency mode (EcoQoS) is not requested: on the i7-12650HX it raised the worker's
    CPU time about fourfold for the same frames (ADR 0007), and energy was not measured.
    Fixed strings only: an OS error message could carry a path or user name.
    """
    for action, name in ((power.lower_priority, "priority"),):
        try:
            done = action()
        except Exception:
            log.warning("power: %s call failed", name)
        else:
            if not done:
                log.warning("power: %s not applied", name)


class TierGovernor:
    """Feeds the controller about once a second and paces frames to its profile."""

    def __init__(
        self,
        controller: TierController,
        power: PowerProbe,
        apply: Callable[[TierProfile], None],
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._controller = controller
        self._power = power
        self._apply = apply
        self._clock = clock
        self._sleep = sleep
        self._meter = CpuMeter(power, clock)
        self._window_start = clock()
        self._deadline = self._window_start
        self._sums: dict[str, float] = {}
        self._counts: dict[str, int] = {}
        self._profile = controller.profile
        apply(self._profile)

    @property
    def tier(self) -> Tier:
        return self._profile.tier

    @property
    def status_code(self) -> str:
        return tier_code(self._profile.tier)

    def observe(self, signal: SignalFrame) -> bool:
        """Record one frame's timings; True when the tier changed and was applied."""
        for timing in signal.timings:
            self._sums[timing.stage] = self._sums.get(timing.stage, 0.0) + timing.ms
            self._counts[timing.stage] = self._counts.get(timing.stage, 0) + 1
        now = self._clock()
        if now - self._window_start < FEED_INTERVAL_S:
            return False
        sample = LoadSample(
            {stage: self._sums[stage] / self._counts[stage] for stage in self._sums},
            self._meter.sample(),
            self._power.battery(),
        )
        self._sums, self._counts, self._window_start = {}, {}, now
        self._controller.update(now, sample)
        profile = self._controller.profile
        if profile == self._profile:
            return False
        self._profile = profile
        self._apply(profile)
        return True

    def pace(self) -> None:
        """Sleep out the rest of the frame budget; a late frame resets the schedule."""
        self._deadline += 1.0 / self._profile.fps
        remaining = self._deadline - self._clock()
        if remaining > 0:
            self._sleep(remaining)
        else:
            self._deadline = self._clock()


def make_governor(
    pinned: Tier | None,
    small_model_available: bool,
    power: PowerProbe,
    apply: Callable[[TierProfile], None],
) -> TierGovernor:
    controller = TierController(initial=DEFAULT_TIER, small_model_available=small_model_available)
    controller.set_override(pinned)
    return TierGovernor(controller, power, apply)
