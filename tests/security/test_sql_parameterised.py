"""Storage SQL must be constant text with bound parameters, never built from data."""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.security

STORAGE = Path(__file__).resolve().parents[2] / "src" / "focus_tracker" / "storage"
EXECUTORS = {"execute", "executemany", "executescript"}
SQL_WORDS = re.compile(r"\b(SELECT|INSERT|UPDATE|DELETE|PRAGMA|CREATE)\b", re.IGNORECASE)


def _module_constants(tree: ast.Module) -> set[str]:
    names: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            target, value = node.target, node.value
        elif (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
        ):
            target, value = node.targets[0], node.value
        else:
            continue
        if _is_constant_str(value, names):
            names.add(target.id)
    return names


def _is_constant_str(node: ast.expr | None, known: set[str]) -> bool:
    if isinstance(node, ast.Constant):
        return isinstance(node.value, str)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _is_constant_str(node.left, known) and _is_constant_str(node.right, known)
    if isinstance(node, ast.Name):
        return node.id in known
    return False


def violations(source: str) -> list[str]:
    """Return a description of every execute-style call whose SQL is not constant."""
    tree = ast.parse(source)
    constants = _module_constants(tree)
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr) and SQL_WORDS.search(ast.unparse(node)):
            found.append(f"line {node.lineno}: f-string contains SQL")
        if not (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in EXECUTORS
        ):
            continue
        if not node.args:
            found.append(f"line {node.lineno}: {node.func.attr} without SQL argument")
            continue
        arg = node.args[0]
        allowed = _is_constant_str(arg, constants) or (
            isinstance(arg, ast.Attribute) and arg.attr == "sql"
        )
        if not allowed:
            found.append(f"line {node.lineno}: {node.func.attr} argument is not constant SQL")
    return found


def test_storage_sql_is_constant() -> None:
    files = sorted(STORAGE.glob("*.py"))
    assert files
    problems = {f.name: violations(f.read_text(encoding="utf-8")) for f in files}
    assert {name: found for name, found in problems.items() if found} == {}


def test_checker_flags_interpolated_sql() -> None:
    snippet = 'def f(conn, t):\n    conn.execute(f"DELETE FROM {t}")\n'
    assert violations(snippet)


@pytest.mark.parametrize(
    "snippet",
    [
        'def f(c, t):\n    c.execute("SELECT " + t)\n',
        'def f(c, t):\n    c.execute("SELECT %s" % t)\n',
        'def f(c, t):\n    c.execute("SELECT {}".format(t))\n',
        "def f(c, t):\n    c.executescript(t)\n",
    ],
)
def test_checker_flags_other_dynamic_sql(snippet: str) -> None:
    assert violations(snippet)


def test_checker_accepts_module_constants_and_migration_sql() -> None:
    snippet = (
        'Q: str = "SELECT 1"\n'
        "def f(c, m):\n    c.execute(Q)\n    c.executescript(m.sql)\n    c.execute('PRAGMA x')\n"
    )
    assert violations(snippet) == []
