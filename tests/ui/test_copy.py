"""User-facing copy is calm and specific: no exclamation marks, no emoji."""

from __future__ import annotations

import ast
from pathlib import Path

from focus_tracker.core.model import Reason
from focus_tracker.ui import text

UI_DIR = Path(__file__).resolve().parents[2] / "src" / "focus_tracker" / "ui"


def _string_literals() -> list[str]:
    found: list[str] = []
    for path in UI_DIR.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text("utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                found.append(node.value)
    return found


def test_no_ui_string_contains_an_exclamation_mark_or_emoji() -> None:
    bad = [s for s in _string_literals() if "!" in s or any(ord(ch) > 0x2000 for ch in s)]
    assert bad == []


def test_nudges_name_the_reason_and_the_time_plainly() -> None:
    assert text.nudge_message(Reason.ABSENT, 120) == (
        "You've been away from your desk for 2 minutes."
    )
    assert text.nudge_message(Reason.PHONE, 30).endswith("for 1 minute.")


def test_elapsed_time_reads_as_a_clock() -> None:
    assert text.clock(65) == "01:05"
    assert text.clock(3725) == "1:02:05"
