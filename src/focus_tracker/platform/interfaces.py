"""Interfaces the rest of the app depends on, so OS code never leaks past this package."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

from focus_tracker.core.signals import AppCategory


@dataclass(frozen=True, slots=True)
class WindowObservation:
    """What a window watcher reports: a category, plus a title only when opted in.

    The title is excluded from ``repr`` so it cannot reach a log line by accident.
    """

    category: AppCategory
    title: str | None = field(default=None, repr=False)


class WindowWatcher(Protocol):
    """Reports the category of the foreground application."""

    def observe(self) -> WindowObservation: ...


class IdleWatcher(Protocol):
    """Reports how long the user has gone without keyboard or mouse input."""

    def idle_seconds(self) -> float: ...


class Notifier(Protocol):
    """Shows a short message to the user."""

    def notify(self, title: str, message: str) -> None: ...
