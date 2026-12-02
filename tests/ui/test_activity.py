"""Activity sampling: categories only, throttled, and a failing watcher never raises."""

from __future__ import annotations

from collections.abc import Sequence

from focus_tracker.core.clock import FakeClock
from focus_tracker.core.config import default_config
from focus_tracker.core.signals import AppCategory
from focus_tracker.platform.errors import PlatformUnavailableError
from focus_tracker.platform.fakes import FakeIdleWatcher, FakeWindowWatcher
from focus_tracker.platform.interfaces import WindowObservation, WindowWatcher
from focus_tracker.platform.unavailable import UnavailableIdleWatcher
from focus_tracker.ui import text
from focus_tracker.ui.activity import ActivityMonitor
from focus_tracker.ui.screens import SettingsValues, Tier
from focus_tracker.ui.settings_apply import WORKER_TIER, apply_thresholds, from_stored, to_stored


class CountingWatcher:
    def __init__(self) -> None:
        self.calls = 0

    def observe(self) -> WindowObservation:
        self.calls += 1
        return WindowObservation(AppCategory.DISTRACTING, "SECRET TITLE")


class ExplodingWatcher:
    def observe(self) -> WindowObservation:
        raise OSError("boom")


def build(
    watcher: WindowWatcher,
    idle: FakeIdleWatcher | UnavailableIdleWatcher | None = None,
) -> tuple[ActivityMonitor, FakeClock, list[str]]:
    clock = FakeClock()
    notices: list[str] = []
    monitor = ActivityMonitor(
        clock,
        lambda apps: watcher,
        idle or FakeIdleWatcher([4.0]),
        ("discord",),
        notices.append,
    )
    return monitor, clock, notices


def test_a_sample_carries_the_category_and_idle_time_only() -> None:
    monitor, clock, _ = build(FakeWindowWatcher([AppCategory.DISTRACTING]))
    clock.advance(5.0)
    sample = monitor()
    assert (sample.t_mono, sample.category, sample.idle_s) == (5.0, AppCategory.DISTRACTING, 4.0)
    assert "SECRET" not in repr(sample)


def test_the_watchers_are_read_about_once_a_second() -> None:
    watcher = CountingWatcher()
    monitor, clock, _ = build(watcher)
    for _ in range(40):
        clock.advance(0.1)
        monitor()
    assert watcher.calls == 4


def test_samples_between_reads_are_restamped_with_the_current_time() -> None:
    monitor, clock, _ = build(CountingWatcher())
    first = monitor()
    clock.advance(0.3)
    assert monitor().t_mono == first.t_mono + 0.3


def test_a_failing_window_watcher_gives_unavailable_and_one_notice() -> None:
    monitor, clock, notices = build(ExplodingWatcher())
    for _ in range(5):
        clock.advance(1.0)
        assert monitor().category is AppCategory.UNAVAILABLE
    assert notices == [text.APP_TRACKING_UNAVAILABLE]


def test_a_failing_idle_watcher_keeps_the_category() -> None:
    monitor, _, notices = build(
        FakeWindowWatcher([AppCategory.DISTRACTING]),
        UnavailableIdleWatcher("no idle"),
    )
    sample = monitor()
    assert (sample.category, sample.idle_s) == (AppCategory.DISTRACTING, 0.0)
    assert len(notices) == 1


def test_a_factory_that_raises_is_reported_and_does_not_crash() -> None:
    notices: list[str] = []

    def factory(apps: Sequence[str]) -> WindowWatcher:
        raise PlatformUnavailableError("nope")

    monitor = ActivityMonitor(FakeClock(), factory, FakeIdleWatcher([0.0]), (), notices.append)
    assert monitor().category is AppCategory.UNAVAILABLE
    assert notices == [text.APP_TRACKING_UNAVAILABLE]


def test_changing_the_apps_rebuilds_the_watcher_with_the_new_list() -> None:
    seen: list[tuple[str, ...]] = []

    def factory(apps: Sequence[str]) -> WindowWatcher:
        seen.append(tuple(apps))
        return FakeWindowWatcher([AppCategory.UNKNOWN])

    monitor = ActivityMonitor(FakeClock(), factory, FakeIdleWatcher([0.0]), ("a",), print)
    monitor.set_apps(["a", "b"])
    assert seen == [("a",), ("a", "b")]


def test_settings_map_onto_config_and_the_worker_tier() -> None:
    values = SettingsValues(
        ("discord",),
        {"absent_s": 11, "looking_away_s": 12, "looking_down_s": 13, "app_s": 14},
        Tier.LOW,
    )
    t = apply_thresholds(default_config(), values).thresholds
    assert (t.absent_s, t.looking_away_s, t.looking_down_s, t.app_s) == (11.0, 12.0, 13.0, 14.0)
    assert WORKER_TIER[values.tier] == "eco"
    assert from_stored(to_stored(values)) == values
    assert set(WORKER_TIER.values()) == {"auto", "eco", "balanced", "high"}
