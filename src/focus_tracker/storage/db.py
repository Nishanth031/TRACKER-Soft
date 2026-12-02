"""Connection setup and forward-only schema migrations.

The connection runs in autocommit mode so transactions are always explicit.
``executescript`` is used for migrations because a migration is several
statements; in autocommit mode it does not commit a surrounding transaction, so
a failing migration rolls back whole, DDL included.
"""

# ruff: noqa: PTH100

from __future__ import annotations

import logging
import os
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from focus_tracker.storage.errors import MigrationError, StorageError

_log = logging.getLogger(__name__)

_MIGRATION_1: Final = """
CREATE TABLE sessions (
    id INTEGER PRIMARY KEY,
    started_wall REAL NOT NULL,
    t0 REAL NOT NULL,
    ended_wall REAL,
    duration_s REAL
) STRICT;

CREATE TABLE transitions (
    id INTEGER PRIMARY KEY,
    session_id INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    t_rel REAL NOT NULL,
    from_state TEXT CHECK (from_state IN
        ('idle','focused','drifting','distracted','away','paused','break')),
    to_state TEXT NOT NULL CHECK (to_state IN
        ('idle','focused','drifting','distracted','away','paused','break')),
    reason TEXT CHECK (reason IN
        ('absent','phone','app','looking_away','looking_down','drowsy'))
) STRICT;

CREATE TABLE nudges (
    id INTEGER PRIMARY KEY,
    session_id INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    t_rel REAL NOT NULL,
    reason TEXT CHECK (reason IN
        ('absent','phone','app','looking_away','looking_down','drowsy')),
    level INTEGER CHECK (level IN (1,2,3)),
    suppressed INTEGER NOT NULL CHECK (suppressed IN (0,1)),
    detail TEXT
) STRICT;

CREATE TABLE category_time (
    session_id INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    category TEXT NOT NULL CHECK (category IN
        ('study','neutral','distracting','unknown','unavailable')),
    seconds REAL NOT NULL CHECK (seconds >= 0),
    PRIMARY KEY (session_id, category)
) STRICT;

CREATE TABLE window_titles (
    id INTEGER PRIMARY KEY,
    session_id INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    t_rel REAL NOT NULL,
    title TEXT NOT NULL
) STRICT;

CREATE INDEX idx_transitions_session ON transitions(session_id);
CREATE INDEX idx_nudges_session ON nudges(session_id);
CREATE INDEX idx_window_titles_session ON window_titles(session_id);
"""

_PRAGMA_WAL: Final = "PRAGMA journal_mode=WAL"
_PRAGMA_FK: Final = "PRAGMA foreign_keys=ON"
_PRAGMA_SYNC: Final = "PRAGMA synchronous=NORMAL"
_PRAGMA_BUSY: Final = "PRAGMA busy_timeout=5000"

_CREATE_VERSION: Final = "CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL)"
_SELECT_VERSION: Final = "SELECT version FROM schema_version"
_CLEAR_VERSION: Final = "DELETE FROM schema_version"
_SET_VERSION: Final = "INSERT INTO schema_version(version) VALUES (?)"
_BEGIN: Final = "BEGIN IMMEDIATE"
_COMMIT: Final = "COMMIT"
_ROLLBACK: Final = "ROLLBACK"


@dataclass(frozen=True, slots=True)
class Migration:
    version: int
    sql: str


MIGRATIONS: Final[tuple[Migration, ...]] = (Migration(1, _MIGRATION_1),)

DATA_TABLES: Final[tuple[str, ...]] = (
    "window_titles",
    "nudges",
    "transitions",
    "category_time",
    "sessions",
)


def connect(db_path: str) -> sqlite3.Connection:
    """Open the database with the pragmas the app relies on.

    WAL is asserted because it can silently fall back on some file systems, and
    the delete path reasons about WAL frames.
    """
    try:
        conn = sqlite3.connect(db_path, autocommit=True, detect_types=0)
    except sqlite3.Error as exc:
        raise StorageError("The database could not be opened.") from exc
    try:
        row = conn.execute(_PRAGMA_WAL).fetchone()
        if row is None or str(row[0]).lower() != "wal":
            raise StorageError(
                "The database does not support write-ahead logging. "
                "Choose a local data directory, not a network drive."
            )
        conn.execute(_PRAGMA_FK)
        conn.execute(_PRAGMA_SYNC)
        conn.execute(_PRAGMA_BUSY)
    except sqlite3.Error as exc:
        conn.close()
        raise StorageError("The database could not be configured.") from exc
    except StorageError:
        conn.close()
        raise
    return conn


def _readonly_uri(db_path: str) -> str:
    """Build a ``file:`` URI by hand; ``urllib`` is off limits in this package."""
    path = os.path.abspath(db_path).replace("\\", "/")
    if not path.startswith("/"):
        path = "/" + path
    for char, escape in (("%", "%25"), ("?", "%3f"), ("#", "%23")):
        path = path.replace(char, escape)
    return "file://" + path + "?mode=ro"


def connect_readonly(db_path: str) -> sqlite3.Connection:
    """Open an existing database without writing, migrating or creating anything.

    Raises ``MigrationError`` if the schema is newer or older than this code, and
    ``StorageError`` if the file is unreadable or not a Focus Tracker database.
    """
    try:
        conn = sqlite3.connect(_readonly_uri(db_path), uri=True, autocommit=True, detect_types=0)
    except sqlite3.Error as exc:
        raise StorageError("The database could not be opened.") from exc
    try:
        conn.execute(_PRAGMA_BUSY)
        row = conn.execute(_SELECT_VERSION).fetchone()
        found = int(row[0]) if row else 0
        latest = MIGRATIONS[-1].version
        if found > latest:
            raise MigrationError(
                "The database was written by a newer version of Focus Tracker. "
                "Update the app instead of opening this data."
            )
        if found < latest:
            raise MigrationError("The database is from an older version and needs upgrading first.")
    except sqlite3.Error as exc:
        conn.close()
        raise StorageError("The database could not be read. It may be damaged.") from exc
    except StorageError:
        conn.close()
        raise
    return conn


def schema_version(conn: sqlite3.Connection) -> int:
    """Current schema version, 0 for a database that has never been migrated."""
    conn.execute(_CREATE_VERSION)
    row = conn.execute(_SELECT_VERSION).fetchone()
    return int(row[0]) if row else 0


def migrate(conn: sqlite3.Connection, migrations: Sequence[Migration] = MIGRATIONS) -> int:
    """Apply pending migrations, each in its own transaction, and return the version."""
    try:
        current = schema_version(conn)
        latest = migrations[-1].version if migrations else 0
        if current > latest:
            raise MigrationError(
                "The database was written by a newer version of Focus Tracker. "
                "Update the app instead of opening this data."
            )
        for migration in migrations:
            if migration.version <= current:
                continue
            _apply(conn, migration)
            current = migration.version
            _log.info("Applied schema migration %d", migration.version)
    except sqlite3.Error as exc:
        raise MigrationError("The database schema could not be migrated.") from exc
    return current


def _apply(conn: sqlite3.Connection, migration: Migration) -> None:
    conn.execute(_BEGIN)
    try:
        conn.executescript(migration.sql)
        conn.execute(_CLEAR_VERSION)
        conn.execute(_SET_VERSION, (migration.version,))
        conn.execute(_COMMIT)
    except BaseException:
        if conn.in_transaction:
            conn.execute(_ROLLBACK)
        raise
