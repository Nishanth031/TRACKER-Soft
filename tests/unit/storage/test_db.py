# ruff: noqa: PTH103, PTH118

from __future__ import annotations

import os
import sqlite3
from collections.abc import Iterator

import pytest

from focus_tracker.storage import MIGRATIONS, Migration, MigrationError, StorageError
from focus_tracker.storage.db import connect, migrate, schema_version


@pytest.fixture
def conn(tmp_data_dir: str) -> Iterator[sqlite3.Connection]:
    os.makedirs(tmp_data_dir)
    connection = connect(os.path.join(tmp_data_dir, "t.sqlite3"))
    yield connection
    connection.close()


def _dump(conn: sqlite3.Connection) -> list[tuple[str, str]]:
    return conn.execute("SELECT name, sql FROM sqlite_master ORDER BY name").fetchall()


def test_migration_versions_are_contiguous_from_one() -> None:
    assert [m.version for m in MIGRATIONS] == list(range(1, len(MIGRATIONS) + 1))


def test_migrating_an_empty_database_creates_every_table(conn: sqlite3.Connection) -> None:
    assert migrate(conn) == len(MIGRATIONS)
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {
        "schema_version",
        "sessions",
        "transitions",
        "nudges",
        "category_time",
        "window_titles",
    } <= tables


def test_migrating_twice_changes_nothing(conn: sqlite3.Connection) -> None:
    migrate(conn)
    before = _dump(conn)
    assert migrate(conn) == len(MIGRATIONS)
    assert _dump(conn) == before


def test_a_database_from_the_future_is_refused(conn: sqlite3.Connection) -> None:
    migrate(conn)
    conn.execute("UPDATE schema_version SET version = ?", (len(MIGRATIONS) + 5,))
    with pytest.raises(MigrationError):
        migrate(conn)


def test_a_failing_migration_rolls_back_completely(conn: sqlite3.Connection) -> None:
    migrate(conn)
    before = _dump(conn)
    bad = Migration(len(MIGRATIONS) + 1, "CREATE TABLE partial (x); CREATE TABLE partial (x);")
    with pytest.raises(MigrationError):
        migrate(conn, (*MIGRATIONS, bad))
    assert schema_version(conn) == len(MIGRATIONS)
    assert _dump(conn) == before
    assert not conn.in_transaction


def test_wal_mode_is_active_and_survives_reopening(tmp_data_dir: str) -> None:
    os.makedirs(tmp_data_dir)
    path = os.path.join(tmp_data_dir, "t.sqlite3")
    for _ in range(2):
        c = connect(path)
        try:
            assert c.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        finally:
            c.close()


def test_foreign_keys_are_enforced(conn: sqlite3.Connection) -> None:
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1


def test_connect_rejects_an_unopenable_path(tmp_data_dir: str) -> None:
    with pytest.raises(StorageError):
        connect(os.path.join(tmp_data_dir, "missing", "t.sqlite3"))


def test_connect_requires_wal(monkeypatch: pytest.MonkeyPatch, tmp_data_dir: str) -> None:
    real_connect = sqlite3.connect

    def memory_connect(_: str, **kw: bool) -> sqlite3.Connection:
        return real_connect(":memory:", **kw)  # type: ignore[arg-type]

    monkeypatch.setattr(sqlite3, "connect", memory_connect)
    with pytest.raises(StorageError, match="write-ahead"):
        connect(os.path.join(tmp_data_dir, "memory.sqlite3"))


def test_check_constraints_reject_unknown_enum_text(conn: sqlite3.Connection) -> None:
    migrate(conn)
    conn.execute("INSERT INTO sessions(started_wall, t0) VALUES (1.0, 0.0)")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO transitions(session_id, t_rel, to_state) VALUES (1, 0.0, 'nope')")
