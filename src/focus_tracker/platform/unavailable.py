"""Adapters for desktops where the information cannot be read, such as Wayland.

They degrade instead of failing: the window watcher reports ``UNAVAILABLE`` so the rest
of the app keeps working, and the reason is available for the UI to show.
"""

from __future__ import annotations

from focus_tracker.core.signals import AppCategory
from focus_tracker.platform.errors import PlatformUnavailableError
from focus_tracker.platform.interfaces import WindowObservation

WAYLAND_REASON = (
    "App tracking is unavailable on Wayland: the desktop offers no standard way to read "
    "the focused window. Camera features still work."
)


class UnavailableWindowWatcher:
    """Always reports ``AppCategory.UNAVAILABLE``."""

    def __init__(self, reason: str) -> None:
        self.reason = reason

    def observe(self) -> WindowObservation:
        return WindowObservation(AppCategory.UNAVAILABLE)


class UnavailableIdleWatcher:
    """Raises ``PlatformUnavailableError`` carrying the reason."""

    def __init__(self, reason: str) -> None:
        self.reason = reason

    def idle_seconds(self) -> float:
        raise PlatformUnavailableError(self.reason)
