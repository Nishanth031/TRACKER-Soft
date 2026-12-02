"""Turns a raw foreground probe into a category-only ``WindowWatcher``.

Splitting probe from watcher keeps the OS code down to "what is in front", and puts the
privacy rule (drop the process name, drop the title unless opted in) in one place.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Protocol

from focus_tracker.core.signals import AppCategory
from focus_tracker.platform.classifier import CategoryClassifier
from focus_tracker.platform.errors import WindowQueryError
from focus_tracker.platform.interfaces import WindowObservation

_log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class RawForeground:
    """Process basename and optional title; both hidden from ``repr``."""

    process: str = field(repr=False)
    title: str | None = field(default=None, repr=False)


class ForegroundProbe(Protocol):
    """OS-specific lookup of the focused window. Raises ``WindowQueryError`` on failure."""

    def query(self, want_title: bool) -> RawForeground: ...


class CategorizingWindowWatcher:
    """Classifies the probe's result and forwards only what policy allows."""

    def __init__(
        self,
        probe: ForegroundProbe,
        classifier: CategoryClassifier,
        *,
        include_title: bool = False,
    ) -> None:
        self._probe = probe
        self._classifier = classifier
        self._include_title = include_title

    def observe(self) -> WindowObservation:
        """Return the category of the focused window.

        A query failure yields ``UNKNOWN`` rather than an exception, because it happens
        routinely (lock screen, elevated app, process exiting) and must not stop sampling.
        Only the exception type is logged.
        """
        want_title = self._include_title or self._classifier.needs_title
        try:
            raw = self._probe.query(want_title)
        except WindowQueryError as exc:
            _log.debug("foreground query failed: %s", type(exc).__name__)
            return WindowObservation(AppCategory.UNKNOWN)
        category = self._classifier.classify(raw.process, raw.title)
        return WindowObservation(category, raw.title if self._include_title else None)
