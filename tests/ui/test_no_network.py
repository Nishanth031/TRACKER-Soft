"""The UI loads no networking or web module, so it cannot fetch fonts, icons or updates."""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

UI_DIR = Path(__file__).resolve().parents[2] / "src" / "focus_tracker" / "ui"
BANNED = re.compile(
    r"QtNetwork|QtWebEngine|QtWebSockets|QtWebChannel|^\s*(import|from)\s+(socket|urllib|http)\b",
    re.MULTILINE,
)


def test_ui_source_never_names_a_network_module() -> None:
    offenders = [p.name for p in UI_DIR.rglob("*.py") if BANNED.search(p.read_text("utf-8"))]
    assert offenders == []


def test_importing_the_app_loads_no_qt_network_module() -> None:
    probe = (
        "import sys\n"
        "import focus_tracker.ui.app\n"
        "prefixes = ('PySide6.QtNetwork', 'PySide6.QtWebEngine', 'PySide6.QtWebSockets')\n"
        "print(','.join(sorted(m for m in sys.modules if m.startswith(prefixes))))\n"
    )
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
    run = subprocess.run(  # noqa: S603 - fixed interpreter and argument list
        [sys.executable, "-c", probe], capture_output=True, text=True, env=env, check=True
    )
    assert run.stdout.strip() == ""
