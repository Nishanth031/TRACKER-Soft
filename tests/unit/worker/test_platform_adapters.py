"""Review fixes in the platform adapters: window-title errors and what the notifier logs."""

from __future__ import annotations

import ctypes
import logging
from typing import Any

import pytest

from focus_tracker.platform.errors import WindowQueryError
from focus_tracker.platform.notifier import LoggingNotifier
from focus_tracker.platform.windows import Win32Api


class _FakeUser32:
    def __init__(self, copied: int, title: str = "") -> None:
        self._copied = copied
        self._title = title

    def GetWindowTextW(self, hwnd: int, buffer: Any, size: int) -> int:  # noqa: N802
        buffer.value = self._title
        return self._copied


def _api(user32: _FakeUser32, last_error: int, monkeypatch: pytest.MonkeyPatch) -> Win32Api:
    api = object.__new__(Win32Api)
    api._user32 = user32
    errors = {"value": 99}
    monkeypatch.setattr(ctypes, "set_last_error", lambda v: errors.update(value=v), raising=False)
    monkeypatch.setattr(
        ctypes,
        "get_last_error",
        lambda: last_error if errors["value"] == 0 else errors["value"],
        raising=False,
    )
    return api


def test_a_zero_length_title_with_a_nonzero_last_error_is_an_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    api = _api(_FakeUser32(0), last_error=1400, monkeypatch=monkeypatch)
    with pytest.raises(WindowQueryError, match="1400"):
        api.window_title(1)


def test_a_zero_length_title_with_no_error_is_an_empty_title(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    api = _api(_FakeUser32(0), last_error=0, monkeypatch=monkeypatch)
    assert api.window_title(1) == ""


def test_a_stale_error_from_an_earlier_call_is_cleared_before_the_title_is_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    api = _api(_FakeUser32(0), last_error=0, monkeypatch=monkeypatch)
    ctypes.set_last_error(1400)
    assert api.window_title(1) == ""


def test_a_title_is_returned_when_characters_were_copied(monkeypatch: pytest.MonkeyPatch) -> None:
    api = _api(_FakeUser32(5, "Notes"), last_error=0, monkeypatch=monkeypatch)
    assert api.window_title(1) == "Notes"


def test_the_notifier_logs_a_fixed_event_and_never_the_title_or_message(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.DEBUG):
        LoggingNotifier().notify("Back to Physics", "You left chrome.exe on a video site")
    assert [r.getMessage() for r in caplog.records] == ["notification shown"]
    assert "Physics" not in caplog.text
    assert "chrome" not in caplog.text
