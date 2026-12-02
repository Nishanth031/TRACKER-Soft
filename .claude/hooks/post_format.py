"""PostToolUse hook: format edited Python files with ruff. Never blocks."""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any, TextIO

from _common import read_event, repo_root

Runner = Callable[..., Any]


def format_file(path: str, repo: Path, runner: Runner = subprocess.run) -> bool:
    """Run `ruff format` on a .py file inside the repo; return True if it was invoked."""
    candidate = Path(path)
    resolved = (candidate if candidate.is_absolute() else repo / candidate).resolve()
    if resolved.suffix != ".py" or not resolved.is_file():
        return False
    if not resolved.is_relative_to(repo.resolve()):
        return False
    try:
        runner(
            [sys.executable, "-m", "ruff", "format", str(resolved)],
            cwd=repo,
            capture_output=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return True


def main(stdin: TextIO = sys.stdin, runner: Runner = subprocess.run) -> int:
    """Always exits 0: formatting is a convenience, not a gate."""
    event = read_event(stdin)
    inp = event.get("tool_input") if event else None
    path = inp.get("file_path") if isinstance(inp, dict) else None
    if isinstance(path, str):
        format_file(path, repo_root(), runner)
    return 0


if __name__ == "__main__":
    sys.exit(main())
