# ruff: noqa: PTH100, PTH111, PTH112, PTH116, PTH118, PTH123

from __future__ import annotations

import os
import stat
import sys
from pathlib import Path

import pytest

from focus_tracker.storage import DataDirError, ensure_data_dir, resolve_data_dir
from focus_tracker.storage.paths import ENV_OVERRIDE


def test_explicit_override_wins_over_environment() -> None:
    env = {ENV_OVERRIDE: "C:\\data\\b"}
    assert resolve_data_dir("C:\\data\\a", env=env, platform="win32") == "C:\\data\\a"


def test_environment_variable_wins_over_platform_default() -> None:
    env = {ENV_OVERRIDE: "C:\\env", "LOCALAPPDATA": "C:\\local"}
    assert resolve_data_dir(env=env, platform="win32") == "C:\\env"


@pytest.mark.skipif(sys.platform != "win32", reason="joins with the host separator")
def test_windows_uses_localappdata() -> None:
    result = resolve_data_dir(env={"LOCALAPPDATA": "C:\\local"}, platform="win32")
    assert result == os.path.join("C:\\local", "FocusTracker")


@pytest.mark.parametrize("value", ["\\\\server\\share\\data", "//server/share/data"])
def test_windows_rejects_unc_paths_with_a_clear_message(value: str) -> None:
    for env in ({ENV_OVERRIDE: value}, {"LOCALAPPDATA": value}):
        with pytest.raises(DataDirError, match="UNC"):
            resolve_data_dir(env=env, platform="win32")
    with pytest.raises(DataDirError, match="UNC"):
        resolve_data_dir(value, env={}, platform="win32")


@pytest.mark.parametrize("value", ["\\Users\\me", "/Users/me", "C:data", "C:", "relative"])
def test_windows_requires_a_drive_letter_and_root(value: str) -> None:
    with pytest.raises(DataDirError, match="drive letter"):
        resolve_data_dir(value, env={}, platform="win32")


def test_windows_platform_is_read_from_sys_platform(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    with pytest.raises(DataDirError, match="drive letter"):
        resolve_data_dir("/Users/me", env={})
    with pytest.raises(DataDirError, match="UNC"):
        resolve_data_dir("\\\\host\\share", env={})
    assert resolve_data_dir("D:\\data", env={}) == "D:\\data"


def test_windows_without_localappdata_is_an_error() -> None:
    with pytest.raises(DataDirError):
        resolve_data_dir(env={}, platform="win32")


def test_windows_relative_localappdata_is_an_error() -> None:
    with pytest.raises(DataDirError):
        resolve_data_dir(env={"LOCALAPPDATA": "relative"}, platform="win32")


def test_absolute_xdg_data_home_is_used(tmp_path: Path) -> None:
    xdg = os.path.join(str(tmp_path), "xdg")
    result = resolve_data_dir(env={"XDG_DATA_HOME": xdg}, platform="linux")
    assert result == os.path.join(xdg, "focus-tracker")


def test_relative_xdg_data_home_is_ignored(tmp_path: Path) -> None:
    home = str(tmp_path)
    result = resolve_data_dir(env={"XDG_DATA_HOME": "rel"}, platform="linux", home=home)
    assert result == os.path.join(home, ".local", "share", "focus-tracker")


def test_home_fallback_without_xdg(tmp_path: Path) -> None:
    home = str(tmp_path)
    result = resolve_data_dir(env={}, platform="linux", home=home)
    assert result == os.path.join(home, ".local", "share", "focus-tracker")


def test_default_home_comes_from_the_user_profile() -> None:
    result = resolve_data_dir(env={}, platform="linux")
    assert result == os.path.join(os.path.expanduser("~"), ".local", "share", "focus-tracker")


def test_relative_override_is_rejected() -> None:
    with pytest.raises(DataDirError):
        resolve_data_dir("relative/dir", env={})


def test_relative_environment_value_is_rejected() -> None:
    with pytest.raises(DataDirError):
        resolve_data_dir(env={ENV_OVERRIDE: "relative/dir"})


def test_environment_defaults_to_the_process_environment(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    target = os.path.join(str(tmp_path), "proc")
    monkeypatch.setenv(ENV_OVERRIDE, target)
    assert resolve_data_dir() == target


def test_ensure_data_dir_is_idempotent(tmp_path: Path) -> None:
    target = os.path.join(str(tmp_path), "x", "y")
    first = ensure_data_dir(target)
    second = ensure_data_dir(target)
    assert first == second == os.path.abspath(target)
    assert os.path.isdir(first)


def test_ensure_data_dir_reports_unusable_path(tmp_path: Path) -> None:
    blocker = os.path.join(str(tmp_path), "file")
    with open(blocker, "w", encoding="utf-8") as handle:
        handle.write("x")
    with pytest.raises(DataDirError):
        ensure_data_dir(os.path.join(blocker, "sub"))


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permission bits")
def test_ensure_data_dir_is_private_on_posix(tmp_path: Path) -> None:
    target = ensure_data_dir(os.path.join(str(tmp_path), "private"))
    assert stat.S_IMODE(os.stat(target).st_mode) == 0o700
