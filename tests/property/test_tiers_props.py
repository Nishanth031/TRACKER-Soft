"""Invariants of the tier controller under arbitrary load."""

from __future__ import annotations

import itertools

from hypothesis import given
from hypothesis import strategies as st

from focus_tracker.core.tiers import BatteryState, LoadSample, Tier, TierController, TierSettings

ms = st.floats(0.0, 500.0, allow_nan=False)
cpu = st.one_of(st.none(), st.floats(0.0, 400.0, allow_nan=False))
batteries = st.builds(
    BatteryState,
    st.one_of(st.none(), st.booleans()),
    st.one_of(st.none(), st.integers(0, 100)),
)
samples = st.builds(
    LoadSample,
    st.fixed_dictionaries({"detect": ms, "landmarks": ms, "pose": ms, "phone": ms}),
    cpu,
    batteries,
)
tiers = st.sampled_from(list(Tier))
settings_ = st.builds(
    TierSettings,
    down_after_s=st.floats(0, 30),
    up_after_s=st.floats(0, 120),
    min_dwell_s=st.floats(0, 60),
)


@given(sample=samples, initial=tiers, cfg=settings_)
def test_constant_load_settles_and_never_oscillates(
    sample: LoadSample, initial: Tier, cfg: TierSettings
) -> None:
    ctl = TierController(cfg, initial)
    seen = [ctl.update(float(second), sample) for second in range(1500)]
    changes = [(a, b) for a, b in itertools.pairwise(seen) if a != b]
    directions = {b > a for a, b in changes}
    assert len(directions) <= 1, f"changed in both directions: {changes}"
    assert len(set(seen[-400:])) == 1


@given(
    sequence=st.lists(st.tuples(st.floats(0.1, 20.0), samples), min_size=1, max_size=200),
    override=tiers,
    initial=tiers,
)
def test_override_always_wins(
    sequence: list[tuple[float, LoadSample]], override: Tier, initial: Tier
) -> None:
    ctl = TierController(initial=initial)
    ctl.set_override(override)
    now = 0.0
    for gap, sample in sequence:
        now += gap
        assert ctl.update(now, sample) is override
        assert ctl.tier is override


@given(
    sequence=st.lists(st.tuples(st.floats(0.1, 100.0), samples), min_size=1, max_size=200),
    initial=tiers,
)
def test_only_valid_tiers_and_single_steps(
    sequence: list[tuple[float, LoadSample]], initial: Tier
) -> None:
    ctl = TierController(initial=initial)
    now = 0.0
    previous = initial
    for gap, sample in sequence:
        now += gap
        tier = ctl.update(now, sample)
        assert tier in tuple(Tier)
        assert abs(tier - previous) <= 1
        previous = tier
