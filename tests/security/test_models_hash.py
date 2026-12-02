"""Every committed model must match its pinned SHA-256; the manifest is the only source of trust."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from focus_tracker.cli import main
from focus_tracker.vision.models import read_manifest

pytestmark = pytest.mark.security

MODELS = Path(__file__).resolve().parents[2] / "models"
SPECS = read_manifest(str(MODELS))


@pytest.mark.parametrize("name", sorted(SPECS))
def test_model_file_matches_the_manifest(name: str) -> None:
    spec = SPECS[name]
    path = MODELS / spec.file
    if spec.optional and not path.exists():
        pytest.skip(f"{name} is optional and not fetched")
    data = path.read_bytes()
    assert len(data) == spec.bytes
    assert hashlib.sha256(data).hexdigest() == spec.sha256


def test_no_entry_is_pending() -> None:
    assert [n for n, s in SPECS.items() if s.pending] == []


def test_no_unlisted_onnx_file_sits_in_models() -> None:
    listed = {spec.file for spec in SPECS.values()}
    assert {p.name for p in MODELS.glob("*.onnx")} <= listed


def test_cli_verify_succeeds_on_the_committed_models() -> None:
    assert main(["verify", "--models-dir", str(MODELS)]) == 0


def test_cli_verify_fails_on_a_tampered_model(tmp_path: Path) -> None:
    manifest = (MODELS / "manifest.toml").read_bytes()
    (tmp_path / "manifest.toml").write_bytes(manifest)
    (tmp_path / SPECS["yunet_2023mar"].file).write_bytes(b"\0" * SPECS["yunet_2023mar"].bytes)
    assert main(["verify", "--models-dir", str(tmp_path)]) == 1
