# ruff: noqa: PTH103, PTH110, PTH118, PTH208

from __future__ import annotations

import csv
import io
import json
import math
import os
from pathlib import Path

import pytest

from focus_tracker.core.model import EventKind
from focus_tracker.core.signals import AppCategory
from focus_tracker.storage import (
    ExportFormat,
    Repository,
    SessionRecord,
    Snapshot,
    StorageError,
    export_csv,
    export_json,
    write_export,
)
from focus_tracker.storage import export as export_module
from tests.unit.storage.conftest import SENTINEL_TITLE, scripted_events


@pytest.fixture
def titled_repo(tmp_data_dir: str) -> Repository:
    with Repository.open(tmp_data_dir, store_window_titles=True) as repo:
        for event in scripted_events():
            repo.handle(event)
            if event.kind is EventKind.SESSION_STARTED:
                repo.add_category_time(AppCategory.STUDY, 12.5)
                repo.record_window_title(event.t + 1, SENTINEL_TITLE)
        yield repo  # type: ignore[misc]


def test_json_round_trips_the_snapshot(titled_repo: Repository) -> None:
    snap = titled_repo.snapshot()
    out = io.StringIO()
    export_json(snap, out, exported_wall=5.0)
    doc = json.loads(out.getvalue())
    assert doc["format_version"] == 1
    assert doc["exported_wall"] == 5.0
    (session,) = doc["sessions"]
    assert session["started_wall"] == snap.sessions[0].started_wall
    assert session["duration_s"] == 60.0
    assert [t["to_state"] for t in session["transitions"]] == ["focused", "drifting", "idle"]
    assert [n["suppressed"] for n in session["nudges"]] == [False, True]
    assert session["nudges"][0]["level"] == 1
    assert session["category_time"] == {"study": 12.5}
    assert "window_titles" not in doc


def test_json_stamps_the_current_time_by_default(repo: Repository) -> None:
    out = io.StringIO()
    export_json(repo.snapshot(), out)
    doc = json.loads(out.getvalue())
    assert doc["sessions"] == []
    assert doc["exported_wall"] > 0


def test_csv_round_trips_the_snapshot(titled_repo: Repository) -> None:
    out = io.StringIO()
    export_csv(titled_repo.snapshot(), out)
    rows = list(csv.DictReader(io.StringIO(out.getvalue())))
    kinds = [r["record_type"] for r in rows]
    assert kinds == ["session"] + ["transition"] * 3 + ["nudge"] * 2 + ["category_time"]
    assert "title" not in rows[0]
    nudge = rows[4]
    assert (nudge["reason"], nudge["level"], nudge["suppressed"]) == ("phone", "1", "0")
    assert rows[-1]["category"] == "study" and float(rows[-1]["seconds"]) == 12.5
    assert rows[0]["ended_wall"] != ""
    assert rows[1]["from_state"] == "idle" and rows[1]["reason"] == ""


@pytest.mark.parametrize("fmt", list(ExportFormat))
def test_default_export_never_contains_window_titles(
    titled_repo: Repository, tmp_path: Path, fmt: ExportFormat
) -> None:
    out_path = os.path.join(str(tmp_path), f"out.{fmt.value}")
    write_export(titled_repo.snapshot(), fmt, out_path)
    data = Path(out_path).read_bytes()
    assert SENTINEL_TITLE.encode("utf-8") not in data
    assert SENTINEL_TITLE.encode("utf-16-le") not in data


@pytest.mark.parametrize("fmt", list(ExportFormat))
def test_titles_appear_only_when_explicitly_included(
    titled_repo: Repository, tmp_path: Path, fmt: ExportFormat
) -> None:
    out_path = os.path.join(str(tmp_path), f"out.{fmt.value}")
    write_export(titled_repo.snapshot(include_titles=True), fmt, out_path)
    assert SENTINEL_TITLE.encode("utf-8") in Path(out_path).read_bytes()


def test_csv_with_titles_adds_a_title_column(titled_repo: Repository) -> None:
    out = io.StringIO()
    export_csv(titled_repo.snapshot(include_titles=True), out)
    rows = list(csv.DictReader(io.StringIO(out.getvalue())))
    assert rows[-1]["record_type"] == "window_title"
    assert rows[-1]["title"] == SENTINEL_TITLE


def test_json_with_titles_has_a_window_titles_key(titled_repo: Repository) -> None:
    out = io.StringIO()
    export_json(titled_repo.snapshot(include_titles=True), out)
    assert json.loads(out.getvalue())["window_titles"][0]["title"] == SENTINEL_TITLE


def test_existing_output_is_kept_without_force(repo: Repository, tmp_path: Path) -> None:
    target = Path(tmp_path) / "out.json"
    target.write_text("keep me", encoding="utf-8")
    with pytest.raises(StorageError, match="--force"):
        write_export(repo.snapshot(), ExportFormat.JSON, str(target))
    assert target.read_text(encoding="utf-8") == "keep me"
    assert not (Path(tmp_path) / "out.json.tmp").exists()


def test_force_replaces_the_existing_output(repo: Repository, tmp_path: Path) -> None:
    target = Path(tmp_path) / "out.json"
    target.write_text("old", encoding="utf-8")
    write_export(repo.snapshot(), ExportFormat.JSON, str(target), force=True)
    assert json.loads(target.read_text(encoding="utf-8"))["sessions"] == []
    assert not (Path(tmp_path) / "out.json.tmp").exists()


def test_unwritable_output_is_a_storage_error_and_leaves_no_temp(
    repo: Repository, tmp_path: Path
) -> None:
    target = os.path.join(str(tmp_path), "missing-dir", "out.json")
    with pytest.raises(StorageError):
        write_export(repo.snapshot(), ExportFormat.JSON, target)
    assert not os.path.exists(target + ".tmp")


@pytest.fixture
def out_dir(tmp_path: Path) -> str:
    """A directory holding nothing but what an export leaves behind."""
    directory = os.path.join(str(tmp_path), "out")
    os.makedirs(directory)
    return directory


def _snapshot_with(started_wall: float) -> Snapshot:
    return Snapshot((SessionRecord(1, started_wall, None, None),), (), (), (), ())


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
def test_json_refuses_non_finite_numbers(bad: float) -> None:
    with pytest.raises(ValueError, match="JSON compliant"):
        export_json(_snapshot_with(bad), io.StringIO())


def test_non_finite_data_is_a_storage_error_and_leaves_nothing(out_dir: str) -> None:
    target = os.path.join(out_dir, "out.json")
    with pytest.raises(StorageError, match="non-finite"):
        write_export(_snapshot_with(math.nan), ExportFormat.JSON, target)
    assert os.listdir(out_dir) == []


def test_temp_file_is_exclusive_and_named_with_the_export_prefix(
    repo: Repository, out_dir: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[list[str]] = []
    real_fsync = os.fsync

    def spy(fd: int) -> None:
        seen.append(os.listdir(out_dir))
        real_fsync(fd)

    monkeypatch.setattr(os, "fsync", spy)
    write_export(repo.snapshot(), ExportFormat.JSON, os.path.join(out_dir, "out.json"))
    assert [n.startswith(".focus-export-") for n in seen[0]] == [True]
    assert os.listdir(out_dir) == ["out.json"]


def test_a_planted_temp_name_is_never_reused(
    repo: Repository, out_dir: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    names = iter([b"\x00" * 8, b"\x01" * 8])
    monkeypatch.setattr(os, "urandom", lambda _: next(names))
    planted = Path(out_dir) / (".focus-export-" + "00" * 8)
    planted.write_text("planted", encoding="utf-8")
    write_export(repo.snapshot(), ExportFormat.JSON, os.path.join(out_dir, "out.json"))
    assert planted.read_text(encoding="utf-8") == "planted"


def test_temp_names_that_keep_colliding_are_a_storage_error(
    repo: Repository, out_dir: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(os, "urandom", lambda _: b"\x00" * 8)
    (Path(out_dir) / (".focus-export-" + "00" * 8)).write_text("planted", encoding="utf-8")
    with pytest.raises(StorageError):
        write_export(repo.snapshot(), ExportFormat.JSON, os.path.join(out_dir, "out.json"))


def test_the_temp_file_is_removed_when_the_writer_is_interrupted(
    repo: Repository, out_dir: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    def interrupted(*_: object, **__: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(export_module, "export_json", interrupted)
    with pytest.raises(KeyboardInterrupt):
        write_export(repo.snapshot(), ExportFormat.JSON, os.path.join(out_dir, "out.json"))
    assert os.listdir(out_dir) == []


def test_a_file_that_appears_after_the_early_check_is_not_overwritten(
    repo: Repository, out_dir: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = Path(out_dir) / "out.json"
    target.write_text("late arrival", encoding="utf-8")
    real_exists = os.path.exists
    calls: list[str] = []

    def exists_once_false(path: str) -> bool:
        calls.append(path)
        return False if len(calls) == 1 else real_exists(path)

    monkeypatch.setattr(os.path, "exists", exists_once_false)
    with pytest.raises(StorageError, match="--force"):
        write_export(repo.snapshot(), ExportFormat.JSON, str(target))
    assert target.read_text(encoding="utf-8") == "late arrival"
    assert os.listdir(out_dir) == ["out.json"]


def test_without_hard_links_the_fallback_still_publishes(
    repo: Repository, out_dir: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_links(*_: object, **__: object) -> None:
        raise PermissionError

    monkeypatch.setattr(os, "link", no_links)
    target = os.path.join(out_dir, "out.json")
    write_export(repo.snapshot(), ExportFormat.JSON, target)
    assert json.loads(Path(target).read_text(encoding="utf-8"))["sessions"] == []
    assert os.listdir(out_dir) == ["out.json"]


def test_the_fallback_rechecks_before_replacing(
    repo: Repository, out_dir: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = Path(out_dir) / "out.json"
    target.write_text("late arrival", encoding="utf-8")
    real_exists = os.path.exists
    calls: list[str] = []

    def exists_once_false(path: str) -> bool:
        calls.append(path)
        return False if len(calls) == 1 else real_exists(path)

    def no_links(*_: object, **__: object) -> None:
        raise PermissionError

    monkeypatch.setattr(os.path, "exists", exists_once_false)
    monkeypatch.setattr(os, "link", no_links)
    with pytest.raises(StorageError, match="--force"):
        write_export(repo.snapshot(), ExportFormat.JSON, str(target))
    assert target.read_text(encoding="utf-8") == "late arrival"
    assert os.listdir(out_dir) == ["out.json"]
