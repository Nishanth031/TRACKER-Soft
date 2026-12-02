"""Where the app keeps its data.

Uses ``os.path`` and not ``pathlib``: importing ``pathlib`` loads ``urllib.parse``
on CPython 3.12, and this package is hosted by the process that arms the network
tripwire, so it must not pull networking-adjacent modules.
"""

# ruff: noqa: PTH100, PTH103, PTH111, PTH117, PTH118

from __future__ import annotations

import ntpath
import os
import sys
from collections.abc import Mapping
from typing import Final

from focus_tracker.storage.errors import DataDirError

APP_DIR_WINDOWS: Final = "FocusTracker"
APP_DIR_XDG: Final = "focus-tracker"
ENV_OVERRIDE: Final = "FOCUS_TRACKER_DATA_DIR"
DB_FILENAME: Final = "focus-tracker.sqlite3"
LOG_FILENAME: Final = "focus-tracker.log"

_DIR_MODE: Final = 0o700


def _require_absolute(value: str, source: str, platform: str) -> str:
    """Accept only a fully qualified local path.

    On Windows ``isabs`` also accepts ``\\\\dir`` (no drive, resolved against the
    current drive) and UNC shares, which are network locations and not a place
    for personal data. ``ntpath`` is used so the rule does not depend on the host.
    """
    if platform == "win32":
        drive, rest = ntpath.splitdrive(value)
        if drive.startswith(("\\\\", "//")):
            raise DataDirError(f"{source} must be a local path, not a network (UNC) path.")
        if len(drive) != 2 or not drive[0].isalpha() or not rest.startswith(("\\", "/")):
            raise DataDirError(f"{source} must be an absolute path starting with a drive letter.")
        return value
    if not os.path.isabs(value):
        raise DataDirError(f"{source} must be an absolute path.")
    return value


def resolve_data_dir(
    override: str | None = None,
    *,
    env: Mapping[str, str] | None = None,
    platform: str | None = None,
    home: str | None = None,
) -> str:
    """Pick the data directory without creating it.

    Order: explicit override, ``FOCUS_TRACKER_DATA_DIR``, the platform default.
    Relative explicit values are rejected so a stray working directory can never
    become the place personal data lands.
    """
    environ = os.environ if env is None else env
    plat = sys.platform if platform is None else platform

    if override:
        return _require_absolute(override, "The data directory override", plat)
    from_env = environ.get(ENV_OVERRIDE)
    if from_env:
        return _require_absolute(from_env, ENV_OVERRIDE, plat)

    if plat == "win32":
        base = environ.get("LOCALAPPDATA")
        if not base:
            raise DataDirError(
                f"LOCALAPPDATA is not set. Set {ENV_OVERRIDE} to an absolute directory."
            )
        return os.path.join(_require_absolute(base, "LOCALAPPDATA", plat), APP_DIR_WINDOWS)

    xdg = environ.get("XDG_DATA_HOME")
    if xdg and os.path.isabs(xdg):
        return os.path.join(xdg, APP_DIR_XDG)
    user_home = home if home is not None else os.path.expanduser("~")
    return os.path.join(user_home, ".local", "share", APP_DIR_XDG)


def ensure_data_dir(path: str) -> str:
    """Create the directory (private on POSIX) and return its absolute path."""
    absolute = os.path.abspath(path)
    try:
        os.makedirs(absolute, mode=_DIR_MODE, exist_ok=True)
    except OSError as exc:
        raise DataDirError("The data directory could not be created.") from exc
    return absolute
