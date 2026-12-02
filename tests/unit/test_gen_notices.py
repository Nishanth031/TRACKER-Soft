"""Specification of the notices generator: the committed file matches the lock and manifest."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "gen_notices", ROOT / "scripts" / "gen_notices.py"
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["gen_notices"] = module
    spec.loader.exec_module(module)
    return module


gen = _load()


def test_committed_notices_are_up_to_date() -> None:
    committed = (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    assert committed == gen.render(), "run: uv run python scripts/gen_notices.py"


def test_every_runtime_package_and_every_manifest_model_is_listed() -> None:
    text = (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    for name in (
        "numpy",
        "onnxruntime",
        "opencv-python-headless",
        "pyside6-essentials",
        "yunet_2023mar",
        "yolox_nano",
        "face_landmarks",
    ):
        assert f"| {name}" in text


def test_dev_tools_are_not_in_the_runtime_closure() -> None:
    lock = {
        "package": [
            {"name": "focus-tracker", "dependencies": [{"name": "numpy"}]},
            {"name": "numpy", "version": "1"},
            {"name": "pytest", "version": "9"},
        ]
    }
    assert [p["name"] for p in gen.runtime_closure(lock)] == ["numpy"]


def test_a_package_missing_from_the_environment_still_gets_a_row() -> None:
    row = gen.package_row({"name": "not-installed-xyz", "version": "1.0"})
    assert row.startswith("| not-installed-xyz | 1.0 | see package |")
