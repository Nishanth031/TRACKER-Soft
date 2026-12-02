"""Stop hook: refuse to end a turn while lint, types, tests or size gates fail.

Loop protection: when the same set of gates has already blocked three times in a row and Claude
is retrying (`stop_hook_active`), the gate lets go so a stuck failure cannot trap the session.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, TextIO

from _common import block, read_event, repo_root

SKIP_ENV = "FOCUS_TRACKER_SKIP_STOP_GATE"
GATE_TIMEOUT = 300
TOTAL_BUDGET = 570
MAX_BLOCKS = 3
TAIL_LINES = 20
SIZE_GATE = Path("scripts") / "size_gate.py"
STATE_RELPATH = Path(".claude") / "hooks" / ".state" / "stop_gate.json"
GATES: list[tuple[str, list[str]]] = [
    ("ruff", ["uv", "run", "--no-sync", "ruff", "check", "."]),
    ("format", ["uv", "run", "--no-sync", "ruff", "format", "--check", "."]),
    ("mypy", ["uv", "run", "--no-sync", "mypy"]),
    ("pytest", ["uv", "run", "--no-sync", "pytest", "-q", "-x", "-p", "no:cacheprovider"]),
    ("size", ["uv", "run", "--no-sync", "python", "scripts/size_gate.py"]),
]
Runner = Callable[..., Any]


def _tail(text: str) -> str:
    return "\n".join(text.strip().splitlines()[-TAIL_LINES:])


def run_gates(
    runner: Runner = subprocess.run,
    repo: Path | None = None,
    gates: list[tuple[str, list[str]]] | None = None,
) -> list[tuple[str, str]]:
    """Run each gate; return (name, last lines of output) for every failure."""
    repo = repo or repo_root()
    failures: list[tuple[str, str]] = []
    deadline = time.monotonic() + TOTAL_BUDGET
    for name, argv in GATES if gates is None else gates:
        if name == "size" and not (repo / SIZE_GATE).exists():
            print("stop_gate: scripts/size_gate.py not found, skipping size gate.", file=sys.stderr)
            continue
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            failures.append((name, "skipped: stop gate time budget exhausted"))
            continue
        try:
            result = runner(
                argv,
                cwd=repo,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=min(GATE_TIMEOUT, remaining),
                check=False,
            )
        except subprocess.TimeoutExpired:
            failures.append((name, "timed out"))
            continue
        except OSError as exc:
            failures.append((name, f"could not start: {exc}"))
            continue
        if result.returncode != 0:
            failures.append((name, _tail((result.stdout or "") + "\n" + (result.stderr or ""))))
    return failures


def _fingerprint(failures: list[tuple[str, str]]) -> str:
    names = ",".join(sorted(name for name, _ in failures))
    return hashlib.sha256(names.encode()).hexdigest()[:16]


def _load_count(path: Path, fingerprint: str) -> int:
    """Consecutive blocks already recorded for this exact failure set."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return 0
    if not isinstance(data, dict) or data.get("fingerprint") != fingerprint:
        return 0
    count = data.get("count", 0)
    return count if isinstance(count, int) else 0


def _save_count(path: Path, fingerprint: str, count: int) -> None:
    with contextlib.suppress(OSError):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"fingerprint": fingerprint, "count": count}))


def main(
    stdin: TextIO = sys.stdin,
    runner: Runner = subprocess.run,
    state_path: Path | None = None,
    repo: Path | None = None,
) -> int:
    """0 lets the turn end; 2 blocks it with the failing gates on stderr."""
    if os.environ.get(SKIP_ENV) == "1":
        return 0
    repo = repo or repo_root()
    state_path = state_path or repo / STATE_RELPATH
    event = read_event(stdin) or {}
    active = event.get("stop_hook_active") is True

    failures = run_gates(runner, repo)
    if not failures:
        state_path.unlink(missing_ok=True)
        return 0

    fingerprint = _fingerprint(failures)
    previous = _load_count(state_path, fingerprint)
    if active and previous >= MAX_BLOCKS:
        state_path.unlink(missing_ok=True)
        print(
            f"Stop gate overridden after {MAX_BLOCKS} blocks; "
            "record failing gates in docs/PROGRESS.md.",
            file=sys.stderr,
        )
        return 0

    _save_count(state_path, fingerprint, previous + 1)
    report = "\n".join(f"[{name}] failed:\n{tail}" for name, tail in failures)
    return block(f"Stop gate: fix these before finishing.\n{report}")


if __name__ == "__main__":
    sys.exit(main())
