"""Fakes, the logging notifier and the unavailable adapters."""

from __future__ import annotations

import logging

import pytest

from focus_tracker.core.signals import AppCategory
from focus_tracker.platform.errors import PlatformUnavailableError
from focus_tracker.platform.fakes import FakeIdleWatcher, FakeNotifier, FakeWindowWatcher
from focus_tracker.platform.interfaces import (
    IdleWatcher,
    Notifier,
    WindowObservation,
    WindowWatcher,
)
from focus_tracker.platform.notifier import LoggingNotifier
from focus_tracker.platform.unavailable import (
    WAYLAND_REASON,
    UnavailableIdleWatcher,
    UnavailableWindowWatcher,
)


def test_fake_window_watcher_replays_then_repeats_the_last_value() -> None:
    watcher: WindowWatcher = FakeWindowWatcher([AppCategory.STUDY, AppCategory.DISTRACTING])
    seen = [watcher.observe().category for _ in range(4)]
    assert seen == [
        AppCategory.STUDY,
        AppCategory.DISTRACTING,
        AppCategory.DISTRACTING,
        AppCategory.DISTRACTING,
    ]


def test_fake_window_watcher_accepts_full_observations() -> None:
    watcher = FakeWindowWatcher([WindowObservation(AppCategory.NEUTRAL, "title")])
    assert watcher.observe().title == "title"


def test_fake_idle_watcher_replays_then_repeats_the_last_value() -> None:
    watcher: IdleWatcher = FakeIdleWatcher([0.0, 12.5])
    assert [watcher.idle_seconds() for _ in range(3)] == [0.0, 12.5, 12.5]


def test_fakes_reject_empty_scripts() -> None:
    with pytest.raises(ValueError, match="at least one"):
        FakeWindowWatcher([])
    with pytest.raises(ValueError, match="at least one"):
        FakeIdleWatcher([])


def test_fake_notifier_records_messages() -> None:
    notifier: Notifier = FakeNotifier()
    notifier.notify("Focus", "Back to it")
    assert isinstance(notifier, FakeNotifier)
    assert notifier.sent == [("Focus", "Back to it")]


def test_logging_notifier_logs_the_event_without_the_message_text(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.INFO):
        LoggingNotifier().notify("Focus", "Back to it")
    assert "notification shown" in caplog.text
    assert "Back to it" not in caplog.text


def test_unavailable_window_watcher_reports_unavailable_with_a_reason() -> None:
    watcher = UnavailableWindowWatcher(WAYLAND_REASON)
    assert watcher.observe().category is AppCategory.UNAVAILABLE
    assert "Wayland" in watcher.reason


def test_unavailable_idle_watcher_raises_its_reason() -> None:
    with pytest.raises(PlatformUnavailableError, match="Wayland"):
        UnavailableIdleWatcher(WAYLAND_REASON).idle_seconds()
