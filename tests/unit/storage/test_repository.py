# ruff: noqa: PTH103, PTH118, PTH123, PTH208

from __future__ import annotations

import math
import os
import sqlite3
from pathlib import Path

import pytest

from focus_tracker.core.model import Event, EventKind, Level, Reason, State
from focus_tracker.core.signals import AppCategory
from focus_tracker.core.sink import EventSink
from focus_tracker.storage import (
    MigrationError,
    NudgeRecord,
    Repository,
    SessionRecord,
    StorageError,
    TransitionRecord,
    repository,
)
from focus_tracker.storage.db import connect, migrate
from tests.unit.storage.conftest import SENTINEL_TITLE, scripted_events


def _play(repo: Repository) -> None:
    for event in scripted_events():
        repo.handle(event)


def test_scripted_events_round_trip_through_snapshot(repo: Repository) -> None:
    _play(repo)
    snap = repo.snapshot()
    assert snap.sessions == (SessionRecord(1, 1_700_000_000.0, 1_700_000_000.0, 60.0),)
    assert snap.transitions == (
        TransitionRecord(1, 1.5, State.IDLE, State.FOCUSED, None),
        TransitionRecord(1, 30.0, State.FOCUSED, State.DRIFTING, Reason.PHONE),
        TransitionRecord(1, 50.0, State.DRIFTING, State.IDLE, None),
    )
    assert snap.nudges == (
        NudgeRecord(1, 35.0, Reason.PHONE, Level.CUE, False, "cue"),
        NudgeRecord(1, 40.0, Reason.PHONE, Level.NOTIFY, True, None),
    )
    assert snap.titles == ()


def test_every_enum_value_is_accepted_by_the_schema(repo: Repository) -> None:
    repo.handle(Event(t=0.0, kind=EventKind.SESSION_STARTED))
    for state in State:
        repo.handle(Event(t=1.0, kind=EventKind.TRANSITION, to_state=state, reason=Reason.ABSENT))
    for reason in Reason:
        for level in Level:
            repo.handle(Event(t=2.0, kind=EventKind.NUDGE, reason=reason, level=level))
    for category in AppCategory:
        repo.add_category_time(category, 1.0)
    counts = repo.row_counts()
    assert counts["transitions"] == len(State)
    assert counts["nudges"] == len(Reason) * len(Level)
    assert counts["category_time"] == len(AppCategory)


def test_category_time_accumulates_per_category(repo: Repository) -> None:
    repo.handle(Event(t=0.0, kind=EventKind.SESSION_STARTED))
    repo.add_category_time(AppCategory.STUDY, 2.5)
    repo.add_category_time(AppCategory.STUDY, 1.5)
    repo.add_category_time(AppCategory.NEUTRAL, 3.0)
    totals = {c.category: c.seconds for c in repo.snapshot().category_time}
    assert totals == {AppCategory.STUDY: 4.0, AppCategory.NEUTRAL: 3.0}


def test_events_without_a_session_are_rejected(repo: Repository) -> None:
    for kind in (EventKind.TRANSITION, EventKind.NUDGE, EventKind.SESSION_ENDED):
        with pytest.raises(StorageError):
            repo.handle(Event(t=1.0, kind=kind, to_state=State.FOCUSED))
    with pytest.raises(StorageError):
        repo.add_category_time(AppCategory.STUDY, 1.0)


def test_starting_a_second_session_is_rejected(repo: Repository) -> None:
    repo.handle(Event(t=0.0, kind=EventKind.SESSION_STARTED))
    with pytest.raises(StorageError):
        repo.handle(Event(t=1.0, kind=EventKind.SESSION_STARTED))
    assert repo.row_counts()["sessions"] == 1


def test_a_transition_without_a_target_state_is_rejected(repo: Repository) -> None:
    repo.handle(Event(t=0.0, kind=EventKind.SESSION_STARTED))
    with pytest.raises(StorageError):
        repo.handle(Event(t=1.0, kind=EventKind.TRANSITION))


@pytest.mark.parametrize("seconds", [-1.0, math.nan, math.inf])
def test_bad_category_seconds_are_rejected(repo: Repository, seconds: float) -> None:
    repo.handle(Event(t=0.0, kind=EventKind.SESSION_STARTED))
    with pytest.raises(StorageError):
        repo.add_category_time(AppCategory.STUDY, seconds)


def test_current_session_follows_start_and_end(repo: Repository) -> None:
    assert repo.current_session_id is None
    repo.handle(Event(t=0.0, kind=EventKind.SESSION_STARTED))
    assert repo.current_session_id == 1
    repo.handle(Event(t=5.0, kind=EventKind.SESSION_ENDED))
    assert repo.current_session_id is None


def test_a_session_survives_close_and_reopen(tmp_data_dir: str) -> None:
    with Repository.open(tmp_data_dir) as first:
        _play(first)
        expected = first.snapshot()
    with Repository.open(tmp_data_dir) as second:
        assert second.snapshot() == expected


def test_deleting_a_session_cascades_to_children(repo: Repository) -> None:
    start, *rest = scripted_events()
    repo.handle(start)
    repo.add_category_time(AppCategory.STUDY, 1.0)
    for event in rest:
        repo.handle(event)
    assert sum(repo.row_counts().values()) > 1
    repo._conn.execute("DELETE FROM sessions")
    assert all(n == 0 for n in repo.row_counts().values())


def test_repository_satisfies_the_event_sink_protocol(repo: Repository) -> None:
    sink: EventSink = repo
    assert isinstance(sink, EventSink)


def test_window_titles_are_not_stored_by_default(repo: Repository) -> None:
    repo.handle(Event(t=0.0, kind=EventKind.SESSION_STARTED))
    assert repo.record_window_title(1.0, SENTINEL_TITLE) is False
    assert repo.row_counts()["window_titles"] == 0


def test_window_titles_are_stored_only_with_opt_in(tmp_data_dir: str) -> None:
    with Repository.open(tmp_data_dir, store_window_titles=True) as repo:
        repo.handle(Event(t=10.0, kind=EventKind.SESSION_STARTED))
        assert repo.record_window_title(12.0, SENTINEL_TITLE) is True
        assert repo.snapshot().titles == ()
        titles = repo.snapshot(include_titles=True).titles
        assert [(t.t_rel, t.title) for t in titles] == [(2.0, SENTINEL_TITLE)]


def test_recording_a_title_without_a_session_is_rejected(tmp_data_dir: str) -> None:
    with (
        Repository.open(tmp_data_dir, store_window_titles=True) as repo,
        pytest.raises(StorageError),
    ):
        repo.record_window_title(1.0, "x")


def test_open_closes_the_connection_when_migration_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_data_dir: str
) -> None:
    def boom(_: sqlite3.Connection) -> int:
        raise StorageError("boom")

    monkeypatch.setattr(repository.db, "migrate", boom)
    with pytest.raises(StorageError):
        Repository.open(tmp_data_dir)


def test_write_failure_is_a_storage_error_and_rolls_back(tmp_path: Path) -> None:
    conn = connect(os.path.join(str(tmp_path), "t.sqlite3"))
    migrate(conn)
    with Repository(conn) as repo:
        repo.handle(Event(t=0.0, kind=EventKind.SESSION_STARTED))
        conn.execute("DROP TABLE transitions")
        with pytest.raises(StorageError):
            repo.handle(Event(t=1.0, kind=EventKind.TRANSITION, to_state=State.FOCUSED))
        assert not conn.in_transaction


def test_read_failure_is_a_storage_error(tmp_path: Path) -> None:
    conn = connect(os.path.join(str(tmp_path), "t.sqlite3"))
    migrate(conn)
    with Repository(conn) as repo:
        conn.execute("DROP TABLE nudges")
        with pytest.raises(StorageError):
            repo.snapshot()
        with pytest.raises(StorageError):
            repo.row_counts()


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
def test_session_start_rejects_non_finite_event_time(repo: Repository, bad: float) -> None:
    with pytest.raises(StorageError, match="finite"):
        repo.handle(Event(t=bad, kind=EventKind.SESSION_STARTED))
    assert repo.row_counts()["sessions"] == 0


@pytest.mark.parametrize("bad", [math.nan, math.inf])
def test_open_session_rejects_non_finite_times_on_every_record_path(
    repo: Repository, bad: float
) -> None:
    repo.handle(Event(t=0.0, kind=EventKind.SESSION_STARTED))
    for kind in (EventKind.TRANSITION, EventKind.NUDGE, EventKind.SESSION_ENDED):
        with pytest.raises(StorageError, match="finite"):
            repo.handle(Event(t=bad, kind=kind, to_state=State.FOCUSED))
    assert repo.current_session_id == 1
    assert repo.row_counts()["transitions"] == 0
    assert repo.row_counts()["nudges"] == 0


@pytest.mark.parametrize("bad", [math.nan, math.inf])
def test_window_title_rejects_non_finite_time(tmp_data_dir: str, bad: float) -> None:
    with Repository.open(tmp_data_dir, store_window_titles=True) as repo:
        repo.handle(Event(t=0.0, kind=EventKind.SESSION_STARTED))
        with pytest.raises(StorageError, match="finite"):
            repo.record_window_title(bad, "x")
        assert repo.row_counts()["window_titles"] == 0


def test_non_finite_wall_clock_is_rejected(tmp_data_dir: str) -> None:
    with Repository.open(tmp_data_dir, wall_clock=lambda: math.nan) as repo:
        with pytest.raises(StorageError, match="wall clock"):
            repo.handle(Event(t=0.0, kind=EventKind.SESSION_STARTED))
        assert repo.row_counts()["sessions"] == 0


def test_end_of_session_rejects_non_finite_wall_clock(tmp_data_dir: str) -> None:
    clock = iter([1.0, math.inf])
    with Repository.open(tmp_data_dir, wall_clock=lambda: next(clock)) as repo:
        repo.handle(Event(t=0.0, kind=EventKind.SESSION_STARTED))
        with pytest.raises(StorageError, match="wall clock"):
            repo.handle(Event(t=1.0, kind=EventKind.SESSION_ENDED))


def test_row_counts_read_inside_one_transaction(repo: Repository) -> None:
    statements: list[str] = []
    repo._conn.set_trace_callback(statements.append)
    repo.row_counts()
    repo._conn.set_trace_callback(None)
    assert statements[0] == "BEGIN"
    counts = [i for i, s in enumerate(statements) if s.startswith("SELECT COUNT")]
    assert len(counts) == 5
    assert statements[-1] == "ROLLBACK"
    assert statements[0:1] + statements[-1:] == ["BEGIN", "ROLLBACK"]
    assert counts == list(range(1, 6))


def test_snapshot_reads_inside_one_transaction(repo: Repository) -> None:
    statements: list[str] = []
    repo._conn.set_trace_callback(statements.append)
    repo.snapshot()
    repo._conn.set_trace_callback(None)
    assert statements[0] == "BEGIN"
    assert statements[-1] == "ROLLBACK"
    assert not repo._conn.in_transaction


def test_a_failed_read_leaves_no_open_transaction(repo: Repository) -> None:
    repo._conn.execute("DROP TABLE nudges")
    with pytest.raises(StorageError):
        repo.row_counts()
    assert not repo._conn.in_transaction


def test_open_readonly_reads_without_creating_or_migrating(tmp_data_dir: str) -> None:
    with Repository.open(tmp_data_dir) as writer:
        _play(writer)
    db_path = os.path.join(tmp_data_dir, "focus-tracker.sqlite3")
    before = Path(db_path).read_bytes()
    with Repository.open_readonly(tmp_data_dir) as reader:
        assert reader.snapshot().sessions[0].duration_s == 60.0
        with pytest.raises(StorageError):
            reader.handle(Event(t=0.0, kind=EventKind.SESSION_STARTED))
    assert Path(db_path).read_bytes() == before
    assert set(os.listdir(tmp_data_dir)) <= {
        "focus-tracker.sqlite3",
        "focus-tracker.sqlite3-wal",
        "focus-tracker.sqlite3-shm",
    }


def test_open_readonly_does_not_create_a_missing_database(tmp_data_dir: str) -> None:
    os.makedirs(tmp_data_dir)
    with pytest.raises(StorageError):
        Repository.open_readonly(tmp_data_dir)
    assert os.listdir(tmp_data_dir) == []


def test_open_readonly_refuses_a_newer_schema(tmp_data_dir: str) -> None:
    with Repository.open(tmp_data_dir) as writer:
        writer._conn.execute("UPDATE schema_version SET version = 99")
    with pytest.raises(MigrationError, match="newer"):
        Repository.open_readonly(tmp_data_dir)


def test_open_readonly_refuses_an_older_schema(tmp_data_dir: str) -> None:
    with Repository.open(tmp_data_dir) as writer:
        writer._conn.execute("UPDATE schema_version SET version = 0")
    with pytest.raises(MigrationError, match="older"):
        Repository.open_readonly(tmp_data_dir)


def test_open_readonly_rejects_a_file_that_is_not_a_database(tmp_data_dir: str) -> None:
    os.makedirs(tmp_data_dir)
    with open(os.path.join(tmp_data_dir, "focus-tracker.sqlite3"), "wb") as handle:
        handle.write(b"garbage" * 100)
    with pytest.raises(StorageError, match="damaged"):
        Repository.open_readonly(tmp_data_dir)


def test_open_readonly_handles_uri_special_characters_in_the_path(tmp_path: Path) -> None:
    directory = os.path.join(str(tmp_path), "a b#c%d")
    with Repository.open(directory) as writer:
        _play(writer)
    with Repository.open_readonly(directory) as reader:
        assert len(reader.snapshot().sessions) == 1
