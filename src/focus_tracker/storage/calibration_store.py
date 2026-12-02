"""Saves the user's calibration as a small versioned JSON file in the data directory.

The file holds six numbers and no personal data. ``os.path`` is used instead of
``pathlib`` for the same reason as in ``paths``. Writes go to a temporary file and
are renamed into place so a crash cannot leave a half-written calibration that
would silently reset the user to the uncalibrated defaults.
"""

from __future__ import annotations

import json
import os
from typing import Final

from focus_tracker.core.calibration import Calibration
from focus_tracker.core.errors import SchemaError
from focus_tracker.storage import paths
from focus_tracker.storage.errors import StorageError

CALIBRATION_FILENAME: Final = "calibration.json"
CALIBRATION_VERSION: Final = 1
MAX_CALIBRATION_BYTES: Final = 4096


def _file(data_dir: str) -> str:
    return os.path.join(data_dir, CALIBRATION_FILENAME)


def save_calibration(data_dir: str, calibration: Calibration) -> None:
    """Write ``calibration``, creating the data directory if needed."""
    directory = paths.ensure_data_dir(data_dir)
    target = _file(directory)
    temp = target + ".tmp"
    payload = {"version": CALIBRATION_VERSION, "calibration": calibration.to_dict()}
    try:
        with open(temp, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, allow_nan=False)
        os.replace(temp, target)
    except (OSError, ValueError) as exc:
        raise StorageError("The calibration could not be saved.") from exc


def load_calibration(data_dir: str) -> Calibration | None:
    """Return the saved calibration, or None if there is none.

    A file that exists but cannot be trusted raises ``StorageError`` instead of
    returning None, so the caller can tell the user their calibration was lost
    rather than quietly falling back to the defaults.
    """
    target = _file(data_dir)
    if not os.path.exists(target):
        return None
    try:
        if os.path.getsize(target) > MAX_CALIBRATION_BYTES:
            raise StorageError("The calibration file is too large to be valid.")
        with open(target, encoding="utf-8") as handle:
            raw = json.load(handle)
    except (OSError, ValueError) as exc:
        raise StorageError("The calibration file could not be read.") from exc
    if not isinstance(raw, dict) or raw.get("version") != CALIBRATION_VERSION:
        raise StorageError("The calibration file has an unsupported version.")
    try:
        return Calibration.from_dict(_section(raw))
    except SchemaError as exc:
        raise StorageError(f"The calibration file is invalid: {exc}") from exc


def delete_calibration(data_dir: str) -> bool:
    """Remove the saved calibration; True if a file was removed."""
    try:
        os.remove(_file(data_dir))
    except FileNotFoundError:
        return False
    except OSError as exc:
        raise StorageError("The calibration file could not be deleted.") from exc
    return True


def _section(raw: dict[str, object]) -> dict[str, object]:
    section = raw.get("calibration")
    if not isinstance(section, dict):
        raise SchemaError("calibration: expected an object")
    return section
