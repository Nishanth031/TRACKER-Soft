# ruff: noqa: PTH110, PTH118

from __future__ import annotations

import os
from pathlib import Path

from focus_tracker.core.model import EventKind
from focus_tracker.core.signals import AppCategory
from focus_tracker.storage import DB_FILENAME, Repository
from tests.unit.storage.conftest import SENTINEL_TITLE, scripted_events


def _populate(repo: Repository) -> None:
    for event in scripted_events():
        repo.handle(event)
        if event.kind is EventKind.SESSION_STARTED:
            repo.add_category_time(AppCategory.STUDY, 3.0)
            repo.record_window_title(event.t + 1, SENTINEL_TITLE)


def _table_names(repo: Repository) -> list[str]:
    rows = repo._conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    return [r[0] for r in rows if not r[0].startswith("sqlite_")]


def _count(repo: Repository, table: str) -> int:
    return int(repo._conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])  # noqa: S608


def test_delete_all_leaves_no_rows_in_any_table(tmp_data_dir: str) -> None:
    with Repository.open(tmp_data_dir, store_window_titles=True) as repo:
        _populate(repo)
        assert sum(repo.row_counts().values()) > 0
        repo.delete_all()
        for table in _table_names(repo):
            if table != "schema_version":
                assert _count(repo, table) == 0, table
        assert all(n == 0 for n in repo.row_counts().values())


def test_delete_all_removes_content_from_every_database_file(tmp_data_dir: str) -> None:
    repo = Repository.open(tmp_data_dir, store_window_titles=True)
    _populate(repo)
    repo.delete_all()
    repo.close()
    for name in (DB_FILENAME, DB_FILENAME + "-wal", DB_FILENAME + "-shm"):
        path = Path(tmp_data_dir) / name
        if path.exists():
            data = path.read_bytes()
            assert SENTINEL_TITLE.encode("utf-8") not in data, name
            assert SENTINEL_TITLE.encode("utf-16-le") not in data, name


def test_delete_all_keeps_the_schema_version(tmp_data_dir: str) -> None:
    with Repository.open(tmp_data_dir) as repo:
        _populate(repo)
        repo.delete_all()
        version = repo._conn.execute("SELECT version FROM schema_version").fetchall()
        assert len(version) == 1


def test_repository_is_usable_after_delete_all(tmp_data_dir: str) -> None:
    with Repository.open(tmp_data_dir) as repo:
        _populate(repo)
        repo.delete_all()
        assert repo.current_session_id is None
        _populate(repo)
        assert repo.row_counts()["sessions"] == 1
        assert os.path.exists(os.path.join(tmp_data_dir, DB_FILENAME))
