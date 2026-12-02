"""Emit a CycloneDX 1.5 JSON SBOM of the runtime dependencies from uv.lock.

Why: release artefacts ship an inventory of exactly what is bundled. Dev tools
(PyInstaller, ruff, pytest) are excluded by walking only the dependency closure of
the project's runtime dependencies. Stdlib only, so it runs before anything is trusted.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tomllib
from pathlib import Path
from typing import Any

PROJECT = "focus-tracker"


def _norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def runtime_packages(lock: dict[str, Any]) -> list[dict[str, Any]]:
    """Return locked packages reachable from the project's runtime dependencies."""
    packages = {_norm(p["name"]): p for p in lock.get("package", [])}
    root = packages.get(PROJECT)
    if root is None:
        raise ValueError(f"{PROJECT} is not in the lock file")
    seen: set[str] = set()
    stack = [_norm(d["name"]) for d in root.get("dependencies", [])]
    while stack:
        name = stack.pop()
        if name in seen or name not in packages:
            continue
        seen.add(name)
        stack.extend(_norm(d["name"]) for d in packages[name].get("dependencies", []))
    return [packages[n] for n in sorted(seen)]


def build_sbom(lock: dict[str, Any]) -> dict[str, Any]:
    """Build the CycloneDX document for the runtime closure."""
    components = [
        {
            "type": "library",
            "name": p["name"],
            "version": p.get("version", ""),
            "purl": f"pkg:pypi/{_norm(p['name'])}@{p.get('version', '')}",
        }
        for p in runtime_packages(lock)
    ]
    return {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "version": 1,
        "metadata": {"component": {"type": "application", "name": PROJECT}},
        "components": components,
    }


def main(argv: list[str] | None = None) -> int:
    """Write the SBOM to --output (default: stdout)."""
    parser = argparse.ArgumentParser(description="CycloneDX SBOM from uv.lock.")
    parser.add_argument("--lock", type=Path, default=Path("uv.lock"))
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args(argv)
    with args.lock.open("rb") as handle:
        document = build_sbom(tomllib.load(handle))
    text = json.dumps(document, indent=2) + "\n"
    if args.output is None:
        sys.stdout.write(text)
    else:
        args.output.write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
