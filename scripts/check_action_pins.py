"""Fail when a GitHub Actions workflow uses an action that is not pinned to a commit SHA.

Tags are mutable: a compromised or re-pointed tag silently changes the code CI runs with
repository access. A full 40-hex SHA is immutable, and the trailing version comment keeps
the pin reviewable and lets Dependabot bump both together. Stdlib only, so it runs before
any dependency is trusted.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

USES_LINE = re.compile(r"^\s*(?:-\s+)?uses:\s*(?P<ref>\S+)(?P<rest>.*)$")
PINNED = re.compile(r"^[\w.-]+/[\w.-]+(?:/[\w./-]+)?@[0-9a-f]{40}$")
VERSION_COMMENT = re.compile(r"^\s*#\s*v\d+(?:\.\d+){0,2}\s*$")
DEFAULT_GLOB = ".github/workflows/*.y*ml"


def check_text(text: str, name: str = "<workflow>") -> list[str]:
    """Return one human-readable problem per unpinned or uncommented `uses:` line."""
    problems: list[str] = []
    for number, line in enumerate(text.splitlines(), start=1):
        match = USES_LINE.match(line)
        if match is None:
            continue
        ref = match["ref"].strip("'\"")
        if ref.startswith("./"):
            continue
        where = f"{name}:{number}"
        if not PINNED.match(ref):
            problems.append(f"{where}: '{ref}' is not pinned to a 40-hex commit SHA")
        elif not VERSION_COMMENT.match(match["rest"]):
            problems.append(f"{where}: '{ref}' lacks a trailing '# vX.Y.Z' comment")
    return problems


def main(argv: list[str] | None = None) -> int:
    """Check the given workflow files (default: all of .github/workflows). Exit 1 on problems."""
    args = sys.argv[1:] if argv is None else argv
    paths = [Path(a) for a in args] or sorted(Path().glob(DEFAULT_GLOB))
    problems: list[str] = []
    for path in paths:
        problems.extend(check_text(path.read_text(encoding="utf-8"), path.as_posix()))
    for problem in problems:
        print(problem, file=sys.stderr)
    if problems:
        return 1
    print(f"action pins OK ({len(paths)} workflow file(s))")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
