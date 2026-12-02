"""Specification of the timing primitives."""

from __future__ import annotations

import pytest

from focus_tracker.core.debounce import Cooldown, EdgeDetector, HoldDebouncer, KOfNSampler


def test_debouncer_turns_on_only_after_the_hold() -> None:
    d = HoldDebouncer(on_after_s=2.0, off_after_s=1.0)
    assert d.update(True, 0.0) is False
    assert d.update(True, 1.9) is False
    assert d.update(True, 2.0) is True


def test_debouncer_turns_off_only_after_the_clear_time() -> None:
    d = HoldDebouncer(0.0, 3.0)
    assert d.update(True, 0.0) is True
    assert d.update(False, 1.0) is True
    assert d.update(False, 3.9) is True
    assert d.update(False, 4.0) is False


def test_flicker_shorter_than_the_hold_never_turns_on() -> None:
    d = HoldDebouncer(2.0, 1.0)
    for start in (0.0, 3.0, 6.0):
        assert d.update(True, start) is False
        assert d.update(True, start + 1.5) is False
        assert d.update(False, start + 1.6) is False


def test_flicker_shorter_than_clear_keeps_the_output_on() -> None:
    d = HoldDebouncer(0.0, 2.0)
    d.update(True, 0.0)
    assert d.update(False, 1.0) is True
    assert d.update(True, 2.0) is True
    assert d.update(False, 3.0) is True
    assert d.update(False, 4.9) is True


def test_held_for_counts_continuous_true_and_resets_on_false() -> None:
    d = HoldDebouncer(10.0, 10.0)
    assert d.held_for(0.0) == 0.0
    d.update(True, 1.0)
    d.update(True, 3.0)
    assert d.held_for(4.0) == 3.0
    d.update(False, 5.0)
    assert d.held_for(6.0) == 0.0


def test_reset_returns_to_the_initial_off_state() -> None:
    d = HoldDebouncer(0.0, 5.0)
    d.update(True, 0.0)
    d.reset()
    assert d.held_for(1.0) == 0.0
    assert d.update(False, 1.0) is False


@pytest.mark.parametrize("bad", [-1.0, float("nan"), float("inf")])
def test_debouncer_rejects_invalid_durations(bad: float) -> None:
    with pytest.raises(ValueError, match="on_after_s"):
        HoldDebouncer(bad, 1.0)
    with pytest.raises(ValueError, match="off_after_s"):
        HoldDebouncer(1.0, bad)


def test_k_of_n_turns_on_at_the_kth_hit() -> None:
    s = KOfNSampler(2, 3)
    assert [s.add(h) for h in (True, False, True)] == [False, False, True]
    assert s.hits() == 2


def test_k_of_n_window_slides_so_old_hits_drop_out() -> None:
    s = KOfNSampler(2, 3)
    assert [s.add(h) for h in (True, False, False, True)] == [False, False, False, False]
    assert s.hits() == 1
    assert s.add(True) is True


def test_k_of_n_reset_clears_the_window() -> None:
    s = KOfNSampler(1, 2)
    s.add(True)
    s.reset()
    assert s.hits() == 0


@pytest.mark.parametrize(("k", "n"), [(0, 3), (4, 3), (1, 33)])
def test_k_of_n_rejects_invalid_sizes(k: int, n: int) -> None:
    with pytest.raises(ValueError, match="k="):
        KOfNSampler(k, n)


def test_cooldown_is_ready_until_first_fired() -> None:
    assert Cooldown(10.0).ready(0.0) is True


def test_cooldown_is_not_ready_until_elapsed_and_ready_exactly_at_boundary() -> None:
    c = Cooldown(10.0)
    c.fire(5.0)
    assert c.ready(14.9) is False
    assert c.ready(15.0) is True


def test_cooldown_reset_makes_it_ready() -> None:
    c = Cooldown(10.0)
    c.fire(0.0)
    c.reset()
    assert c.ready(1.0) is True


def test_cooldown_rejects_negative_seconds() -> None:
    with pytest.raises(ValueError, match="seconds"):
        Cooldown(-1.0)


def test_edge_detector_reports_rise_and_fall_once() -> None:
    e = EdgeDetector()
    assert [e.update(v) for v in (False, True, True, False, False, True)] == [
        None,
        "rise",
        None,
        "fall",
        None,
        "rise",
    ]


def test_edge_detector_reset_forgets_the_level() -> None:
    e = EdgeDetector()
    e.update(True)
    e.reset()
    assert e.update(False) is None
