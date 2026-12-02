"""The calibration file is versioned, survives a round trip and refuses anything untrustworthy."""

from __future__ import annotations

import json
import os

import pytest

from focus_tracker.core.calibration import Calibration
from focus_tracker.storage.calibration_store import (
    CALIBRATION_FILENAME,
    CALIBRATION_VERSION,
    delete_calibration,
    load_calibration,
    save_calibration,
)
from focus_tracker.storage.errors import StorageError

CAL = Calibration(4.5, -2.0, 0.31, -32.0, True)


def write_raw(data_dir: str, text: str) -> None:
    os.makedirs(data_dir, exist_ok=True)
    with open(os.path.join(data_dir, CALIBRATION_FILENAME), "w", encoding="utf-8") as handle:
        handle.write(text)


def test_a_saved_calibration_loads_back_equal(tmp_data_dir: str) -> None:
    save_calibration(tmp_data_dir, CAL)
    assert load_calibration(tmp_data_dir) == CAL


def test_a_calibration_without_a_phone_position_round_trips(tmp_data_dir: str) -> None:
    cal = Calibration(0.0, 0.0, 0.3, None, True)
    save_calibration(tmp_data_dir, cal)
    assert load_calibration(tmp_data_dir) == cal


def test_loading_with_no_file_returns_none(tmp_data_dir: str) -> None:
    assert load_calibration(tmp_data_dir) is None


def test_the_file_carries_a_version(tmp_data_dir: str) -> None:
    save_calibration(tmp_data_dir, CAL)
    with open(os.path.join(tmp_data_dir, CALIBRATION_FILENAME), encoding="utf-8") as handle:
        assert json.load(handle)["version"] == CALIBRATION_VERSION


def test_saving_again_replaces_the_previous_calibration(tmp_data_dir: str) -> None:
    save_calibration(tmp_data_dir, CAL)
    newer = Calibration(1.0, 1.0, 0.3, None, True)
    save_calibration(tmp_data_dir, newer)
    assert load_calibration(tmp_data_dir) == newer
    assert os.listdir(tmp_data_dir) == [CALIBRATION_FILENAME]


def test_an_unknown_version_is_refused(tmp_data_dir: str) -> None:
    write_raw(tmp_data_dir, json.dumps({"version": 99, "calibration": CAL.to_dict()}))
    with pytest.raises(StorageError, match="version"):
        load_calibration(tmp_data_dir)


@pytest.mark.parametrize(
    "text",
    ["not json", "[]", '{"version": 1}', '{"version": 1, "calibration": []}'],
)
def test_malformed_files_are_refused(tmp_data_dir: str, text: str) -> None:
    write_raw(tmp_data_dir, text)
    with pytest.raises(StorageError):
        load_calibration(tmp_data_dir)


def test_out_of_range_values_are_refused(tmp_data_dir: str) -> None:
    bad = {**CAL.to_dict(), "ear_baseline": 5.0}
    write_raw(tmp_data_dir, json.dumps({"version": 1, "calibration": bad}))
    with pytest.raises(StorageError, match="invalid"):
        load_calibration(tmp_data_dir)


def test_unknown_keys_are_refused(tmp_data_dir: str) -> None:
    bad = {**CAL.to_dict(), "extra": 1}
    write_raw(tmp_data_dir, json.dumps({"version": 1, "calibration": bad}))
    with pytest.raises(StorageError):
        load_calibration(tmp_data_dir)


def test_an_oversized_file_is_refused(tmp_data_dir: str) -> None:
    write_raw(tmp_data_dir, " " * 10_000)
    with pytest.raises(StorageError, match="too large"):
        load_calibration(tmp_data_dir)


def test_deleting_removes_the_file_and_reports_whether_it_existed(tmp_data_dir: str) -> None:
    assert delete_calibration(tmp_data_dir) is False
    save_calibration(tmp_data_dir, CAL)
    assert delete_calibration(tmp_data_dir) is True
    assert load_calibration(tmp_data_dir) is None
