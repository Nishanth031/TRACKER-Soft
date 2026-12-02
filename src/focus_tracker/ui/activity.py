"""Samples the foreground app and idle time for the session controller.

The controller calls its activity source on every tick, which is faster than the
foreground app can usefully change, so reads are throttled and the last reading is
re-stamped in between. Only a category and an idle time leave this module: titles are
never requested (``include_title`` stays off), so none can be logged or stored. A
watcher that fails is reported once and replaced by ``UNAVAILABLE`` samples, because
a broken window query must never take the UI down.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Final

from focus_tracker.core.clock import Clock
from focus_tracker.core.signals import ActivitySample, AppCategory
from focus_tracker.platform.classifier import AppRule, CategoryClassifier
from focus_tracker.platform.factory import create_window_watcher
from focus_tracker.platform.interfaces import IdleWatcher, WindowWatcher
from focus_tracker.ui import text

POLL_INTERVAL_S: Final = 1.0

WindowFactory = Callable[[Sequence[str]], WindowWatcher]


def real_window_factory(apps: Sequence[str]) -> WindowWatcher:
    """A window watcher that marks ``apps`` as distracting and everything else unknown."""
    rules = [AppRule(app, AppCategory.DISTRACTING) for app in apps if app.strip()]
    return create_window_watcher(CategoryClassifier(rules), include_title=False)


class ActivityMonitor:
    """Callable that yields an ``ActivitySample``; it never raises."""

    def __init__(
        self,
        clock: Clock,
        window_factory: WindowFactory,
        idle: IdleWatcher,
        apps: Sequence[str],
        on_failure: Callable[[str], None],
        interval_s: float = POLL_INTERVAL_S,
    ) -> None:
        self._clock = clock
        self._factory = window_factory
        self._idle = idle
        self._on_failure = on_failure
        self._interval = interval_s
        self._window: WindowWatcher | None = None
        self._apps = tuple(apps)
        self._last_read: float | None = None
        self._category = AppCategory.UNAVAILABLE
        self._idle_s = 0.0
        self._reported = False
        self._build_window()

    def set_apps(self, apps: Sequence[str]) -> None:
        """Use a new distracting-apps list from the next sample on."""
        self._apps = tuple(apps)
        self._build_window()
        self._last_read = None

    def __call__(self) -> ActivitySample:
        now = self._clock.now()
        if self._last_read is None or now - self._last_read >= self._interval:
            self._last_read = now
            self._read()
        return ActivitySample(now, self._category, self._idle_s)

    def _build_window(self) -> None:
        try:
            self._window = self._factory(self._apps)
        except Exception:
            self._window = None
            self._fail()

    def _read(self) -> None:
        try:
            if self._window is None:
                raise RuntimeError("no window watcher")
            self._category = self._window.observe().category
        except Exception:
            self._category = AppCategory.UNAVAILABLE
            self._fail()
        try:
            self._idle_s = max(0.0, self._idle.idle_seconds())
        except Exception:
            self._idle_s = 0.0
            self._fail()

    def _fail(self) -> None:
        if not self._reported:
            self._reported = True
            self._on_failure(text.APP_TRACKING_UNAVAILABLE)
