"""The one place that reads and writes session data.

Only aggregates and transitions are stored. Window titles have a table so the
schema stays stable, but nothing is written to it unless the caller opts in.
"""

# ruff: noqa: PTH118

from __future__ import annotations

import logging
import math
import os
import sqlite3
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from types import TracebackType
from typing import Any, Self

from focus_tracker.core.model import Event, EventKind, Level, Reason, State
from focus_tracker.core.signals import AppCategory
from focus_tracker.storage import db, paths
from focus_tracker.storage.errors import StorageError

_log = logging.getLogger(__name__)

_BEGIN = "BEGIN IMMEDIATE"
_COMMIT = "COMMIT"
_ROLLBACK = "ROLLBACK"
_BEGIN_READ = "BEGIN"

_INSERT_SESSION = "INSERT INTO sessions(started_wall, t0) VALUES (?, ?)"
_END_SESSION = "UPDATE sessions SET ended_wall = ?, duration_s = ? WHERE id = ?"
_INSERT_TRANSITION = (
    "INSERT INTO transitions(session_id, t_rel, from_state, to_state, reason) "
    "VALUES (?, ?, ?, ?, ?)"
)
_INSERT_NUDGE = (
    "INSERT INTO nudges(session_id, t_rel, reason, level, suppressed, detail) "
    "VALUES (?, ?, ?, ?, ?, ?)"
)
_UPSERT_CATEGORY = (
    "INSERT INTO category_time(session_id, category, seconds) VALUES (?, ?, ?) "
    "ON CONFLICT(session_id, category) DO UPDATE SET seconds = seconds + excluded.seconds"
)
_INSERT_TITLE = "INSERT INTO window_titles(session_id, t_rel, title) VALUES (?, ?, ?)"

_SELECT_SESSIONS = "SELECT id, started_wall, ended_wall, duration_s FROM sessions ORDER BY id"
_SELECT_TRANSITIONS = (
    "SELECT session_id, t_rel, from_state, to_state, reason FROM transitions "
    "ORDER BY session_id, id"
)
_SELECT_NUDGES = (
    "SELECT session_id, t_rel, reason, level, suppressed, detail FROM nudges "
    "ORDER BY session_id, id"
)
_SELECT_CATEGORY = (
    "SELECT session_id, category, seconds FROM category_time ORDER BY session_id, category"
)
_SELECT_TITLES = "SELECT session_id, t_rel, title FROM window_titles ORDER BY session_id, id"

_COUNT_WINDOW_TITLES = "SELECT COUNT(*) FROM window_titles"
_COUNT_NUDGES = "SELECT COUNT(*) FROM nudges"
_COUNT_TRANSITIONS = "SELECT COUNT(*) FROM transitions"
_COUNT_CATEGORY_TIME = "SELECT COUNT(*) FROM category_time"
_COUNT_SESSIONS = "SELECT COUNT(*) FROM sessions"

_DELETE_WINDOW_TITLES = "DELETE FROM window_titles"
_DELETE_NUDGES = "DELETE FROM nudges"
_DELETE_TRANSITIONS = "DELETE FROM transitions"
_DELETE_CATEGORY_TIME = "DELETE FROM category_time"
_DELETE_SESSIONS = "DELETE FROM sessions"

_CHECKPOINT = "PRAGMA wal_checkpoint(TRUNCATE)"
_VACUUM = "VACUUM"


@dataclass(frozen=True, slots=True)
class SessionRecord:
    id: int
    started_wall: float
    ended_wall: float | None
    duration_s: float | None


@dataclass(frozen=True, slots=True)
class TransitionRecord:
    session_id: int
    t_rel: float
    from_state: State | None
    to_state: State
    reason: Reason | None


@dataclass(frozen=True, slots=True)
class NudgeRecord:
    session_id: int
    t_rel: float
    reason: Reason | None
    level: Level | None
    suppressed: bool
    detail: str | None


@dataclass(frozen=True, slots=True)
class CategoryTimeRecord:
    session_id: int
    category: AppCategory
    seconds: float


@dataclass(frozen=True, slots=True)
class TitleRecord:
    session_id: int
    t_rel: float
    title: str


@dataclass(frozen=True, slots=True)
class Snapshot:
    sessions: tuple[SessionRecord, ...]
    transitions: tuple[TransitionRecord, ...]
    nudges: tuple[NudgeRecord, ...]
    category_time: tuple[CategoryTimeRecord, ...]
    titles: tuple[TitleRecord, ...]


class Repository:
    """Persists the core's events. Satisfies ``EventSink`` structurally.

    Child rows store time relative to the session's first event, so nothing
    depends on the machine's monotonic clock epoch.
    """

    def __init__(
        self,
        conn: sqlite3.Connection,
        *,
        wall_clock: Callable[[], float] = time.time,
        store_window_titles: bool = False,
    ) -> None:
        self._conn = conn
        self._wall_clock = wall_clock
        self._store_titles = store_window_titles
        self._session_id: int | None = None
        self._t0 = 0.0

    @classmethod
    def open(cls, data_dir: str | None = None, **kw: Any) -> Repository:
        """Resolve and create the data directory, then connect and migrate."""
        directory = paths.ensure_data_dir(paths.resolve_data_dir(data_dir))
        conn = db.connect(os.path.join(directory, paths.DB_FILENAME))
        try:
            db.migrate(conn)
        except BaseException:
            conn.close()
            raise
        return cls(conn, **kw)

    @classmethod
    def open_readonly(cls, data_dir: str) -> Repository:
        """Open an existing database for reading only.

        Creates no directory or file and never migrates, so a read-only command
        cannot leave anything behind or alter a database it does not understand.
        """
        return cls(db.connect_readonly(os.path.join(data_dir, paths.DB_FILENAME)))

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    @property
    def current_session_id(self) -> int | None:
        return self._session_id

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        try:
            self._conn.execute(_BEGIN)
        except sqlite3.Error as exc:
            raise StorageError("The database is busy or unavailable.") from exc
        try:
            yield self._conn
            self._conn.execute(_COMMIT)
        except sqlite3.Error as exc:
            self._rollback()
            raise StorageError("A database write failed.") from exc
        except BaseException:
            self._rollback()
            raise

    def _rollback(self) -> None:
        if self._conn.in_transaction:
            self._conn.execute(_ROLLBACK)

    @contextmanager
    def _read_transaction(self) -> Iterator[sqlite3.Connection]:
        """One snapshot for several SELECTs, so counts and rows agree with each other."""
        try:
            self._conn.execute(_BEGIN_READ)
        except sqlite3.Error as exc:
            raise StorageError("The database could not be read.") from exc
        try:
            yield self._conn
        except sqlite3.Error as exc:
            raise StorageError("The database could not be read.") from exc
        finally:
            self._rollback()

    def _rel(self, t: float) -> float:
        """Offset from the session start; rejects values SQLite and JSON cannot hold."""
        if not math.isfinite(t) or not math.isfinite(t - self._t0):
            raise StorageError("Event times must be finite numbers.")
        return t - self._t0

    def _wall(self) -> float:
        wall = self._wall_clock()
        if not math.isfinite(wall):
            raise StorageError("The wall clock returned a non-finite time.")
        return wall

    def _require_session(self) -> int:
        if self._session_id is None:
            raise StorageError("No session is open.")
        return self._session_id

    def handle(self, event: Event) -> None:
        """Record one core event. A session must be started first."""
        if event.kind is EventKind.SESSION_STARTED:
            self._start_session(event)
        elif event.kind is EventKind.SESSION_ENDED:
            self._end_session(event)
        elif event.kind is EventKind.TRANSITION:
            self._record_transition(event)
        else:
            self._record_nudge(event)

    def _start_session(self, event: Event) -> None:
        if self._session_id is not None:
            raise StorageError("A session is already open.")
        if not math.isfinite(event.t):
            raise StorageError("Event times must be finite numbers.")
        wall = self._wall()
        with self._transaction() as conn:
            new_id = conn.execute(_INSERT_SESSION, (wall, event.t)).lastrowid
        if new_id is None:
            raise StorageError("A database write failed.")
        self._session_id = new_id
        self._t0 = event.t
        _log.info("Session %d started", new_id)

    def _end_session(self, event: Event) -> None:
        session_id = self._require_session()
        duration = self._rel(event.t)
        wall = self._wall()
        with self._transaction() as conn:
            conn.execute(_END_SESSION, (wall, duration, session_id))
        self._session_id = None
        _log.info("Session %d ended", session_id)

    def _record_transition(self, event: Event) -> None:
        session_id = self._require_session()
        if event.to_state is None:
            raise StorageError("A transition event needs a target state.")
        t_rel = self._rel(event.t)
        with self._transaction() as conn:
            conn.execute(
                _INSERT_TRANSITION,
                (
                    session_id,
                    t_rel,
                    event.from_state.value if event.from_state else None,
                    event.to_state.value,
                    event.reason.value if event.reason else None,
                ),
            )

    def _record_nudge(self, event: Event) -> None:
        session_id = self._require_session()
        t_rel = self._rel(event.t)
        with self._transaction() as conn:
            conn.execute(
                _INSERT_NUDGE,
                (
                    session_id,
                    t_rel,
                    event.reason.value if event.reason else None,
                    int(event.level) if event.level is not None else None,
                    1 if event.kind is EventKind.NUDGE_SUPPRESSED else 0,
                    event.detail,
                ),
            )

    def add_category_time(self, category: AppCategory, seconds: float) -> None:
        """Accumulate time spent in an app category for the open session."""
        session_id = self._require_session()
        if not math.isfinite(seconds) or seconds < 0:
            raise StorageError("Category time must be a finite, non-negative number.")
        with self._transaction() as conn:
            conn.execute(_UPSERT_CATEGORY, (session_id, category.value, seconds))

    def record_window_title(self, t: float, title: str) -> bool:
        """Store a title only when the repository was opened with the opt-in."""
        if not self._store_titles:
            return False
        session_id = self._require_session()
        t_rel = self._rel(t)
        with self._transaction() as conn:
            conn.execute(_INSERT_TITLE, (session_id, t_rel, title))
        return True

    def snapshot(self, *, include_titles: bool = False) -> Snapshot:
        """Read everything. Titles are left out unless explicitly requested."""
        with self._read_transaction() as conn:
            sessions = tuple(SessionRecord(*row) for row in conn.execute(_SELECT_SESSIONS))
            transitions = tuple(
                TransitionRecord(
                    sid,
                    t_rel,
                    State(frm) if frm is not None else None,
                    State(to),
                    Reason(reason) if reason is not None else None,
                )
                for sid, t_rel, frm, to, reason in conn.execute(_SELECT_TRANSITIONS)
            )
            nudges = tuple(
                NudgeRecord(
                    sid,
                    t_rel,
                    Reason(reason) if reason is not None else None,
                    Level(level) if level is not None else None,
                    bool(suppressed),
                    detail,
                )
                for sid, t_rel, reason, level, suppressed, detail in conn.execute(_SELECT_NUDGES)
            )
            category_time = tuple(
                CategoryTimeRecord(sid, AppCategory(cat), seconds)
                for sid, cat, seconds in conn.execute(_SELECT_CATEGORY)
            )
            titles = (
                tuple(TitleRecord(*row) for row in conn.execute(_SELECT_TITLES))
                if include_titles
                else ()
            )
        return Snapshot(sessions, transitions, nudges, category_time, titles)

    def row_counts(self) -> Mapping[str, int]:
        """Row count per data table, in ``DATA_TABLES`` order, from one snapshot."""
        with self._read_transaction() as conn:
            return {
                "window_titles": conn.execute(_COUNT_WINDOW_TITLES).fetchone()[0],
                "nudges": conn.execute(_COUNT_NUDGES).fetchone()[0],
                "transitions": conn.execute(_COUNT_TRANSITIONS).fetchone()[0],
                "category_time": conn.execute(_COUNT_CATEGORY_TIME).fetchone()[0],
                "sessions": conn.execute(_COUNT_SESSIONS).fetchone()[0],
            }

    def delete_all(self) -> None:
        """Remove every row and the residue of it.

        Checkpointing and vacuuming afterwards matters: without them freed pages
        and WAL frames still hold the deleted content on disk. The second
        checkpoint flushes the rewritten database out of the WAL.
        """
        try:
            with self._transaction() as conn:
                conn.execute(_DELETE_WINDOW_TITLES)
                conn.execute(_DELETE_NUDGES)
                conn.execute(_DELETE_TRANSITIONS)
                conn.execute(_DELETE_CATEGORY_TIME)
                conn.execute(_DELETE_SESSIONS)
            self._conn.execute(_CHECKPOINT)
            self._conn.execute(_VACUUM)
            self._conn.execute(_CHECKPOINT)
        except sqlite3.Error as exc:
            raise StorageError("The data could not be deleted.") from exc
        self._session_id = None
        _log.info("All stored data deleted")
