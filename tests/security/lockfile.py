"""Parse ``uv.lock`` and decide whether the runtime dependency closure is allowed.

Why this exists: the privacy and supply-chain promises of Focus Tracker depend on
never shipping telemetry-capable or heavyweight packages. The lock file is the one
artefact that lists everything that would really be installed, so the policy is
enforced against it rather than against ``pyproject.toml``.

Markers are deliberately not evaluated: the union over all platforms is the
conservative answer for a policy check. Dependency groups (``dev``) are ignored
because they never reach an end user's machine.
"""

from __future__ import annotations

import re
import tomllib
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_SEPARATORS = re.compile(r"[-_.]+")


@dataclass(frozen=True)
class Policy:
    """Approved and forbidden package names, all PEP 503 normalised."""

    approved: frozenset[str]
    forbidden: frozenset[str]
    forbidden_prefixes: tuple[str, ...]
    direct: frozenset[str] = frozenset()


def normalize(name: str) -> str:
    """Return the PEP 503 normalised form of a distribution name."""
    return _SEPARATORS.sub("-", name).lower()


def load_lock(path: Path) -> dict[str, Any]:
    """Read a uv lock file as TOML."""
    with path.open("rb") as handle:
        return tomllib.load(handle)


def _packages_by_name(lock: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    index: dict[str, list[dict[str, Any]]] = {}
    for package in lock.get("package", []):
        index.setdefault(normalize(package["name"]), []).append(package)
    return index


def _edges(package: dict[str, Any], extras: frozenset[str]) -> list[dict[str, Any]]:
    edges: list[dict[str, Any]] = list(package.get("dependencies", []))
    optional: dict[str, list[dict[str, Any]]] = package.get("optional-dependencies", {})
    for extra in extras:
        edges.extend(optional.get(extra, []))
    return edges


def direct_runtime_dependencies(
    lock: dict[str, Any], root: str = "focus-tracker", extras: frozenset[str] = frozenset()
) -> set[str]:
    """Names the root project depends on at runtime, excluding dependency groups."""
    roots = _packages_by_name(lock).get(normalize(root), [])
    if not roots:
        raise ValueError(f"root package {root!r} not found in lock file")
    return {normalize(edge["name"]) for package in roots for edge in _edges(package, extras)}


def runtime_closure(
    lock: dict[str, Any], root: str = "focus-tracker", extras: frozenset[str] = frozenset()
) -> set[str]:
    """Every package reachable from the root's runtime dependencies, root excluded."""
    index = _packages_by_name(lock)
    root_name = normalize(root)
    seen: set[str] = set()
    expanded: set[tuple[str, str]] = set()
    queue: deque[tuple[str, str]] = deque(
        (name, "") for name in direct_runtime_dependencies(lock, root, extras)
    )
    for package in index.get(root_name, []):
        queue.extend(
            (normalize(edge["name"]), extra)
            for edge in _edges(package, extras)
            for extra in edge.get("extra", [])
        )
    while queue:
        name, extra = queue.popleft()
        if name == root_name or (name, extra) in expanded:
            continue
        expanded.add((name, extra))
        seen.add(name)
        for package in index.get(name, []):
            edges: list[dict[str, Any]] = []
            if extra:
                edges = list(package.get("optional-dependencies", {}).get(extra, []))
            else:
                edges = list(package.get("dependencies", []))
            for edge in edges:
                queue.append((normalize(edge["name"]), ""))
                queue.extend((normalize(edge["name"]), e) for e in edge.get("extra", []))
    return seen


def load_policy(path: Path) -> Policy:
    """Read the approved/forbidden policy file."""
    with path.open("rb") as handle:
        data = tomllib.load(handle)
    approved = data["approved"]
    forbidden = data["forbidden"]
    direct = frozenset(normalize(n) for n in approved["direct"])
    transitive = frozenset(normalize(n) for n in approved["transitive"])
    return Policy(
        approved=direct | transitive,
        forbidden=frozenset(normalize(n) for n in forbidden["names"]),
        forbidden_prefixes=tuple(normalize(p) for p in forbidden["prefixes"]),
        direct=direct,
    )


def check(closure: set[str], policy: Policy) -> list[str]:
    """Return human-readable violations; an empty list means the closure is allowed."""
    violations: list[str] = []
    for name in sorted(closure):
        normalized = normalize(name)
        if normalized in policy.forbidden:
            violations.append(f"forbidden package in runtime closure: {normalized}")
        elif normalized.startswith(policy.forbidden_prefixes):
            violations.append(f"forbidden package prefix in runtime closure: {normalized}")
        elif normalized not in policy.approved:
            violations.append(f"unapproved package in runtime closure: {normalized}")
    return violations
