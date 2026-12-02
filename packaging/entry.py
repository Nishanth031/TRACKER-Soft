"""PyInstaller entry point: starts the desktop UI with the bundled models.

Why: the frozen build has no separate Python to run the worker module, so the same
executable is the worker when started with ``--worker``. That branch runs before any
heavy import so the socket tripwire is installed first. For the UI, the default
``--models-dir`` is a relative ``models`` path, which would resolve against whatever
directory the user launched from. In a frozen build the models live next to the
executable, so a default is injected unless one is given.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def bundled_models_dir() -> Path:
    """Locate the models folder inside a frozen bundle, falling back to the exe dir."""
    base = getattr(sys, "_MEIPASS", None)
    root = Path(base) if base else Path(sys.executable).parent
    return root / "models"


def with_models_default(argv: list[str]) -> list[str]:
    """Return argv with ``--models-dir`` added unless the caller already set it."""
    if any(a == "--models-dir" or a.startswith("--models-dir=") for a in argv):
        return argv
    return [*argv, "--models-dir", str(bundled_models_dir())]


def dispatch(argv: list[str]) -> int:
    """Run the worker for ``--worker``, otherwise the UI with the models default."""
    if argv[:1] == ["--worker"]:
        from focus_tracker.worker.launcher import run_worker

        return run_worker(argv[1:])
    from focus_tracker.ui.app import main

    return main(with_models_default(argv))


if __name__ == "__main__":
    code = dispatch(sys.argv[1:])
    if sys.argv[1:2] == ["--worker"]:
        os._exit(code)
    sys.exit(code)
