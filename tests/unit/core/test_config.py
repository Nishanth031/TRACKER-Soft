"""Specification of configuration loading and validation."""

from __future__ import annotations

import dataclasses
import datetime
from importlib import resources
from pathlib import Path

import pytest

from focus_tracker.core.calibration import Calibration
from focus_tracker.core.config import (
    MAX_CONFIG_BYTES,
    default_config,
    load_config,
    parse_config,
)
from focus_tracker.core.errors import ConfigError

T = datetime.time


def _defaults_text() -> str:
    return resources.files("focus_tracker.core").joinpath("defaults.toml").read_text("utf-8")


def test_defaults_are_packaged_and_readable() -> None:
    assert "[thresholds]" in _defaults_text()


def test_defaults_carry_the_documented_values() -> None:
    cfg = default_config()
    assert cfg.thresholds.absent_s == 5.0
    assert cfg.thresholds.phone_k == 2
    assert cfg.thresholds.phone_n == 3
    assert cfg.uncalibrated.duration_scale == 1.5
    assert cfg.policy.cooldown_s == 120.0
    assert cfg.policy.prompt_enabled is True
    assert cfg.quiet_hours.windows == ()


def test_every_default_key_is_documented_with_a_comment() -> None:
    lines = _defaults_text().splitlines()
    for i, line in enumerate(lines):
        if "=" in line and not line.startswith("#"):
            previous = lines[i - 1]
            assert previous.startswith("#") or "=" in previous, line


def test_overriding_one_key_keeps_the_others() -> None:
    cfg = parse_config("[thresholds]\nabsent_s = 8\n", "user.toml")
    assert cfg.thresholds.absent_s == 8.0
    assert cfg.thresholds.looking_away_s == default_config().thresholds.looking_away_s
    assert cfg.policy == default_config().policy


def test_missing_user_file_gives_defaults(tmp_path: Path) -> None:
    assert load_config(tmp_path / "absent.toml") == default_config()
    assert load_config(None) == default_config()


def test_user_file_is_loaded(tmp_path: Path) -> None:
    path = tmp_path / "c.toml"
    path.write_text("[policy]\ncooldown_s = 10\n", encoding="utf-8")
    assert load_config(path).policy.cooldown_s == 10.0


def test_oversize_file_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "big.toml"
    path.write_text("# " + "x" * MAX_CONFIG_BYTES + "\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="limit"):
        load_config(path)


def test_non_utf8_file_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "bin.toml"
    path.write_bytes(b"\xff\xfe\x00")
    with pytest.raises(ConfigError, match="UTF-8"):
        load_config(path)


def test_unknown_key_suggests_the_near_match() -> None:
    with pytest.raises(ConfigError, match=r"Did you mean 'looking_away_s'\?") as err:
        parse_config("[thresholds]\nlooking_awy_s = 5\n", "user.toml")
    assert "user.toml" in str(err.value)


def test_unknown_section_suggests_the_near_match() -> None:
    with pytest.raises(ConfigError, match=r"Did you mean 'thresholds'\?"):
        parse_config("[threshold]\nabsent_s = 5\n", "user.toml")


def test_unknown_key_without_near_match_lists_allowed_keys() -> None:
    with pytest.raises(ConfigError, match="Allowed"):
        parse_config("[policy]\nzzzzzzzz = 1\n", "user.toml")


def test_section_must_be_a_table() -> None:
    with pytest.raises(ConfigError, match="must be a table"):
        parse_config("thresholds = 3\n", "user.toml")


def test_wrong_type_names_file_key_and_range() -> None:
    with pytest.raises(ConfigError) as err:
        parse_config('[thresholds]\nabsent_s = "five"\n', "user.toml")
    message = str(err.value)
    assert "user.toml" in message
    assert "absent_s" in message
    assert "[1.0, 600.0]" in message


def test_out_of_range_names_file_key_and_range() -> None:
    with pytest.raises(ConfigError) as err:
        parse_config("[thresholds]\nface_min_conf = 1.5\n", "user.toml")
    message = str(err.value)
    assert "user.toml" in message
    assert "face_min_conf" in message
    assert "[0.0, 1.0]" in message


@pytest.mark.parametrize(
    "body",
    [
        "[thresholds]\nphone_k = 2.0\n",
        "[thresholds]\nphone_k = true\n",
        "[thresholds]\nabsent_s = true\n",
        "[policy]\nprompt_enabled = 1\n",
        "[thresholds]\nabsent_s = nan\n",
    ],
)
def test_type_confusions_are_rejected(body: str) -> None:
    with pytest.raises(ConfigError):
        parse_config(body, "user.toml")


def test_relations_between_keys_are_checked() -> None:
    with pytest.raises(ConfigError, match="phone_k"):
        parse_config("[thresholds]\nphone_k = 5\nphone_n = 3\n", "u.toml")
    with pytest.raises(ConfigError, match="perclos_min_data_s"):
        parse_config("[thresholds]\nperclos_min_data_s = 90\n", "u.toml")
    with pytest.raises(ConfigError, match="notify_after_s"):
        parse_config("[policy]\nnotify_after_s = 400\n", "u.toml")


def test_malformed_toml_is_wrapped_with_its_line() -> None:
    with pytest.raises(ConfigError, match=r"invalid TOML.*line 2"):
        parse_config("[thresholds]\nabsent_s = = 3\n", "user.toml")


def test_quiet_hours_windows_parse() -> None:
    cfg = parse_config('[quiet_hours]\nwindows = ["22:00-07:00", "12:30-13:00"]\n', "u.toml")
    assert cfg.quiet_hours.windows == ((T(22, 0), T(7, 0)), (T(12, 30), T(13, 0)))


def test_quiet_hours_window_wraps_midnight() -> None:
    quiet = parse_config('[quiet_hours]\nwindows = ["22:00-07:00"]\n', "u.toml").quiet_hours
    assert quiet.contains(T(23, 0))
    assert quiet.contains(T(0, 0))
    assert quiet.contains(T(6, 59))
    assert not quiet.contains(T(7, 0))
    assert not quiet.contains(T(12, 0))
    assert quiet.contains(T(22, 0))


def test_quiet_hours_window_without_wrap() -> None:
    quiet = parse_config('[quiet_hours]\nwindows = ["12:00-13:00"]\n', "u.toml").quiet_hours
    assert quiet.contains(T(12, 30))
    assert not quiet.contains(T(13, 0))
    assert not quiet.contains(T(11, 59))


@pytest.mark.parametrize(
    "windows",
    ['["25:00-07:00"]', '["22:00-07:61"]', '["22:00"]', "[5]", '["10:00-10:00"]', '"22:00-07:00"'],
)
def test_bad_quiet_hours_are_rejected(windows: str) -> None:
    with pytest.raises(ConfigError, match="quiet_hours"):
        parse_config(f"[quiet_hours]\nwindows = {windows}\n", "u.toml")


def test_unknown_quiet_hours_key_is_rejected() -> None:
    with pytest.raises(ConfigError, match=r"Did you mean 'windows'\?"):
        parse_config("[quiet_hours]\nwindow = []\n", "u.toml")


def test_effective_thresholds_widen_margins_when_uncalibrated() -> None:
    eff = default_config().effective_thresholds(Calibration.uncalibrated())
    assert eff.yaw_margin_deg == 30.0
    assert eff.pitch_margin_deg == 25.0
    assert eff.absent_s == pytest.approx(7.5)
    assert eff.looking_away_s == pytest.approx(9.0)
    assert eff.looking_down_s == pytest.approx(30.0)
    assert eff.app_s == pytest.approx(15.0)


def test_effective_thresholds_leave_mechanical_timings_alone() -> None:
    eff = default_config().effective_thresholds(Calibration.uncalibrated())
    assert (eff.drift_onset_s, eff.clear_s, eff.stale_after_s) == (1.5, 2.0, 3.0)


def test_effective_thresholds_are_unchanged_when_calibrated() -> None:
    cfg = default_config()
    calibrated = dataclasses.replace(Calibration.uncalibrated(), is_calibrated=True)
    assert cfg.effective_thresholds(calibrated) == cfg.thresholds
