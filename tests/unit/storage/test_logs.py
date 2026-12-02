# ruff: noqa: PTH103, PTH118, PTH119, PTH202, PTH208

from __future__ import annotations

import logging
import os
from collections.abc import Iterator
from enum import Enum
from pathlib import Path

import pytest

from focus_tracker.core.model import EventKind, Reason
from focus_tracker.core.signals import AppCategory
from focus_tracker.storage import (
    ExportFormat,
    RedactingFilter,
    Repository,
    SizeRotatingFileHandler,
    configure_logging,
    log_files,
    write_export,
)
from tests.unit.storage.conftest import SENTINEL_TITLE, scripted_events


@pytest.fixture
def clean_logger() -> Iterator[logging.Logger]:
    logger = logging.getLogger("focus_tracker")
    before = list(logger.handlers)
    level = logger.level
    yield logger
    for handler in list(logger.handlers):
        if handler not in before:
            logger.removeHandler(handler)
            handler.close()
    logger.setLevel(level)


def _record(msg: str, *args: object) -> logging.LogRecord:
    return logging.LogRecord("t", logging.INFO, __file__, 1, msg, args, None)


def test_rotation_keeps_at_most_the_configured_backups(tmp_path: Path) -> None:
    path = os.path.join(str(tmp_path), "app.log")
    handler = SizeRotatingFileHandler(path, max_bytes=200, backups=2)
    handler.setFormatter(logging.Formatter("%(message)s"))
    try:
        for i in range(60):
            handler.handle(_record("line %d %s", i, "x" * 20))
    finally:
        handler.close()
    names = sorted(os.listdir(str(tmp_path)))
    assert names == ["app.log", "app.log.1", "app.log.2"]
    assert all(os.path.getsize(os.path.join(str(tmp_path), n)) <= 200 for n in names)


def test_zero_backups_discards_the_old_file(tmp_path: Path) -> None:
    path = os.path.join(str(tmp_path), "app.log")
    handler = SizeRotatingFileHandler(path, max_bytes=100, backups=0)
    handler.setFormatter(logging.Formatter("%(message)s"))
    try:
        for i in range(30):
            handler.handle(_record("line %d %s", i, "x" * 20))
    finally:
        handler.close()
    assert os.listdir(str(tmp_path)) == ["app.log"]


def test_redacting_filter_replaces_long_and_path_like_strings() -> None:
    record = _record("%s %s %s %d", "a" * 65, "C:\\Users\\me\\x", "/home/me/x", 7)
    assert RedactingFilter().filter(record)
    assert record.getMessage() == "<redacted> <redacted> <redacted> 7"


def test_redacting_filter_redacts_a_short_window_title() -> None:
    record = _record("Focused on %s", "Inbox")
    RedactingFilter().filter(record)
    assert record.getMessage() == "Focused on <redacted>"


class _Color(Enum):
    RED = 1


def test_redacting_filter_lets_numbers_booleans_none_and_enums_through() -> None:
    record = _record("%s %s %s %s %s %s", 3, 2.5, True, None, Reason.PHONE, _Color.RED)
    RedactingFilter().filter(record)
    assert record.getMessage() == "3 2.5 True None phone _Color.RED"


def test_redacting_filter_redacts_other_object_types() -> None:
    record = _record("%s %s %s", ["Inbox"], ("Inbox",), b"Inbox")
    RedactingFilter().filter(record)
    assert record.getMessage() == "<redacted> <redacted> <redacted>"


def test_redacting_filter_handles_mappings() -> None:
    mapped = logging.LogRecord("t", logging.INFO, __file__, 1, "%(p)s %(n)d", None, None)
    mapped.args = {"p": "Inbox", "n": 4}
    RedactingFilter().filter(mapped)
    assert mapped.getMessage() == "<redacted> 4"


def test_redacting_filter_replaces_a_non_string_message() -> None:
    record = logging.LogRecord("t", logging.INFO, __file__, 1, ["Inbox"], None, None)
    RedactingFilter().filter(record)
    assert record.getMessage() == "<redacted>"


def test_redacting_filter_replaces_a_message_with_unsupported_args() -> None:
    record = logging.LogRecord("t", logging.INFO, __file__, 1, "Inbox", None, None)
    record.args = "Inbox"  # type: ignore[assignment]
    RedactingFilter().filter(record)
    assert record.getMessage() == "<redacted>"


def test_exceptions_are_logged_as_their_type_name_only(tmp_path: Path) -> None:
    path = os.path.join(str(tmp_path), "exc.log")
    handler = SizeRotatingFileHandler(path)
    handler.addFilter(RedactingFilter())
    handler.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
    logger = logging.getLogger("focus_tracker.test_exc")
    logger.addHandler(handler)
    try:
        try:
            raise ValueError(f"cannot open {SENTINEL_TITLE}")
        except ValueError:
            logger.exception("Operation failed")
    finally:
        logger.removeHandler(handler)
        handler.close()
    text = Path(path).read_text(encoding="utf-8")
    assert "Operation failed" in text
    assert "ValueError" in text
    assert SENTINEL_TITLE not in text
    assert "Traceback" not in text
    assert "test_logs.py" not in text


def test_configure_logging_is_idempotent(tmp_path: Path, clean_logger: logging.Logger) -> None:
    first = configure_logging(str(tmp_path))
    second = configure_logging(str(tmp_path))
    assert first is second
    assert clean_logger.handlers.count(first) == 1


def test_log_files_lists_only_this_apps_logs(tmp_path: Path) -> None:
    for name in ("focus-tracker.log", "focus-tracker.log.1", "other.txt"):
        (tmp_path / name).write_text("x", encoding="utf-8")
    listed = [os.path.basename(p) for p in log_files(str(tmp_path))]
    assert listed == ["focus-tracker.log", "focus-tracker.log.1"]
    assert log_files(os.path.join(str(tmp_path), "absent")) == []


def test_logs_contain_neither_titles_nor_paths(
    tmp_path: Path, clean_logger: logging.Logger
) -> None:
    data_dir = os.path.join(str(tmp_path), "data")
    os.makedirs(data_dir)
    handler = configure_logging(data_dir, logging.DEBUG)
    with Repository.open(data_dir, store_window_titles=True) as repo:
        for event in scripted_events():
            repo.handle(event)
            if event.kind is EventKind.SESSION_STARTED:
                repo.add_category_time(AppCategory.STUDY, 1.0)
                repo.record_window_title(event.t, SENTINEL_TITLE)
        write_export(
            repo.snapshot(include_titles=True),
            ExportFormat.JSON,
            os.path.join(str(tmp_path), "out.json"),
        )
        repo.delete_all()
    handler.flush()
    files = log_files(data_dir)
    assert files
    combined = ""
    for name in files:
        text = Path(name).read_text(encoding="utf-8")
        assert SENTINEL_TITLE not in text
        assert str(tmp_path) not in text
        combined += text
    assert "Export written in format json" in combined
    assert "<redacted>" not in combined
