"""Specification of the allowlist helper using small synthetic lock files."""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

from tests.security.lockfile import (
    Policy,
    check,
    load_lock,
    load_policy,
    normalize,
    runtime_closure,
)

LOCKS = Path(__file__).resolve().parents[1] / "fixtures" / "lockfiles"
POLICY_PATH = Path(__file__).resolve().parents[1] / "security" / "approved_runtime_packages.toml"


@pytest.fixture
def policy() -> Policy:
    return load_policy(POLICY_PATH)


def closure_of(name: str, extras: frozenset[str] = frozenset()) -> set[str]:
    return runtime_closure(load_lock(LOCKS / name), extras=extras)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("MediaPipe", "mediapipe"), ("media_pipe", "media-pipe"), ("A..B__c", "a-b-c")],
)
def test_normalize_follows_pep_503(raw: str, expected: str) -> None:
    assert normalize(raw) == expected


def test_clean_lock_passes(policy: Policy) -> None:
    assert closure_of("clean.lock") == {"numpy"}
    assert check(closure_of("clean.lock"), policy) == []


def test_transitive_forbidden_package_is_reported_by_name(policy: Policy) -> None:
    violations = check(closure_of("with_mediapipe.lock"), policy)
    assert violations == ["forbidden package in runtime closure: mediapipe"]


def test_forbidden_direct_package_is_reported_by_name(policy: Policy) -> None:
    violations = check(closure_of("unknown_package.lock"), policy)
    assert violations == ["forbidden package in runtime closure: requests"]


def test_dev_group_packages_are_ignored(policy: Policy) -> None:
    closure = closure_of("dev_only_forbidden.lock")
    assert "torch" not in closure
    assert check(closure, policy) == []


def test_unlisted_package_is_flagged_as_unapproved() -> None:
    policy = Policy(frozenset({"numpy"}), frozenset(), ())
    assert check({"numpy", "pillow"}, policy) == ["unapproved package in runtime closure: pillow"]


def test_forbidden_prefix_is_flagged(policy: Policy) -> None:
    assert check({"NVIDIA_cuda_runtime"}, policy) == [
        "forbidden package prefix in runtime closure: nvidia-cuda-runtime"
    ]


@pytest.mark.parametrize("spelling", ["MediaPipe", "media_pipe", "MEDIAPIPE"])
def test_forbidden_match_is_case_and_separator_insensitive(spelling: str) -> None:
    policy = Policy(frozenset(), frozenset({"mediapipe", "media-pipe"}), ())
    assert len(check({spelling}, policy)) == 1


def test_every_version_of_a_package_is_followed() -> None:
    assert "packaging" in closure_of("extras_and_markers.lock")


def test_extra_on_an_edge_pulls_optional_dependencies_of_that_package() -> None:
    assert "torch" in closure_of("extras_and_markers.lock")


def test_root_extras_are_included_only_when_requested() -> None:
    assert "nvidia-cudnn-cu12" not in closure_of("extras_and_markers.lock")
    assert "nvidia-cudnn-cu12" in closure_of("extras_and_markers.lock", frozenset({"gpu"}))


def test_missing_root_raises() -> None:
    with pytest.raises(ValueError, match="not found"):
        runtime_closure({"package": []})


def test_policy_details_cover_every_approved_package(policy: Policy) -> None:
    with POLICY_PATH.open("rb") as handle:
        details = tomllib.load(handle)["details"]
    assert {normalize(n) for n in details} == set(policy.approved)
    assert all(d["reason"] and d["licence"] for d in details.values())
