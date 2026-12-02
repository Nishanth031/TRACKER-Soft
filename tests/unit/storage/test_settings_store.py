"""The settings file round-trips, defaults when absent and refuses anything untrustworthy."""

from __future__ import annotations

import os
import tomllib

import pytest

from focus_tracker.storage.errors import StorageError
from focus_tracker.storage.settings_store import (
    MAX_SETTINGS_BYTES,
    SETTINGS_FILENAME,
    StoredSettings,
    load_settings,
    save_settings,
)

GOOD = StoredSettings(
    ("discord", 'quote"d', "back\\slash", "café", "\U0001f600"),
    {"absent_s": 20, "looking_away_s": 15, "looking_down_s": 25, "app_s": 10},
    "balanced",
)


def write_raw(data_dir: str, text: str) -> None:
    os.makedirs(data_dir, exist_ok=True)
    with open(os.path.join(data_dir, SETTINGS_FILENAME), "w", encoding="utf-8") as handle:
        handle.write(text)


def test_a_missing_file_means_defaults(tmp_data_dir: str) -> None:
    assert load_settings(tmp_data_dir) is None


def test_saved_settings_load_back_equal_and_are_plain_toml(tmp_data_dir: str) -> None:
    save_settings(tmp_data_dir, GOOD)
    assert load_settings(tmp_data_dir) == GOOD
    with open(os.path.join(tmp_data_dir, SETTINGS_FILENAME), "rb") as handle:
        assert tomllib.load(handle)["tier"] == "balanced"


def test_saving_leaves_no_temporary_file(tmp_data_dir: str) -> None:
    save_settings(tmp_data_dir, GOOD)
    assert os.listdir(tmp_data_dir) == [SETTINGS_FILENAME]


def test_saving_twice_replaces_the_first(tmp_data_dir: str) -> None:
    save_settings(tmp_data_dir, GOOD)
    other = StoredSettings((), GOOD.thresholds_s, "high")
    save_settings(tmp_data_dir, other)
    assert load_settings(tmp_data_dir) == other


@pytest.mark.parametrize(
    "bad",
    [
        StoredSettings(("",), GOOD.thresholds_s, "auto"),
        StoredSettings(("a\nb",), GOOD.thresholds_s, "auto"),
        StoredSettings(("x" * 500,), GOOD.thresholds_s, "auto"),
        StoredSettings((), {"absent_s": 20}, "auto"),
        StoredSettings((), {**GOOD.thresholds_s, "app_s": 0}, "auto"),
        StoredSettings((), {**GOOD.thresholds_s, "app_s": 601}, "auto"),
        StoredSettings((), {**GOOD.thresholds_s, "app_s": True}, "auto"),
        StoredSettings((), GOOD.thresholds_s, "turbo"),
    ],
)
def test_invalid_settings_are_refused_before_anything_is_written(
    tmp_data_dir: str, bad: StoredSettings
) -> None:
    with pytest.raises(StorageError):
        save_settings(tmp_data_dir, bad)
    assert load_settings(tmp_data_dir) is None


@pytest.mark.parametrize(
    "text",
    [
        "not toml at all [",
        "version = 2\ndistracting_apps = []\ntier = 'auto'\n[thresholds_s]\n",
        "version = 1\ndistracting_apps = [1]\ntier = 'auto'\n"
        "[thresholds_s]\nabsent_s=1\nlooking_away_s=1\nlooking_down_s=1\napp_s=1\n",
        "version = 1\ndistracting_apps = []\ntier = 'auto'\nextra = 1\n"
        "[thresholds_s]\nabsent_s=1\nlooking_away_s=1\nlooking_down_s=1\napp_s=1\n",
        "version = 1\ndistracting_apps = []\ntier = 'auto'\n"
        "[thresholds_s]\nabsent_s=1.5\nlooking_away_s=1\nlooking_down_s=1\napp_s=1\n",
        "version = 1\ndistracting_apps = []\ntier = 'auto'\n[thresholds_s]\nabsent_s=1\n",
    ],
)
def test_a_corrupt_file_raises_storage_error(tmp_data_dir: str, text: str) -> None:
    write_raw(tmp_data_dir, text)
    with pytest.raises(StorageError):
        load_settings(tmp_data_dir)


def test_an_oversized_file_is_refused(tmp_data_dir: str) -> None:
    write_raw(tmp_data_dir, "#" * (MAX_SETTINGS_BYTES + 1))
    with pytest.raises(StorageError):
        load_settings(tmp_data_dir)


def test_non_utf8_bytes_raise_storage_error(tmp_data_dir: str) -> None:
    os.makedirs(tmp_data_dir)
    with open(os.path.join(tmp_data_dir, SETTINGS_FILENAME), "wb") as handle:
        handle.write(b"\xff\xfe\x00")
    with pytest.raises(StorageError):
        load_settings(tmp_data_dir)
