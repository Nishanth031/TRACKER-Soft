"""Tier profiles and controller behaviour, stated as specifications."""

from __future__ import annotations

import pytest

from focus_tracker.core.tiers import (
    DEFAULT_TIER,
    BatteryState,
    LoadSample,
    PhoneModel,
    Tier,
    TierController,
    TierSettings,
    profile_for,
    tier_cap,
)

FAST = TierSettings(down_after_s=10, up_after_s=60, min_dwell_s=30)
LIGHT = LoadSample({"detect": 1.0, "landmarks": 2.0, "pose": 0.2, "phone": 6.0}, cpu_pct=1.0)
HEAVY = LoadSample({"detect": 30.0, "landmarks": 60.0, "pose": 1.0, "phone": 80.0}, cpu_pct=50.0)


def run(ctl: TierController, sample: LoadSample, start: float, stop: float) -> Tier:
    t = start
    while t <= stop:
        ctl.update(t, sample)
        t += 1.0
    return ctl.tier


def test_defaults_to_balanced() -> None:
    assert TierController().tier is DEFAULT_TIER
    assert DEFAULT_TIER is Tier.BALANCED


def test_profiles_follow_the_report_table() -> None:
    eco, bal, high = (profile_for(t, True) for t in Tier)
    assert (eco.fps, bal.fps, high.fps) == (5.0, 12.0, 30.0)
    assert eco.phone_fps < bal.phone_fps < high.phone_fps
    assert all(p.phone_every >= 1 for p in (eco, bal, high))
    rates = [p.fps / p.phone_every for p in (eco, bal, high)]
    assert rates == sorted(rates)


def test_nano_everywhere_and_small_only_in_high_when_fetched() -> None:
    assert profile_for(Tier.ECO, True).phone_model is PhoneModel.NANO
    assert profile_for(Tier.BALANCED, True).phone_model is PhoneModel.NANO
    assert profile_for(Tier.HIGH, True).phone_model is PhoneModel.SMALL
    assert profile_for(Tier.HIGH, False).phone_model is PhoneModel.NANO


def test_a_short_spike_does_not_change_the_tier() -> None:
    ctl = TierController(FAST)
    run(ctl, HEAVY, 0, 5)
    run(ctl, LIGHT, 6, 40)
    assert ctl.tier is Tier.BALANCED


def test_sustained_overload_steps_down_after_the_hold_time() -> None:
    ctl = TierController(FAST)
    assert run(ctl, HEAVY, 0, 8) is Tier.BALANCED
    assert run(ctl, HEAVY, 9, 12) is Tier.ECO


def test_sustained_headroom_steps_up_only_after_a_minute() -> None:
    ctl = TierController(FAST)
    assert run(ctl, LIGHT, 0, 59) is Tier.BALANCED
    assert run(ctl, LIGHT, 60, 61) is Tier.HIGH


def test_minimum_dwell_blocks_a_second_change() -> None:
    ctl = TierController(TierSettings(down_after_s=1, up_after_s=1, min_dwell_s=30), Tier.HIGH)
    run(ctl, HEAVY, 0, 3)
    assert ctl.tier is Tier.BALANCED
    run(ctl, HEAVY, 4, 20)
    assert ctl.tier is Tier.BALANCED
    run(ctl, HEAVY, 21, 40)
    assert ctl.tier is Tier.ECO


def test_cpu_over_the_ceiling_counts_as_overload_even_when_latency_is_fine() -> None:
    hot = LoadSample(LIGHT.stage_ms, cpu_pct=40.0)
    assert run(TierController(FAST), hot, 0, 12) is Tier.ECO


def test_battery_caps_the_tier() -> None:
    assert tier_cap(BatteryState(on_battery=False)) is Tier.HIGH
    assert tier_cap(BatteryState(None, None)) is Tier.HIGH
    assert tier_cap(BatteryState(True, 80)) is Tier.BALANCED
    assert tier_cap(BatteryState(True, 15)) is Tier.ECO


def test_unplugging_pushes_a_high_tier_down_and_battery_blocks_stepping_up() -> None:
    ctl = TierController(FAST, Tier.HIGH)
    on_battery = LoadSample(LIGHT.stage_ms, 1.0, BatteryState(True, 80))
    assert run(ctl, on_battery, 0, 12) is Tier.BALANCED
    assert run(ctl, on_battery, 13, 400) is Tier.BALANCED


def test_override_wins_immediately_over_load_and_battery() -> None:
    ctl = TierController(FAST)
    ctl.set_override(Tier.HIGH)
    low = LoadSample(HEAVY.stage_ms, 90.0, BatteryState(True, 5))
    assert ctl.update(0.0, low) is Tier.HIGH
    assert run(ctl, low, 1, 500) is Tier.HIGH


def test_clearing_the_override_resumes_from_the_last_automatic_tier() -> None:
    ctl = TierController(FAST)
    ctl.set_override(Tier.ECO)
    assert ctl.tier is Tier.ECO
    ctl.set_override(None)
    assert ctl.tier is Tier.BALANCED


def test_missing_cpu_reading_falls_back_to_latency_alone() -> None:
    blind = LoadSample(LIGHT.stage_ms, cpu_pct=None)
    assert run(TierController(FAST), blind, 0, 61) is Tier.HIGH


@pytest.mark.parametrize(
    "kwargs",
    [
        {"min_dwell_s": -1.0},
        {"headroom_latency_frac": 0.9},
        {"headroom_cpu_frac": 1.0},
    ],
)
def test_settings_reject_nonsense(kwargs: dict[str, float]) -> None:
    with pytest.raises(ValueError):
        TierSettings(**kwargs)


def test_samples_reject_non_finite_numbers() -> None:
    with pytest.raises(ValueError):
        LoadSample({"phone": float("nan")}, None)
    with pytest.raises(ValueError):
        LoadSample({}, -1.0)


def test_tier_names_parse_case_insensitively() -> None:
    assert Tier.parse(" High ") is Tier.HIGH
    with pytest.raises(ValueError):
        Tier.parse("turbo")
