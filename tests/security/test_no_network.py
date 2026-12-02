"""The worker holds camera frames, so it must not load or reach any network stack."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from focus_tracker.worker.tripwire import FORBIDDEN_MODULES

from .worker_probe import ProbeRun, run_probe

pytestmark = pytest.mark.security

ROOT = Path(__file__).resolve().parents[2]
WORKER = ROOT / "src" / "focus_tracker" / "worker"
MODELS = ROOT / "models"
FACE_FRAME = ROOT / "tests" / "fixtures" / "face" / "face_frame.png"
ENV_GATE = "FOCUS_TRACKER_ALLOW_NETWORK"
BANNED_IMPORTS = FORBIDDEN_MODULES | {
    "pathlib",
    "socket",
    "pickle",
    "shelve",
    "multiprocessing",
    "importlib.resources",
}
ALLOWED_SOCKET_IMPORTERS = {"tripwire.py"}


def _imported_names(source: str) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
            names.update(f"{node.module}.{alias.name}" for alias in node.names)
    return names


def test_worker_modules_import_no_network_capable_library() -> None:
    offenders: list[str] = []
    for path in sorted(WORKER.glob("*.py")):
        for name in _imported_names(path.read_text(encoding="utf-8")):
            top = name.split(".")[0]
            if name in BANNED_IMPORTS or top in BANNED_IMPORTS:
                if top == "socket" and path.name in ALLOWED_SOCKET_IMPORTERS:
                    continue
                offenders.append(f"{path.name}: {name}")
    assert offenders == []


def test_the_worker_never_reads_the_script_only_network_env_gate() -> None:
    mentions = [p.name for p in WORKER.glob("*.py") if ENV_GATE in p.read_text(encoding="utf-8")]
    assert mentions == []


def test_worker_never_reads_the_environment() -> None:
    reads = [
        f"{p.name}: {node.attr}"
        for p in WORKER.glob("*.py")
        for node in ast.walk(ast.parse(p.read_text(encoding="utf-8")))
        if isinstance(node, ast.Attribute) and node.attr in {"environ", "getenv"}
    ]
    assert reads == []


def test_importing_the_heavy_libraries_in_a_spawned_child_loads_no_banned_module() -> None:
    run = run_probe("import", str(MODELS), {})
    assert run.probe["forbidden_loaded"] == []
    assert not run.probe["pathlib_loaded"]
    assert run.probe["attempts"] == 0


@pytest.fixture(scope="module")
def full_run() -> ProbeRun:
    pytest.importorskip("focus_tracker.vision.pipeline")
    pytest.importorskip("focus_tracker.vision.models")
    if not FACE_FRAME.is_file() or not (MODELS / "manifest.toml").is_file():
        pytest.skip("face fixture or models not committed yet")
    spec = {"kind": "synthetic", "image_path": str(FACE_FRAME)}
    return run_probe("network", str(MODELS), spec)


def test_a_full_pipeline_run_loads_no_banned_module(full_run: ProbeRun) -> None:
    assert full_run.statuses[-1] == ("stopped", "released")
    assert full_run.probe["forbidden_loaded"] == []
    assert not full_run.probe["pathlib_loaded"]


def test_a_full_pipeline_run_makes_no_network_attempt(full_run: ProbeRun) -> None:
    assert full_run.probe["attempts"] == 0
    assert ("security", "network_attempt") not in full_run.statuses
