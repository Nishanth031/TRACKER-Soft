"""Windows adapters: logic against a fake Win32, and the real calls on win32 only."""

from __future__ import annotations

import sys

import pytest

from focus_tracker.core.signals import AppCategory
from focus_tracker.platform.classifier import AppRule, CategoryClassifier
from focus_tracker.platform.errors import (
    IdleQueryError,
    NoForegroundWindowError,
    PlatformUnavailableError,
    ProcessAccessError,
)
from focus_tracker.platform.watcher import CategorizingWindowWatcher
from focus_tracker.platform.windows import (
    Win32Api,
    WindowsForegroundProbe,
    WindowsIdleWatcher,
    idle_milliseconds,
)


class FakeWin32:
    def __init__(
        self,
        *,
        image_path: str = r"C:\Program Files\Microsoft VS Code\Code.exe",
        title: str = "main.py - project",
        last_input: int = 0,
        now: int = 0,
        foreground: Exception | None = None,
        image_error: Exception | None = None,
    ) -> None:
        self.image_path = image_path
        self.title = title
        self.last_input = last_input
        self.now = now
        self.foreground = foreground
        self.image_error = image_error

    def foreground_window(self) -> int:
        if self.foreground is not None:
            raise self.foreground
        return 7

    def window_process_id(self, hwnd: int) -> int:
        return 1234

    def process_image_path(self, pid: int) -> str:
        if self.image_error is not None:
            raise self.image_error
        return self.image_path

    def window_title(self, hwnd: int) -> str:
        return self.title

    def last_input_tick(self) -> int:
        return self.last_input

    def tick_count64(self) -> int:
        return self.now


def test_idle_milliseconds_is_a_plain_difference_without_wraparound() -> None:
    assert idle_milliseconds(10_000, 4_000) == 6_000


def test_idle_milliseconds_survives_the_32_bit_tick_wrap() -> None:
    now64 = 2**32 + 500
    last32 = 2**32 - 1500
    assert idle_milliseconds(now64, last32) == 2000


def test_idle_milliseconds_is_zero_for_input_at_this_instant() -> None:
    assert idle_milliseconds(2**33 + 77, 77) == 0


@pytest.mark.parametrize(("now", "last"), [(10, -1), (10, 2**32), (-1, 0)])
def test_idle_milliseconds_rejects_out_of_range_ticks(now: int, last: int) -> None:
    with pytest.raises(IdleQueryError):
        idle_milliseconds(now, last)


def test_idle_watcher_reports_seconds() -> None:
    watcher = WindowsIdleWatcher(FakeWin32(last_input=1_000, now=3_500))
    assert watcher.idle_seconds() == pytest.approx(2.5)


def test_probe_returns_the_exe_basename_not_the_path() -> None:
    raw = WindowsForegroundProbe(FakeWin32()).query(want_title=False)
    assert raw.process == "Code.exe"
    assert raw.title is None


def test_probe_reads_the_title_only_when_asked() -> None:
    raw = WindowsForegroundProbe(FakeWin32(title="inbox")).query(want_title=True)
    assert raw.title == "inbox"


def test_watcher_over_the_probe_classifies_by_exe() -> None:
    classifier = CategoryClassifier([AppRule("code", AppCategory.STUDY)])
    watcher = CategorizingWindowWatcher(WindowsForegroundProbe(FakeWin32()), classifier)
    assert watcher.observe().category is AppCategory.STUDY


def test_no_foreground_window_stays_a_specific_error_at_the_probe() -> None:
    probe = WindowsForegroundProbe(FakeWin32(foreground=NoForegroundWindowError("none")))
    with pytest.raises(NoForegroundWindowError):
        probe.query(want_title=False)


def test_elevated_process_is_a_specific_error_and_the_watcher_reports_unknown() -> None:
    api = FakeWin32(image_error=ProcessAccessError("denied"))
    with pytest.raises(ProcessAccessError):
        WindowsForegroundProbe(api).query(want_title=False)
    watcher = CategorizingWindowWatcher(WindowsForegroundProbe(api), CategoryClassifier())
    assert watcher.observe().category is AppCategory.UNKNOWN


@pytest.mark.skipif(sys.platform == "win32", reason="the real API exists here")
def test_real_win32_api_is_unavailable_off_windows() -> None:
    with pytest.raises(PlatformUnavailableError):
        Win32Api()


@pytest.mark.skipif(sys.platform != "win32", reason="calls the real Win32 API")
class TestRealWin32:
    def test_foreground_exe_name_is_non_empty(self) -> None:
        try:
            raw = WindowsForegroundProbe().query(want_title=False)
        except (NoForegroundWindowError, ProcessAccessError) as exc:
            pytest.skip(f"no readable foreground window in this session: {type(exc).__name__}")
        print(f"measured foreground exe: {raw.process}")
        assert raw.process
        assert raw.process.lower().endswith(".exe")

    def test_idle_seconds_is_at_least_zero(self) -> None:
        idle = WindowsIdleWatcher().idle_seconds()
        print(f"measured idle seconds: {idle:.3f}")
        assert idle >= 0.0

    def test_real_tick_count_matches_the_32_bit_input_tick_modulo(self) -> None:
        api = Win32Api()
        last = api.last_input_tick()
        now = api.tick_count64()
        assert 0 <= last < 2**32
        assert idle_milliseconds(now, last) < 2**31
