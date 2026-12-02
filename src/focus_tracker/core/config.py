"""Typed configuration: packaged defaults, an optional user override, strict validation.

Every key is validated against a range declared next to its field. Unknown
sections and keys are rejected with a did-you-mean hint, because a misspelt key
that is silently ignored would leave a threshold at its default without telling
the user. The threshold values are starting points, not measurements.
"""

from __future__ import annotations

import datetime
import difflib
import math
import os
import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field, fields, replace
from typing import TYPE_CHECKING, Any, Final, get_type_hints

from focus_tracker.core.calibration import Calibration
from focus_tracker.core.errors import ConfigError

if TYPE_CHECKING:
    from pathlib import Path

MAX_CONFIG_BYTES: Final = 64 * 1024
_DEFAULTS_SOURCE: Final = "defaults.toml"
_WINDOW_RE: Final = re.compile(r"(\d{2}):(\d{2})-(\d{2}):(\d{2})")


def _range(lo: float, hi: float) -> Any:
    return field(metadata={"min": lo, "max": hi})


@dataclass(frozen=True, slots=True, kw_only=True)
class Thresholds:
    face_min_conf: float = _range(0.0, 1.0)
    drift_onset_s: float = _range(0.0, 60.0)
    clear_s: float = _range(0.0, 60.0)
    stale_after_s: float = _range(0.1, 60.0)
    absent_s: float = _range(1.0, 600.0)
    looking_away_s: float = _range(1.0, 600.0)
    looking_down_s: float = _range(1.0, 600.0)
    app_s: float = _range(1.0, 600.0)
    yaw_margin_deg: float = _range(1.0, 90.0)
    pitch_margin_deg: float = _range(1.0, 90.0)
    iris_off_x: float = _range(0.0, 1.0)
    phone_k: int = _range(1, 32)
    phone_n: int = _range(1, 32)
    phone_min_conf: float = _range(0.0, 1.0)
    phone_min_area: float = _range(0.0, 1.0)
    ear_closed_ratio: float = _range(0.1, 1.0)
    perclos_window_s: float = _range(1.0, 3600.0)
    perclos_min_data_s: float = _range(0.0, 3600.0)
    perclos_drowsy: float = _range(0.0, 1.0)
    idle_away_s: float = _range(0.0, 86400.0)


@dataclass(frozen=True, slots=True, kw_only=True)
class Uncalibrated:
    """Wider margins and longer holds used until the user has calibrated."""

    yaw_margin_deg: float = _range(1.0, 90.0)
    pitch_margin_deg: float = _range(1.0, 90.0)
    duration_scale: float = _range(1.0, 10.0)


@dataclass(frozen=True, slots=True, kw_only=True)
class PolicyConfig:
    cooldown_s: float = _range(0.0, 86400.0)
    min_gap_s: float = _range(0.0, 86400.0)
    notify_after_s: float = _range(0.0, 86400.0)
    prompt_after_s: float = _range(0.0, 86400.0)
    prompt_enabled: bool = field()
    drowsy_cooldown_s: float = _range(0.0, 86400.0)


@dataclass(frozen=True, slots=True)
class QuietHours:
    """Local-time windows in which nudges are suppressed; a window may wrap midnight."""

    windows: tuple[tuple[datetime.time, datetime.time], ...]

    def contains(self, t: datetime.time) -> bool:
        """True if ``t`` is inside any window; start is inclusive, end exclusive."""
        for start, end in self.windows:
            if start < end:
                if start <= t < end:
                    return True
            elif t >= start or t < end:
                return True
        return False


@dataclass(frozen=True, slots=True)
class Config:
    thresholds: Thresholds
    uncalibrated: Uncalibrated
    policy: PolicyConfig
    quiet_hours: QuietHours

    def effective_thresholds(self, cal: Calibration) -> Thresholds:
        """Thresholds to use for ``cal``.

        Until calibrated, the pose margins widen and the hold durations of the
        four confirmable reasons are scaled up. Onset, clear and staleness times
        are mechanical debounce values and are not scaled.
        """
        if cal.is_calibrated:
            return self.thresholds
        t, u = self.thresholds, self.uncalibrated
        return replace(
            t,
            yaw_margin_deg=u.yaw_margin_deg,
            pitch_margin_deg=u.pitch_margin_deg,
            absent_s=t.absent_s * u.duration_scale,
            looking_away_s=t.looking_away_s * u.duration_scale,
            looking_down_s=t.looking_down_s * u.duration_scale,
            app_s=t.app_s * u.duration_scale,
        )


def _suggest(name: str, choices: list[str]) -> str:
    near = difflib.get_close_matches(name, choices, n=1)
    return f" Did you mean '{near[0]}'?" if near else f" Allowed: {sorted(choices)}."


def _convert(
    source: str, section: str, key: str, value: object, kind: type, spec: Any
) -> float | int | bool:
    where = f"{source}: [{section}] {key}"
    if kind is bool:
        if not isinstance(value, bool):
            raise ConfigError(f"{where}: expected true or false, got {value!r}")
        return value
    lo, hi = spec.metadata["min"], spec.metadata["max"]
    if kind is int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise ConfigError(f"{where}: expected an integer in [{lo}, {hi}], got {value!r}")
        number: float | int = value
    else:
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise ConfigError(f"{where}: expected a number in [{lo}, {hi}], got {value!r}")
        number = float(value)
    if not math.isfinite(number) or not lo <= number <= hi:
        raise ConfigError(f"{where}: must be in [{lo}, {hi}], got {value!r}")
    return number


def _build[T](cls: type[T], section: str, table: Mapping[str, object], source: str) -> T:
    specs = {f.name: f for f in fields(cls)}  # type: ignore[arg-type]
    for key in table:
        if key not in specs:
            raise ConfigError(
                f"{source}: [{section}] unknown key '{key}'." + _suggest(key, list(specs))
            )
    hints = get_type_hints(cls)
    values = {
        name: _convert(source, section, name, table[name], hints[name], f)
        for name, f in specs.items()
    }
    return cls(**values)


def _parse_time(source: str, text: str, window: str) -> datetime.time:
    hour, minute = int(text[:2]), int(text[3:])
    if hour > 23 or minute > 59:
        raise ConfigError(f"{source}: [quiet_hours] windows: '{window}' is not a valid time range")
    return datetime.time(hour, minute)


def _parse_quiet_hours(source: str, table: Mapping[str, object]) -> QuietHours:
    for key in table:
        if key != "windows":
            raise ConfigError(
                f"{source}: [quiet_hours] unknown key '{key}'." + _suggest(key, ["windows"])
            )
    raw = table["windows"]
    if not isinstance(raw, list):
        raise ConfigError(f"{source}: [quiet_hours] windows: expected a list of 'HH:MM-HH:MM'")
    windows: list[tuple[datetime.time, datetime.time]] = []
    for item in raw:
        match = _WINDOW_RE.fullmatch(item) if isinstance(item, str) else None
        if match is None:
            raise ConfigError(
                f"{source}: [quiet_hours] windows: expected 'HH:MM-HH:MM', got {item!r}"
            )
        start = _parse_time(source, f"{match[1]}:{match[2]}", item)
        end = _parse_time(source, f"{match[3]}:{match[4]}", item)
        if start == end:
            raise ConfigError(f"{source}: [quiet_hours] windows: '{item}' has equal start and end")
        windows.append((start, end))
    return QuietHours(tuple(windows))


def _check_relations(source: str, config: Config) -> None:
    t, p = config.thresholds, config.policy
    if t.phone_k > t.phone_n:
        raise ConfigError(f"{source}: [thresholds] phone_k ({t.phone_k}) must be <= phone_n")
    if t.perclos_min_data_s > t.perclos_window_s:
        raise ConfigError(f"{source}: [thresholds] perclos_min_data_s must be <= perclos_window_s")
    if p.notify_after_s >= p.prompt_after_s:
        raise ConfigError(f"{source}: [policy] notify_after_s must be < prompt_after_s")


def _loads(text: str, source: str) -> dict[str, Any]:
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{source}: invalid TOML: {exc}") from exc


def _defaults_text() -> str:
    """Read the packaged defaults next to this module.

    ``os.path`` is used instead of ``importlib.resources`` because the latter
    imports ``pathlib`` and with it ``urllib``, which the purity test forbids in
    core. Wheels install the file on disk, so a plain path is sufficient.
    """
    path = os.path.join(os.path.dirname(__file__), _DEFAULTS_SOURCE)  # noqa: PTH118, PTH120
    with open(path, encoding="utf-8") as handle:  # noqa: PTH123
        return handle.read()


def parse_config(text: str, source: str) -> Config:
    """Merge ``text`` over the packaged defaults and validate the result."""
    merged = _loads(_defaults_text(), _DEFAULTS_SOURCE)
    for section, table in _loads(text, source).items():
        if section not in merged:
            raise ConfigError(
                f"{source}: unknown section [{section}]." + _suggest(section, list(merged))
            )
        if not isinstance(table, dict):
            raise ConfigError(f"{source}: [{section}] must be a table")
        merged[section] = {**merged[section], **table}
    config = Config(
        thresholds=_build(Thresholds, "thresholds", merged["thresholds"], source),
        uncalibrated=_build(Uncalibrated, "uncalibrated", merged["uncalibrated"], source),
        policy=_build(PolicyConfig, "policy", merged["policy"], source),
        quiet_hours=_parse_quiet_hours(source, merged["quiet_hours"]),
    )
    _check_relations(source, config)
    return config


def default_config() -> Config:
    return parse_config("", _DEFAULTS_SOURCE)


def load_config(user_path: Path | None) -> Config:
    """Load defaults, overlaid with ``user_path`` if it exists; oversize files are refused."""
    if user_path is None or not user_path.exists():
        return default_config()
    size = user_path.stat().st_size
    if size > MAX_CONFIG_BYTES:
        raise ConfigError(
            f"{user_path}: file is {size} bytes, the limit is {MAX_CONFIG_BYTES} bytes"
        )
    try:
        text = user_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError(f"{user_path}: cannot read as UTF-8 text: {exc}") from exc
    return parse_config(text, str(user_path))
