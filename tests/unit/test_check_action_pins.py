"""Specification for scripts/check_action_pins.py."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_action_pins.py"
SHA = "3d3c42e5aac5ba805825da76410c181273ba90b1"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_action_pins", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


pins = _load()


def test_sha_pinned_with_version_comment_passes() -> None:
    assert pins.check_text(f"      - uses: actions/checkout@{SHA} # v7.0.1\n") == []


def test_subpath_action_is_accepted() -> None:
    assert pins.check_text(f"    uses: github/codeql-action/init@{SHA} # v3.1.0\n") == []


def test_tag_reference_fails() -> None:
    problems = pins.check_text("      - uses: actions/checkout@v4\n")
    assert len(problems) == 1
    assert "not pinned" in problems[0]


def test_branch_reference_fails() -> None:
    assert pins.check_text("      - uses: actions/checkout@main\n")


def test_placeholder_fails() -> None:
    assert pins.check_text("      - uses: actions/checkout@PIN_SHA_checkout # v7.0.1\n")


def test_short_sha_fails() -> None:
    assert pins.check_text("      - uses: actions/checkout@3d3c42e # v7.0.1\n")


def test_uppercase_sha_fails() -> None:
    assert pins.check_text(f"      - uses: actions/checkout@{SHA.upper()} # v7.0.1\n")


def test_missing_version_comment_fails() -> None:
    problems = pins.check_text(f"      - uses: actions/checkout@{SHA}\n")
    assert len(problems) == 1
    assert "comment" in problems[0]


def test_local_action_is_exempt() -> None:
    assert pins.check_text("      - uses: ./.github/actions/thing\n") == []


def test_non_uses_lines_are_ignored() -> None:
    assert pins.check_text("      - run: echo 'uses: foo/bar@v1'\n") == []


def test_problem_reports_line_number() -> None:
    text = f"a: 1\n- uses: actions/checkout@{SHA} # v7.0.1\n- uses: x/y@v1\n"
    assert pins.check_text(text, "ci.yml")[0].startswith("ci.yml:3:")


def test_main_exit_codes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    good = tmp_path / "good.yml"
    good.write_text(f"- uses: actions/checkout@{SHA} # v7.0.1\n", encoding="utf-8")
    bad = tmp_path / "bad.yml"
    bad.write_text("- uses: actions/checkout@v4\n", encoding="utf-8")
    assert pins.main([str(good)]) == 0
    assert pins.main([str(good), str(bad)]) == 1
    assert "not pinned" in capsys.readouterr().err
