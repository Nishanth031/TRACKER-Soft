"""The seam between the decision core and whatever records its events.

A protocol lives in core so the UI and the replay depend on this shape and not
on SQLite, which keeps storage replaceable and core free of I/O.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from focus_tracker.core.model import Event


@runtime_checkable
class EventSink(Protocol):
    def handle(self, event: Event) -> None: ...
