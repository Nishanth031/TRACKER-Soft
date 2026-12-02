"""Performance tiers and the controller that moves between them.

Why: the tracker must stay cheap on a student's laptop. The controller reads measured
cost (per-stage latency and process CPU), the battery and the user's choice, and picks
one of three tiers. Two guards stop it from flapping: a condition has to hold for a
sustained time before a change, and a change locks further changes for a minimum dwell.
Stepping up is judged on a projection of the load at the higher frame rate with a
margin, so a constant load can never trigger a step up that the next check undoes.

Pure logic: time is passed in, nothing here touches the OS.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from enum import IntEnum, StrEnum
from typing import Final


class Tier(IntEnum):
    """Ordered by cost: a higher value runs more often and may use a bigger model."""

    ECO = 0
    BALANCED = 1
    HIGH = 2

    @property
    def label(self) -> str:
        return self.name.lower()

    @classmethod
    def parse(cls, text: str) -> Tier:
        try:
            return cls[text.strip().upper()]
        except KeyError:
            raise ValueError(f"unknown tier {text!r}; use eco, balanced or high") from None


class PhoneModel(StrEnum):
    NANO = "yolox_nano"
    SMALL = "yolox_s"


@dataclass(frozen=True, slots=True)
class TierProfile:
    """What one tier runs: face/landmark rate, phone rate, model and its CPU ceiling."""

    tier: Tier
    fps: float
    phone_fps: float
    phone_model: PhoneModel
    cpu_limit_pct: float

    @property
    def phone_every(self) -> int:
        """Run the phone detector on every Nth frame."""
        return max(1, round(self.fps / self.phone_fps))

    @property
    def interval_ms(self) -> float:
        return 1000.0 / self.fps


_PROFILES: Final = {
    Tier.ECO: TierProfile(Tier.ECO, 5.0, 1.5, PhoneModel.NANO, 8.0),
    Tier.BALANCED: TierProfile(Tier.BALANCED, 12.0, 3.0, PhoneModel.NANO, 12.0),
    Tier.HIGH: TierProfile(Tier.HIGH, 30.0, 5.0, PhoneModel.SMALL, 30.0),
}
DEFAULT_TIER: Final = Tier.BALANCED
LOW_BATTERY_PERCENT: Final = 20


def profile_for(tier: Tier, small_model_available: bool = False) -> TierProfile:
    """Profile for a tier. YOLOX-S is used only in High and only when it has been fetched."""
    profile = _PROFILES[Tier(tier)]
    if profile.phone_model is PhoneModel.SMALL and not small_model_available:
        return TierProfile(
            profile.tier, profile.fps, profile.phone_fps, PhoneModel.NANO, profile.cpu_limit_pct
        )
    return profile


@dataclass(frozen=True, slots=True)
class BatteryState:
    """``on_battery`` is None when the platform cannot say; that is treated as mains power."""

    on_battery: bool | None = None
    percent: int | None = None

    def __post_init__(self) -> None:
        if self.percent is not None and not 0 <= self.percent <= 100:
            raise ValueError("percent must be within 0..100")


@dataclass(frozen=True, slots=True)
class LoadSample:
    """One measurement window: mean stage latencies in ms and process CPU in percent of a core."""

    stage_ms: Mapping[str, float]
    cpu_pct: float | None
    battery: BatteryState = BatteryState()

    def __post_init__(self) -> None:
        if any(not math.isfinite(v) or v < 0 for v in self.stage_ms.values()):
            raise ValueError("stage latencies must be finite and non-negative")
        if self.cpu_pct is not None and (not math.isfinite(self.cpu_pct) or self.cpu_pct < 0):
            raise ValueError("cpu_pct must be finite and non-negative")


@dataclass(frozen=True, slots=True)
class TierSettings:
    """Hysteresis and budget knobs; the defaults favour calm over quick."""

    down_after_s: float = 10.0
    up_after_s: float = 60.0
    min_dwell_s: float = 30.0
    over_latency_frac: float = 0.8
    headroom_latency_frac: float = 0.5
    headroom_cpu_frac: float = 0.7

    def __post_init__(self) -> None:
        if min(self.down_after_s, self.up_after_s, self.min_dwell_s) < 0:
            raise ValueError("durations must not be negative")
        if not 0 < self.headroom_latency_frac < self.over_latency_frac <= 1:
            raise ValueError("need 0 < headroom_latency_frac < over_latency_frac <= 1")
        if not 0 < self.headroom_cpu_frac < 1:
            raise ValueError("headroom_cpu_frac must be within (0, 1)")


def frame_cost_ms(sample: LoadSample, profile: TierProfile) -> float:
    """Mean processing cost per frame at this tier.

    Detector time is counted in full on every frame, which overstates it because the
    tracker skips detection most frames. The error is on the safe side.
    """
    s = sample.stage_ms
    face = s.get("detect", 0.0) + s.get("landmarks", 0.0) + s.get("pose", 0.0)
    return face + s.get("phone", 0.0) / profile.phone_every


def tier_cap(battery: BatteryState) -> Tier:
    """Highest tier the power state allows: Balanced on battery, Eco when the battery is low."""
    if battery.on_battery is not True:
        return Tier.HIGH
    if battery.percent is not None and battery.percent <= LOW_BATTERY_PERCENT:
        return Tier.ECO
    return Tier.BALANCED


class TierController:
    """Chooses the tier from load, power and the user's override."""

    def __init__(
        self,
        settings: TierSettings | None = None,
        initial: Tier = DEFAULT_TIER,
        small_model_available: bool = False,
    ) -> None:
        self._settings = settings or TierSettings()
        self._small = small_model_available
        self._tier = Tier(initial)
        self._override: Tier | None = None
        self._over_since: float | None = None
        self._under_since: float | None = None
        self._changed_at: float | None = None

    @property
    def tier(self) -> Tier:
        return self._override if self._override is not None else self._tier

    @property
    def profile(self) -> TierProfile:
        return profile_for(self.tier, self._small)

    def set_override(self, tier: Tier | None) -> None:
        """Pin a tier regardless of load or power; None hands control back to the controller."""
        self._override = None if tier is None else Tier(tier)
        self._over_since = None
        self._under_since = None

    def update(self, now: float, sample: LoadSample) -> Tier:
        """Feed one measurement taken at monotonic time ``now`` and return the tier to run."""
        if self._override is not None:
            return self._override
        cap = tier_cap(sample.battery)
        if self._is_over(sample, cap):
            self._under_since = None
            if self._over_since is None:
                self._over_since = now
            if self._ready(now, self._over_since, self._settings.down_after_s):
                self._move(Tier(max(Tier.ECO, self._tier - 1)), now)
        elif self._has_headroom(sample, cap):
            self._over_since = None
            if self._under_since is None:
                self._under_since = now
            if self._ready(now, self._under_since, self._settings.up_after_s):
                self._move(Tier(self._tier + 1), now)
        else:
            self._over_since = None
            self._under_since = None
        return self._tier

    def _ready(self, now: float, since: float, hold_s: float) -> bool:
        dwelled = self._changed_at is None or now - self._changed_at >= self._settings.min_dwell_s
        return dwelled and now - since >= hold_s

    def _move(self, tier: Tier, now: float) -> None:
        self._tier = tier
        self._changed_at = now
        self._over_since = None
        self._under_since = None

    def _is_over(self, sample: LoadSample, cap: Tier) -> bool:
        if self._tier == Tier.ECO:
            return False
        if self._tier > cap:
            return True
        profile = profile_for(self._tier, self._small)
        too_slow = (
            frame_cost_ms(sample, profile) > self._settings.over_latency_frac * profile.interval_ms
        )
        too_hot = sample.cpu_pct is not None and sample.cpu_pct > profile.cpu_limit_pct
        return too_slow or too_hot

    def _has_headroom(self, sample: LoadSample, cap: Tier) -> bool:
        if self._tier >= Tier.HIGH or self._tier + 1 > cap:
            return False
        current = profile_for(self._tier, self._small)
        nxt = profile_for(Tier(self._tier + 1), self._small)
        fits_latency = (
            frame_cost_ms(sample, nxt) < self._settings.headroom_latency_frac * nxt.interval_ms
        )
        if sample.cpu_pct is None:
            return fits_latency
        projected = sample.cpu_pct * nxt.fps / current.fps
        return fits_latency and projected < self._settings.headroom_cpu_frac * nxt.cpu_limit_pct
