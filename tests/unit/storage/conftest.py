"""Fixtures that keep every storage test inside pytest's temp directory."""

# ruff: noqa: PTH118

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest

from focus_tracker.core.model import Event, EventKind, Level, Reason, State
from focus_tracker.storage import Repository

SENTINEL_TITLE = "SENTINEL-TITLE-7f3a"


@pytest.fixture
def tmp_data_dir(tmp_path: Path) -> str:
    return os.path.join(str(tmp_path), "data")


@pytest.fixture
def repo(tmp_data_dir: str) -> Iterator[Repository]:
    with Repository.open(tmp_data_dir, wall_clock=lambda: 1_700_000_000.0) as repository:
        yield repository


def scripted_events() -> list[Event]:
    """A short session: focus, drift on the phone, a nudge, a suppressed one, idle, end."""
    return [
        Event(t=100.0, kind=EventKind.SESSION_STARTED),
        Event(t=101.5, kind=EventKind.TRANSITION, from_state=State.IDLE, to_state=State.FOCUSED),
        Event(
            t=130.0,
            kind=EventKind.TRANSITION,
            from_state=State.FOCUSED,
            to_state=State.DRIFTING,
            reason=Reason.PHONE,
        ),
        Event(t=135.0, kind=EventKind.NUDGE, reason=Reason.PHONE, level=Level.CUE, detail="cue"),
        Event(t=140.0, kind=EventKind.NUDGE_SUPPRESSED, reason=Reason.PHONE, level=Level.NOTIFY),
        Event(t=150.0, kind=EventKind.TRANSITION, from_state=State.DRIFTING, to_state=State.IDLE),
        Event(t=160.0, kind=EventKind.SESSION_ENDED),
    ]
