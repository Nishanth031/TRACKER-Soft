"""PyInstaller entry point: starts the desktop UI with the bundled models.

Why: the UI defaults ``--models-dir`` to a relative ``models`` path, which would
resolve against whatever directory the user launched from. In a frozen build the
models live next to the executable, so a default is injected unless one is given.
"""

from __future__ import annotations

import sys
from pathlib import Path

from focus_tracker.ui.app import main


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


if __name__ == "__main__":
    sys.exit(main(with_models_default(sys.argv[1:])))
