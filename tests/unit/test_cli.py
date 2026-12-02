"""Specification of the command line: real export and reset, stub run, bench and verify."""

import csv
import io
import json
import logging
import os
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from focus_tracker import __version__
from focus_tracker.cli import EXIT_ERROR, EXIT_OK, main
from focus_tracker.core.model import Event, EventKind, Level, Reason, State
from focus_tracker.core.signals import AppCategory
from focus_tracker.storage import DB_FILENAME, ENV_OVERRIDE, LOG_FILENAME, Repository

SENTINEL = "SENTINEL-TITLE-7f3a"


@pytest.fixture
def data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    directory = tmp_path / "data"
    monkeypatch.setenv(ENV_OVERRIDE, str(directory))
    return directory


@pytest.fixture
def populated(data_dir: Path) -> Path:
    """A data dir holding one finished session, a nudge, category time and a stored title."""
    with Repository.open(str(data_dir), store_window_titles=True) as repo:
        repo.handle(Event(t=100.0, kind=EventKind.SESSION_STARTED))
        repo.handle(
            Event(
                t=110.0,
                kind=EventKind.TRANSITION,
                from_state=State.FOCUSED,
                to_state=State.DISTRACTED,
                reason=Reason.PHONE,
            )
        )
        repo.handle(Event(t=111.0, kind=EventKind.NUDGE, reason=Reason.PHONE, level=Level.CUE))
        repo.add_category_time(AppCategory.STUDY, 42.0)
        repo.record_window_title(112.0, SENTINEL)
        repo.handle(Event(t=120.0, kind=EventKind.SESSION_ENDED))
    return data_dir


def _counts(directory: Path) -> dict[str, int]:
    with Repository.open(str(directory)) as repo:
        return dict(repo.row_counts())


def test_version_flag_prints_package_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert __version__ in capsys.readouterr().out


def test_unknown_subcommand_exits_nonzero() -> None:
    with pytest.raises(SystemExit) as exc:
        main(["frobnicate"])
    assert exc.value.code != 0


def test_missing_subcommand_exits_nonzero() -> None:
    with pytest.raises(SystemExit) as exc:
        main([])
    assert exc.value.code != 0


def test_run_passes_its_remaining_options_to_the_desktop_app(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import focus_tracker.ui.app as app

    seen: list[list[str]] = []
    monkeypatch.setattr(app, "main", lambda argv: seen.append(list(argv)) or 7)
    assert main(["run", "--theme", "dark"]) == 7
    assert seen == [["--theme", "dark"]]


def test_bench_runs_the_chosen_tier_for_the_given_seconds(
    monkeypatch: pytest.MonkeyPatch, data_dir: Path
) -> None:
    import focus_tracker.bench as bench
    from focus_tracker.core.tiers import Tier

    calls: list[tuple[str, float, object]] = []
    monkeypatch.setattr(bench, "run_bench", lambda m, s, t: calls.append((m, s, t)) or [])
    assert main(["bench", "--models-dir", "m", "--seconds", "2", "--tier", "eco"]) == EXIT_OK
    assert calls == [("m", 2.0, Tier.ECO)]
    assert not data_dir.exists()


def test_bench_rejects_a_non_positive_duration(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["bench", "--seconds", "0"]) == EXIT_ERROR
    assert "--seconds" in capsys.readouterr().err


def test_export_json_writes_parsable_file_without_titles(
    populated: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "out.json"
    assert main(["export", "--format", "json", "--out", str(out)]) == EXIT_OK
    document = json.loads(out.read_text(encoding="utf-8"))
    assert len(document["sessions"]) == 1
    assert document["sessions"][0]["category_time"] == {"study": 42.0}
    assert SENTINEL not in out.read_text(encoding="utf-8")
    assert capsys.readouterr().out == ""


def test_export_csv_writes_parsable_file_without_titles(populated: Path, tmp_path: Path) -> None:
    out = tmp_path / "out.csv"
    assert main(["export", "--format", "csv", "--out", str(out)]) == EXIT_OK
    text = out.read_text(encoding="utf-8")
    rows = list(csv.DictReader(io.StringIO(text)))
    assert {row["record_type"] for row in rows} >= {"session", "transition", "nudge"}
    assert SENTINEL not in text


def test_export_of_a_database_without_sessions_has_an_empty_list(
    data_dir: Path, tmp_path: Path
) -> None:
    with Repository.open(str(data_dir)):
        pass
    out = tmp_path / "empty.json"
    assert main(["export", "--format", "json", "--out", str(out)]) == EXIT_OK
    assert json.loads(out.read_text(encoding="utf-8"))["sessions"] == []


def test_export_without_a_database_creates_nothing(
    data_dir: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "x.json"
    assert main(["export", "--format", "json", "--out", str(out)]) == EXIT_ERROR
    assert "No data recorded yet; nothing to export." in capsys.readouterr().err
    assert not data_dir.exists()
    assert not out.exists()


def test_export_with_a_data_dir_but_no_database_does_not_create_one(
    data_dir: Path, tmp_path: Path
) -> None:
    data_dir.mkdir()
    assert main(["export", "--format", "csv", "--out", str(tmp_path / "x.csv")]) == EXIT_ERROR
    assert list(data_dir.iterdir()) == []


def test_export_refuses_a_database_from_a_newer_version(
    populated: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    db = populated / DB_FILENAME
    connection = sqlite3.connect(db)
    connection.execute("UPDATE schema_version SET version = 99")
    connection.commit()
    connection.close()
    before = db.read_bytes()
    out = tmp_path / "x.json"
    assert main(["export", "--format", "json", "--out", str(out)]) == EXIT_ERROR
    err = capsys.readouterr().err
    assert "newer" in err
    assert len(err.strip().splitlines()) == 1
    assert db.read_bytes() == before
    assert not out.exists()


def test_export_does_not_modify_the_database(populated: Path, tmp_path: Path) -> None:
    before = (populated / DB_FILENAME).read_bytes()
    assert main(["export", "--format", "json", "--out", str(tmp_path / "o.json")]) == EXIT_OK
    assert (populated / DB_FILENAME).read_bytes() == before


def test_export_configures_logging_before_opening_the_database(
    populated: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    attached: list[int] = []
    real_open = Repository.open_readonly

    def spy(data_dir: str) -> Repository:
        attached.append(len(logging.getLogger("focus_tracker").handlers))
        return real_open(data_dir)

    monkeypatch.setattr(Repository, "open_readonly", spy)
    main(["export", "--format", "json", "--out", str(tmp_path / "o.json")])
    assert attached == [1]


def test_export_reports_only_a_row_count(
    populated: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    main(["export", "--format", "json", "--out", str(tmp_path / "o.json")])
    err = capsys.readouterr().err
    assert "wrote 4 rows" in err
    assert str(tmp_path) not in err


def test_export_refuses_to_overwrite_without_force(
    populated: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "keep.json"
    out.write_text("precious", encoding="utf-8")
    assert main(["export", "--format", "json", "--out", str(out)]) == EXIT_ERROR
    assert out.read_text(encoding="utf-8") == "precious"
    err = capsys.readouterr().err
    assert "--force" in err
    assert "Traceback" not in err
    assert not Path(str(out) + ".tmp").exists()


def test_export_replaces_existing_file_with_force(populated: Path, tmp_path: Path) -> None:
    out = tmp_path / "replace.json"
    out.write_text("old", encoding="utf-8")
    assert main(["export", "--format", "json", "--out", str(out), "--force"]) == EXIT_OK
    assert "sessions" in json.loads(out.read_text(encoding="utf-8"))


def test_export_to_missing_directory_fails_with_one_line(
    populated: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "no-such-dir" / "x.json"
    assert main(["export", "--format", "json", "--out", str(out)]) == EXIT_ERROR
    err = capsys.readouterr().err
    assert err.startswith("focus-tracker export:")
    assert len(err.strip().splitlines()) == 1


def test_export_rejects_unknown_format() -> None:
    with pytest.raises(SystemExit) as exc:
        main(["export", "--format", "xml", "--out", "x"])
    assert exc.value.code == 2


def test_export_requires_out() -> None:
    with pytest.raises(SystemExit) as exc:
        main(["export", "--format", "json"])
    assert exc.value.code == 2


def test_reset_without_yes_refuses_and_keeps_rows(
    populated: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    before = _counts(populated)
    assert main(["reset"]) == EXIT_ERROR
    assert "--yes" in capsys.readouterr().err
    assert _counts(populated) == before
    assert before["sessions"] == 1


def test_reset_with_yes_leaves_zero_rows(populated: Path) -> None:
    assert main(["reset", "--yes"]) == EXIT_OK
    assert set(_counts(populated).values()) == {0}


def test_reset_removes_log_files(populated: Path, tmp_path: Path) -> None:
    main(["export", "--format", "json", "--out", str(tmp_path / "o.json")])
    (populated / (LOG_FILENAME + ".1")).write_text("rotated", encoding="utf-8")
    assert (populated / LOG_FILENAME).exists()
    assert main(["reset", "--yes"]) == EXIT_OK
    assert [p.name for p in populated.iterdir() if p.name.startswith(LOG_FILENAME)] == []
    assert (populated / DB_FILENAME).exists()


def test_cli_leaves_no_log_handler_attached(populated: Path, tmp_path: Path) -> None:
    main(["export", "--format", "json", "--out", str(tmp_path / "o.json")])
    assert logging.getLogger("focus_tracker").handlers == []


def test_relative_data_dir_fails_with_one_line_and_no_traceback(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    monkeypatch.setenv(ENV_OVERRIDE, "relative/dir")
    assert main(["export", "--format", "json", "--out", str(tmp_path / "x.json")]) == EXIT_ERROR
    err = capsys.readouterr().err
    assert len(err.strip().splitlines()) == 1
    assert "Traceback" not in err


def test_reset_with_nothing_present_says_so_and_creates_nothing(
    data_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["reset", "--yes"]) == EXIT_OK
    assert "Nothing to delete." in capsys.readouterr().err
    assert not data_dir.exists()


def test_reset_of_an_empty_data_dir_creates_no_database(data_dir: Path) -> None:
    data_dir.mkdir()
    assert main(["reset", "--yes"]) == EXIT_OK
    assert list(data_dir.iterdir()) == []


def test_reset_with_only_log_files_removes_them_and_creates_no_database(data_dir: Path) -> None:
    data_dir.mkdir()
    (data_dir / LOG_FILENAME).write_text("old", encoding="utf-8")
    assert main(["reset", "--yes"]) == EXIT_OK
    assert list(data_dir.iterdir()) == []


def test_reset_closes_its_log_handler_so_the_log_can_be_deleted(populated: Path) -> None:
    assert main(["reset", "--yes"]) == EXIT_OK
    assert not (populated / LOG_FILENAME).exists()
    assert logging.getLogger("focus_tracker").handlers == []


def test_reset_configures_logging_before_opening_the_database(
    populated: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    attached: list[int] = []
    real_open = Repository.open

    def spy(data_dir: str | None = None, **kw: Any) -> Repository:
        attached.append(len(logging.getLogger("focus_tracker").handlers))
        return real_open(data_dir, **kw)

    monkeypatch.setattr(Repository, "open", spy)
    assert main(["reset", "--yes"]) == EXIT_OK
    assert attached == [1]


def _leftovers(directory: Path) -> list[str]:
    return sorted(p.name for p in directory.iterdir())


def _plant_side_files(directory: Path) -> None:
    for suffix in ("-wal", "-shm", "-journal"):
        (directory / (DB_FILENAME + suffix)).write_bytes(b"residue")
    (directory / LOG_FILENAME).write_text("log", encoding="utf-8")
    (directory / "unrelated.txt").write_text("mine", encoding="utf-8")


def test_reset_deletes_a_database_from_a_newer_version(populated: Path) -> None:
    connection = sqlite3.connect(populated / DB_FILENAME)
    connection.execute("UPDATE schema_version SET version = 99")
    connection.commit()
    connection.close()
    _plant_side_files(populated)
    assert main(["reset", "--yes"]) == EXIT_OK
    assert _leftovers(populated) == ["unrelated.txt"]


def test_reset_deletes_a_corrupt_database(data_dir: Path) -> None:
    data_dir.mkdir()
    (data_dir / DB_FILENAME).write_bytes(b"garbage-bytes" * 500)
    _plant_side_files(data_dir)
    assert main(["reset", "--yes"]) == EXIT_OK
    assert _leftovers(data_dir) == ["unrelated.txt"]


def test_reset_names_files_it_cannot_remove_by_basename_only(
    data_dir: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    data_dir.mkdir()
    (data_dir / DB_FILENAME).write_bytes(b"garbage" * 100)
    real_remove = os.remove

    def locked(path: str) -> None:
        if str(path).endswith(DB_FILENAME):
            raise PermissionError(str(path))
        real_remove(path)

    monkeypatch.setattr(os, "remove", locked)
    assert main(["reset", "--yes"]) == EXIT_ERROR
    err = capsys.readouterr().err
    assert DB_FILENAME in err
    assert str(data_dir) not in err
    assert len(err.strip().splitlines()) == 1
    assert _leftovers(data_dir) == [DB_FILENAME]


def test_eval_prints_a_markdown_table_for_the_synthetic_fixture(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["eval", "tests/fixtures/eval/synthetic_labels.toml"]) == EXIT_OK
    assert "| focused |" in capsys.readouterr().out


def test_eval_reports_a_missing_labels_file_in_one_line(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["eval", "no-such-labels.toml"]) == EXIT_ERROR
    assert capsys.readouterr().err.startswith("focus-tracker eval:")
