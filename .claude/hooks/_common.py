"""Shared helpers for the Claude Code hooks (stdlib only, so hooks start fast and fail safe)."""

from __future__ import annotations

import json
import sys
import tomllib
from pathlib import Path
from typing import Any, TextIO

BLOCK_EXIT = 2
POLICY_RELPATH = Path("tests") / "security" / "approved_runtime_packages.toml"


def repo_root() -> Path:
    """Repository root, derived from this file so it is right regardless of the caller's cwd."""
    return Path(__file__).resolve().parents[2]


def read_event(stdin: TextIO) -> dict[str, Any] | None:
    """Parse the hook event; None means unreadable, which callers treat as fail-open."""
    try:
        data = json.load(stdin)
    except (json.JSONDecodeError, OSError, UnicodeDecodeError):
        return None
    return data if isinstance(data, dict) else None


def block(message: str) -> int:
    """Write a short reason for the model to stderr and return the blocking exit code."""
    print(message, file=sys.stderr)
    return BLOCK_EXIT


def load_policy(repo: Path) -> dict[str, Any] | None:
    """Read the dependency policy as plain TOML; None when absent or unreadable."""
    try:
        with (repo / POLICY_RELPATH).open("rb") as fh:
            return tomllib.load(fh)
    except (OSError, tomllib.TOMLDecodeError):
        return None
