"""Backend selection and graceful degradation, independent of the host OS."""

from __future__ import annotations

import pytest

from focus_tracker.core.signals import AppCategory
from focus_tracker.platform.classifier import CategoryClassifier
from focus_tracker.platform.errors import PlatformUnavailableError
from focus_tracker.platform.factory import (
    Backend,
    create_idle_watcher,
    create_window_watcher,
    select_backend,
)
from focus_tracker.platform.unavailable import UnavailableIdleWatcher, UnavailableWindowWatcher
from focus_tracker.platform.x11 import X11Session


@pytest.mark.parametrize(
    ("platform", "env", "expected"),
    [
        ("win32", {}, Backend.WINDOWS),
        ("win32", {"WAYLAND_DISPLAY": "wayland-0"}, Backend.WINDOWS),
        ("linux", {"XDG_SESSION_TYPE": "x11", "DISPLAY": ":0"}, Backend.X11),
        ("linux", {"DISPLAY": ":0"}, Backend.X11),
        ("linux", {"XDG_SESSION_TYPE": "wayland", "DISPLAY": ":0"}, Backend.WAYLAND),
        ("linux", {"WAYLAND_DISPLAY": "wayland-0", "DISPLAY": ":0"}, Backend.WAYLAND),
        (
            "linux",
            {"XDG_SESSION_TYPE": "x11", "WAYLAND_DISPLAY": "w", "DISPLAY": ":0"},
            Backend.X11,
        ),
        ("linux", {"XDG_SESSION_TYPE": "tty"}, Backend.NO_DISPLAY),
        ("linux", {}, Backend.NO_DISPLAY),
        ("darwin", {"DISPLAY": ":0"}, Backend.UNSUPPORTED),
    ],
)
def test_backend_is_chosen_from_platform_and_session_environment(
    platform: str, env: dict[str, str], expected: Backend
) -> None:
    assert select_backend(platform, env) is expected


def test_wayland_session_gets_an_unavailable_watcher_with_a_clear_message() -> None:
    env = {"XDG_SESSION_TYPE": "wayland", "WAYLAND_DISPLAY": "wayland-0", "DISPLAY": ":0"}
    watcher = create_window_watcher(CategoryClassifier(), platform="linux", environ=env)
    assert isinstance(watcher, UnavailableWindowWatcher)
    assert watcher.observe().category is AppCategory.UNAVAILABLE
    assert "Wayland" in watcher.reason
    idle = create_idle_watcher(platform="linux", environ=env)
    assert isinstance(idle, UnavailableIdleWatcher)


def test_headless_linux_degrades_instead_of_crashing() -> None:
    watcher = create_window_watcher(CategoryClassifier(), platform="linux", environ={})
    assert isinstance(watcher, UnavailableWindowWatcher)
    assert "no graphical session" in watcher.reason


def test_missing_libx11_degrades_the_x11_backend() -> None:
    def no_library(name: str) -> object:
        raise OSError(name)

    with pytest.raises(PlatformUnavailableError, match=r"libX11\.so\.6"):
        X11Session(loader=no_library)


def test_x11_backend_without_the_library_yields_unavailable_watchers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def refuse(self: X11Session, *args: object, **kwargs: object) -> None:
        raise PlatformUnavailableError("libX11.so.6 could not be loaded")

    monkeypatch.setattr(X11Session, "__init__", refuse)
    env = {"XDG_SESSION_TYPE": "x11", "DISPLAY": ":0"}
    window = create_window_watcher(CategoryClassifier(), platform="linux", environ=env)
    idle = create_idle_watcher(platform="linux", environ=env)
    assert isinstance(window, UnavailableWindowWatcher)
    assert "libX11.so.6" in window.reason
    assert window.observe().category is AppCategory.UNAVAILABLE
    assert isinstance(idle, UnavailableIdleWatcher)
