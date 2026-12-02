"""The core must stay free of heavy and network-capable imports.

Run in a fresh interpreter so modules already imported by pytest or other tests
cannot mask a regression.
"""

from __future__ import annotations

import subprocess
import sys

FORBIDDEN = {
    "PySide6",
    "cv2",
    "numpy",
    "onnxruntime",
    "socket",
    "urllib",
    "http",
    "ssl",
    "requests",
}

PROBE = f"""
import importlib, pkgutil, sys
import focus_tracker.core as core
for info in pkgutil.iter_modules(core.__path__):
    importlib.import_module(f"focus_tracker.core.{{info.name}}")
forbidden = {sorted(FORBIDDEN)!r}
print("\\n".join(sorted(m for m in sys.modules if m.split(".")[0] in forbidden)))
"""


def test_importing_every_core_module_loads_nothing_heavy() -> None:
    result = subprocess.run(  # noqa: S603
        [sys.executable, "-c", PROBE],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "", f"core pulled in: {result.stdout.split()}"
