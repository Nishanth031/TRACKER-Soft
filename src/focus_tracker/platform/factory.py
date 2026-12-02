"""Chooses the adapters for the running system.

Selection is separate from construction so the decision table can be tested on any OS.
Under Wayland the X11 root window only knows about XWayland clients, which would give
confidently wrong answers, so a Wayland session never uses the X11 adapter even though
``DISPLAY`` is usually set there.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping
from enum import StrEnum

from focus_tracker.platform.classifier import CategoryClassifier
from focus_tracker.platform.errors import PlatformUnavailableError
from focus_tracker.platform.interfaces import IdleWatcher, WindowWatcher
from focus_tracker.platform.unavailable import (
    WAYLAND_REASON,
    UnavailableIdleWatcher,
    UnavailableWindowWatcher,
)
from focus_tracker.platform.watcher import CategorizingWindowWatcher

NO_DISPLAY_REASON = "App tracking is unavailable: no graphical session was detected."
UNSUPPORTED_REASON = "App tracking is not supported on this operating system."


class Backend(StrEnum):
    WINDOWS = "windows"
    X11 = "x11"
    WAYLAND = "wayland"
    NO_DISPLAY = "no_display"
    UNSUPPORTED = "unsupported"


def select_backend(platform: str, environ: Mapping[str, str]) -> Backend:
    """Pick a backend from ``sys.platform`` and the session environment variables."""
    if platform == "win32":
        return Backend.WINDOWS
    if not platform.startswith(("linux", "freebsd")):
        return Backend.UNSUPPORTED
    session = environ.get("XDG_SESSION_TYPE", "").strip().lower()
    wayland = bool(environ.get("WAYLAND_DISPLAY"))
    x_display = bool(environ.get("DISPLAY"))
    if session == "wayland" or (session != "x11" and wayland):
        return Backend.WAYLAND
    if x_display:
        return Backend.X11
    return Backend.NO_DISPLAY


def _reason(backend: Backend) -> str:
    return {
        Backend.WAYLAND: WAYLAND_REASON,
        Backend.NO_DISPLAY: NO_DISPLAY_REASON,
    }.get(backend, UNSUPPORTED_REASON)


def create_window_watcher(
    classifier: CategoryClassifier,
    *,
    include_title: bool = False,
    platform: str = sys.platform,
    environ: Mapping[str, str] | None = None,
) -> WindowWatcher:
    """Build the window watcher for this system, degrading to an unavailable one."""
    env = os.environ if environ is None else environ
    backend = select_backend(platform, env)
    try:
        if backend is Backend.WINDOWS:
            from focus_tracker.platform.windows import WindowsForegroundProbe

            return CategorizingWindowWatcher(
                WindowsForegroundProbe(), classifier, include_title=include_title
            )
        if backend is Backend.X11:
            from focus_tracker.platform.x11 import X11ForegroundProbe

            return CategorizingWindowWatcher(
                X11ForegroundProbe(), classifier, include_title=include_title
            )
    except PlatformUnavailableError as exc:
        return UnavailableWindowWatcher(str(exc))
    return UnavailableWindowWatcher(_reason(backend))


def create_idle_watcher(
    *, platform: str = sys.platform, environ: Mapping[str, str] | None = None
) -> IdleWatcher:
    """Build the idle watcher for this system, degrading to an unavailable one."""
    env = os.environ if environ is None else environ
    backend = select_backend(platform, env)
    try:
        if backend is Backend.WINDOWS:
            from focus_tracker.platform.windows import WindowsIdleWatcher

            return WindowsIdleWatcher()
        if backend is Backend.X11:
            from focus_tracker.platform.x11 import X11IdleWatcher

            return X11IdleWatcher()
    except PlatformUnavailableError as exc:
        return UnavailableIdleWatcher(str(exc))
    return UnavailableIdleWatcher(_reason(backend))
