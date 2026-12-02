"""Real-lockfile guard: the runtime dependency closure must match the approved policy.

Set ``FOCUS_TRACKER_LOCKFILE`` to point at another lock file, which is how the
failure demonstration runs against a scratch copy without touching ``uv.lock``.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

from tests.security.lockfile import (
    Policy,
    check,
    direct_runtime_dependencies,
    load_lock,
    load_policy,
    runtime_closure,
)

pytestmark = pytest.mark.security

REPO = Path(__file__).resolve().parents[2]
POLICY_PATH = Path(__file__).with_name("approved_runtime_packages.toml")


@pytest.fixture(scope="module")
def lock() -> dict[str, Any]:
    path = Path(os.environ.get("FOCUS_TRACKER_LOCKFILE", REPO / "uv.lock"))
    return load_lock(path)


@pytest.fixture(scope="module")
def policy() -> Policy:
    return load_policy(POLICY_PATH)


def test_runtime_closure_is_approved_and_has_no_forbidden_package(
    lock: dict[str, Any], policy: Policy
) -> None:
    assert check(runtime_closure(lock), policy) == []


def test_direct_runtime_dependencies_match_the_approved_direct_set(
    lock: dict[str, Any], policy: Policy
) -> None:
    assert direct_runtime_dependencies(lock) == set(policy.direct)


def test_approved_set_has_no_stale_entries(lock: dict[str, Any], policy: Policy) -> None:
    assert runtime_closure(lock) == set(policy.approved)


def test_policy_never_approves_a_forbidden_name(policy: Policy) -> None:
    overlap = [
        name
        for name in policy.approved
        if name in policy.forbidden or name.startswith(policy.forbidden_prefixes)
    ]
    assert overlap == []
