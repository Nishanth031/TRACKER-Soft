"""Scripted adapters for tests and for running the app without OS access."""

from __future__ import annotations

from collections.abc import Sequence

from focus_tracker.core.signals import AppCategory
from focus_tracker.platform.interfaces import WindowObservation


class FakeWindowWatcher:
    """Replays observations in order and repeats the last one when the script runs out."""

    def __init__(self, script: Sequence[WindowObservation | AppCategory]) -> None:
        if not script:
            raise ValueError("script must contain at least one observation")
        self._script = [
            item if isinstance(item, WindowObservation) else WindowObservation(item)
            for item in script
        ]
        self._index = 0

    def observe(self) -> WindowObservation:
        item = self._script[min(self._index, len(self._script) - 1)]
        self._index += 1
        return item


class FakeIdleWatcher:
    """Replays idle readings in order and repeats the last one."""

    def __init__(self, script: Sequence[float]) -> None:
        if not script:
            raise ValueError("script must contain at least one reading")
        self._script = list(script)
        self._index = 0

    def idle_seconds(self) -> float:
        value = self._script[min(self._index, len(self._script) - 1)]
        self._index += 1
        return value


class FakeNotifier:
    """Records every message so tests can assert on nudges."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []

    def notify(self, title: str, message: str) -> None:
        self.sent.append((title, message))
