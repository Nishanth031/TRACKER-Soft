"""Importing storage and the CLI must not load networking-adjacent or heavy modules."""

from __future__ import annotations

import json
import subprocess
import sys

import pytest

FORBIDDEN = ("urllib", "http", "ssl", "socket", "pathlib", "pickle", "PySide6", "cv2", "numpy")

# focus_tracker.__main__ only calls main() under ``if __name__ == "__main__"``,
# so importing it by name loads the module without running the CLI.
IMPORTS = (
    "import focus_tracker.storage",
    "import focus_tracker.cli",
    "import importlib; importlib.import_module('focus_tracker.__main__')",
)


@pytest.mark.parametrize("statement", IMPORTS)
def test_importing_loads_no_forbidden_module(statement: str) -> None:
    result = subprocess.run(  # noqa: S603
        [
            sys.executable,
            "-I",
            "-c",
            f"{statement}; import sys, json; print(json.dumps(sorted(sys.modules)))",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    loaded = {name.split(".")[0] for name in json.loads(result.stdout)}
    assert loaded.isdisjoint(FORBIDDEN), sorted(loaded & set(FORBIDDEN))
