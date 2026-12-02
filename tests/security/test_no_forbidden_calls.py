"""Constructs the project bans outright: pickling IPC, dynamic code and shell strings."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

pytestmark = pytest.mark.security

SRC = Path(__file__).resolve().parents[2] / "src" / "focus_tracker"
BANNED_MODULES = {"pickle", "cPickle", "shelve", "marshal", "dill", "cloudpickle"}
BANNED_NAMES = {"eval", "exec"}
PICKLING_METHODS = {"send", "recv"}


def violations(source: str) -> list[str]:
    """Describe each banned construct: pickling connection methods, imports, eval, shell=True."""
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found += [
                f"line {node.lineno}: import {a.name}"
                for a in node.names
                if a.name.split(".")[0] in BANNED_MODULES
            ]
        elif isinstance(node, ast.ImportFrom):
            if node.module and node.module.split(".")[0] in BANNED_MODULES:
                found.append(f"line {node.lineno}: from {node.module} import ...")
        elif isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Attribute) and func.attr in PICKLING_METHODS:
                found.append(f"line {node.lineno}: .{func.attr}( pickles; use *_bytes")
            if isinstance(func, ast.Name) and func.id in BANNED_NAMES:
                found.append(f"line {node.lineno}: {func.id}(")
            found += [
                f"line {node.lineno}: shell=True"
                for kw in node.keywords
                if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value
            ]
    return found


def test_the_source_tree_uses_none_of_the_banned_constructs() -> None:
    offenders = {
        str(path.relative_to(SRC)): found
        for path in sorted(SRC.rglob("*.py"))
        if (found := violations(path.read_text(encoding="utf-8")))
    }
    assert offenders == {}


@pytest.mark.parametrize(
    "source",
    [
        "import pickle",
        "import multiprocessing.reduction, shelve",
        "from pickle import loads",
        "conn.send(x)",
        "self._conn.recv()",
        "eval('1')",
        "exec('x')",
        "subprocess.run(c, shell=True)",
    ],
)
def test_the_scanner_flags_each_banned_construct(source: str) -> None:
    assert violations(source) != []


@pytest.mark.parametrize(
    "source",
    [
        "conn.send_bytes(b)",
        "conn.recv_bytes(10)",
        "subprocess.run(c, shell=False)",
        "json.loads(s)",
    ],
)
def test_the_scanner_allows_the_byte_level_calls(source: str) -> None:
    assert violations(source) == []
