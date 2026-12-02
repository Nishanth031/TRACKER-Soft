"""Saves the user's settings as a small TOML file in the data directory.

The file is written by hand because the runtime has a TOML reader but no writer, and
the shape is fixed and tiny. Strings go through ``json.dumps`` with ``ensure_ascii``
off, whose escapes are valid TOML basic strings. Values are validated on save and on
load, so a hand-edited or damaged file raises ``StorageError`` instead of silently
changing a threshold. Writes use a temporary file and a rename, like the calibration.
The dataclass is deliberately free of UI types so storage never imports the UI.
"""

from __future__ import annotations

import json
import os
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final

from focus_tracker.storage import paths
from focus_tracker.storage.errors import StorageError

SETTINGS_FILENAME: Final = "settings.toml"
SETTINGS_VERSION: Final = 1
MAX_SETTINGS_BYTES: Final = 32 * 1024
THRESHOLD_KEYS: Final = ("absent_s", "looking_away_s", "looking_down_s", "app_s")
TIERS: Final = ("auto", "low", "balanced", "high")
MAX_APPS: Final = 100
MAX_APP_NAME_CHARS: Final = 120
THRESHOLD_MIN: Final = 1
THRESHOLD_MAX: Final = 600


@dataclass(frozen=True, slots=True)
class StoredSettings:
    distracting_apps: tuple[str, ...]
    thresholds_s: Mapping[str, int]
    tier: str


def _file(data_dir: str) -> str:
    return os.path.join(data_dir, SETTINGS_FILENAME)


def _bad(reason: str) -> StorageError:
    return StorageError(f"The settings are invalid: {reason}.")


def _validate(settings: StoredSettings) -> None:
    apps = settings.distracting_apps
    if len(apps) > MAX_APPS:
        raise _bad(f"more than {MAX_APPS} apps")
    for app in apps:
        if not app.strip() or len(app) > MAX_APP_NAME_CHARS:
            raise _bad("an app name is empty or too long")
        if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in app):
            raise _bad("an app name contains control characters")
    if set(settings.thresholds_s) != set(THRESHOLD_KEYS):
        raise _bad("thresholds must name exactly " + ", ".join(THRESHOLD_KEYS))
    for key, value in settings.thresholds_s.items():
        valid = isinstance(value, int) and not isinstance(value, bool)
        if not valid or not THRESHOLD_MIN <= value <= THRESHOLD_MAX:
            raise _bad(f"{key} must be a whole number from {THRESHOLD_MIN} to {THRESHOLD_MAX}")
    if settings.tier not in TIERS:
        raise _bad("unknown detection detail")


def _render(settings: StoredSettings) -> str:
    quoted = ", ".join(json.dumps(app, ensure_ascii=False) for app in settings.distracting_apps)
    lines = [
        f"version = {SETTINGS_VERSION}",
        f"distracting_apps = [{quoted}]",
        f"tier = {json.dumps(settings.tier)}",
        "",
        "[thresholds_s]",
    ]
    lines += [f"{key} = {settings.thresholds_s[key]}" for key in THRESHOLD_KEYS]
    return "\n".join(lines) + "\n"


def save_settings(data_dir: str, settings: StoredSettings) -> None:
    """Validate and write ``settings``, creating the data directory if needed."""
    _validate(settings)
    directory = paths.ensure_data_dir(data_dir)
    target = _file(directory)
    temp = target + ".tmp"
    try:
        with open(temp, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(_render(settings))
        os.replace(temp, target)
    except (OSError, ValueError) as exc:
        raise StorageError("The settings could not be saved.") from exc


def load_settings(data_dir: str) -> StoredSettings | None:
    """Return the saved settings, or None if there is no file (use the defaults).

    A file that exists but cannot be trusted raises ``StorageError``.
    """
    target = _file(data_dir)
    if not os.path.exists(target):
        return None
    try:
        if os.path.getsize(target) > MAX_SETTINGS_BYTES:
            raise StorageError("The settings file is too large to be valid.")
        with open(target, "rb") as handle:
            raw = tomllib.loads(handle.read().decode("utf-8"))
    except (OSError, ValueError) as exc:
        raise StorageError("The settings file could not be read.") from exc
    return _parse(raw)


def _parse(raw: dict[str, Any]) -> StoredSettings:
    if set(raw) != {"version", "distracting_apps", "tier", "thresholds_s"}:
        raise _bad("unexpected or missing keys")
    if raw["version"] != SETTINGS_VERSION:
        raise StorageError("The settings file has an unsupported version.")
    apps, tier, thresholds = raw["distracting_apps"], raw["tier"], raw["thresholds_s"]
    if not isinstance(apps, list) or not all(isinstance(a, str) for a in apps):
        raise _bad("distracting_apps must be a list of text")
    if not isinstance(tier, str) or not isinstance(thresholds, dict):
        raise _bad("wrong value types")
    settings = StoredSettings(tuple(apps), dict(thresholds), tier)
    _validate(settings)
    return settings
