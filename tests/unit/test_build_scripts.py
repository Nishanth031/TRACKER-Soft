"""Specification of the packaging helpers: entry point, prune, scan and SBOM."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


build = _load("build_exe", ROOT / "scripts" / "build_exe.py")
scan = _load("scan_bundle", ROOT / "scripts" / "scan_bundle.py")
sbom = _load("sbom", ROOT / "scripts" / "sbom.py")
entry = _load("entry", ROOT / "packaging" / "entry.py")


def _touch(path: Path, data: bytes = b"x") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def test_entry_adds_bundled_models_dir_when_absent() -> None:
    argv = entry.with_models_default(["--theme", "dark"])
    assert argv[:2] == ["--theme", "dark"]
    assert argv[2] == "--models-dir"
    assert Path(argv[3]).name == "models"


def test_entry_respects_an_explicit_models_dir() -> None:
    assert entry.with_models_default(["--models-dir", "x"]) == ["--models-dir", "x"]
    assert entry.with_models_default(["--models-dir=x"]) == ["--models-dir=x"]


def test_prune_removes_qt_payload_but_never_models(tmp_path: Path) -> None:
    _touch(tmp_path / "PySide6" / "translations" / "qt_de.qm")
    _touch(tmp_path / "PySide6" / "Qt6Network.dll")
    _touch(tmp_path / "PySide6" / "Qt6Core.dll")
    _touch(tmp_path / "cv2" / "opencv_videoio_ffmpeg510_64.dll")
    _touch(tmp_path / "models" / "docs" / "keep.onnx")
    removed = build.prune(tmp_path)
    assert len(removed) == 3
    assert (tmp_path / "PySide6" / "Qt6Core.dll").exists()
    assert (tmp_path / "models" / "docs" / "keep.onnx").exists()
    assert not (tmp_path / "PySide6" / "Qt6Network.dll").exists()


def test_scan_flags_banned_libraries_and_telemetry_strings(tmp_path: Path) -> None:
    _touch(tmp_path / "PySide6" / "QtNetwork.pyd")
    _touch(tmp_path / "torch" / "init.py")
    _touch(tmp_path / "app" / "mod.py", b"url = 'https://o1.ingest.sentry.io/1'")
    findings = scan.scan(tmp_path)
    assert len(findings) == 3


def test_scan_passes_a_clean_bundle_and_checksums_every_file(tmp_path: Path) -> None:
    _touch(tmp_path / "a.py", b"print(1)")
    _touch(tmp_path / "PySide6" / "Qt6Core.dll")
    assert scan.scan(tmp_path) == []
    lines = scan.checksums(tmp_path).splitlines()
    assert len(lines) == 2
    assert all(len(line.split("  ")[0]) == 64 for line in lines)


def test_sbom_lists_only_the_runtime_closure() -> None:
    lock = {
        "package": [
            {
                "name": "focus-tracker",
                "version": "0.0.0",
                "dependencies": [{"name": "numpy"}, {"name": "Foo_Bar"}],
            },
            {"name": "numpy", "version": "2.5.5"},
            {"name": "foo-bar", "version": "1.0", "dependencies": [{"name": "leaf"}]},
            {"name": "leaf", "version": "0.1"},
            {"name": "pyinstaller", "version": "6.22.3"},
        ]
    }
    doc = sbom.build_sbom(lock)
    assert doc["bomFormat"] == "CycloneDX"
    assert doc["specVersion"] == "1.5"
    names = [c["name"] for c in doc["components"]]
    assert names == ["foo-bar", "leaf", "numpy"]
    assert doc["components"][2]["purl"] == "pkg:pypi/numpy@2.5.5"


def test_scan_flags_any_package_outside_the_runtime_allowlist(tmp_path: Path) -> None:
    internal = tmp_path / "_internal"
    for name in ("numpy", "PySide6", "yaml", "charset_normalizer"):
        (internal / name).mkdir(parents=True)
    (internal / "numpy-2.5.5.dist-info").mkdir()
    (internal / "_ssl.pyd").write_bytes(b"x")
    (internal / "_socket.pyd").write_bytes(b"x")
    findings = scan.scan(tmp_path)
    assert any("_internal/yaml" in f for f in findings)
    assert any("_internal/charset_normalizer" in f for f in findings)
    assert any("_ssl.pyd" in f for f in findings)
    assert not any(n in f for f in findings for n in ("numpy", "PySide6", "_socket"))


def test_entry_dispatches_worker_flag_to_the_worker_without_the_ui(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from focus_tracker.worker import launcher

    seen: list[list[str]] = []
    monkeypatch.setattr(launcher, "run_worker", lambda argv: seen.append(list(argv)) or 7)
    sys.modules.pop("focus_tracker.ui.app", None)
    assert entry.dispatch(["--worker", "models", "{}", "2"]) == 7
    assert seen == [["models", "{}", "2"]]
    assert "focus_tracker.ui.app" not in sys.modules


def test_entry_runs_the_ui_with_the_models_default_otherwise(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from focus_tracker.ui import app

    seen: list[list[str]] = []
    monkeypatch.setattr(app, "main", lambda argv: seen.append(list(argv)) or 0)
    assert entry.dispatch(["--theme", "dark"]) == 0
    assert seen[0][:2] == ["--theme", "dark"]
    assert "--models-dir" in seen[0]
