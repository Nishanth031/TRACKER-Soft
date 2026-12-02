"""Specification of scripts/size_gate.py."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("size_gate", ROOT / "scripts" / "size_gate.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["size_gate"] = module
    spec.loader.exec_module(module)
    return module


sg = _load()


def _write(path: Path, size: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\0" * size)


def test_excluded_directories_are_not_counted(tmp_path: Path) -> None:
    _write(tmp_path / "src" / "a.py", 10)
    _write(tmp_path / ".venv" / "big.bin", 5000)
    _write(tmp_path / "eval_data" / "clip.mp4", 5000)
    sizes = dict(sg.walk_sizes(tmp_path, sg.EXCLUDE_DIRS))
    assert sizes == {tmp_path / "src" / "a.py": 10}


def test_symlinks_are_not_followed(tmp_path: Path) -> None:
    target = tmp_path / "outside"
    _write(target / "x.bin", 100)
    repo = tmp_path / "repo"
    repo.mkdir()
    try:
        (repo / "link").symlink_to(target, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks unavailable")
    assert sg.walk_sizes(repo, set()) == []


def test_small_repo_passes(tmp_path: Path) -> None:
    _write(tmp_path / "a.txt", 100)
    report = sg.evaluate(tmp_path, None)
    assert report.passed
    assert report.repo_total == 100


def test_repo_over_cap_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sg, "REPO_CAP", 50)
    _write(tmp_path / "a.txt", 100)
    report = sg.evaluate(tmp_path, None)
    assert not report.passed
    assert "repo is" in report.violations[0]


def test_fixture_video_cap_applies_only_to_fixtures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sg, "FIXTURE_VIDEO_CAP", 10)
    _write(tmp_path / "docs" / "media" / "demo.mp4", 100)
    assert sg.evaluate(tmp_path, None).passed
    _write(tmp_path / "tests" / "fixtures" / "clip.MP4", 100)
    report = sg.evaluate(tmp_path, None)
    assert not report.passed
    assert "tests/fixtures/clip.MP4" in report.violations[0]


def test_models_cap(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sg, "MODELS_CAP", 50)
    _write(tmp_path / "models" / "a.onnx", 30)
    assert sg.evaluate(tmp_path, None).passed
    _write(tmp_path / "models" / "b.onnx", 30)
    assert not sg.evaluate(tmp_path, None).passed


def test_top_list_is_largest_first_and_limited(tmp_path: Path) -> None:
    for name, size in (("a", 1), ("b", 30), ("c", 20), ("d", 10)):
        _write(tmp_path / name, size)
    report = sg.evaluate(tmp_path, None, top=3)
    assert [p.name for p, _ in report.top] == ["b", "c", "d"]


def test_bundle_warns_above_target_and_fails_above_cap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sg, "BUNDLE_TARGET", 100)
    monkeypatch.setattr(sg, "BUNDLE_CAP", 200)
    repo = tmp_path / "repo"
    bundle = tmp_path / "bundle"
    repo.mkdir()
    _write(bundle / "app.bin", 50)
    ok = sg.evaluate(repo, bundle)
    assert ok.passed
    assert not ok.warnings
    _write(bundle / "more.bin", 100)
    warned = sg.evaluate(repo, bundle)
    assert warned.passed
    assert warned.warnings
    _write(bundle / "most.bin", 100)
    assert not sg.evaluate(repo, bundle).passed


def test_main_exit_codes_and_output(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _write(tmp_path / "a.txt", 10)
    assert sg.main(["--repo", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "PASS" in out
    assert "a.txt" in out


def test_human_sizes() -> None:
    assert sg.human(512) == "512 B"
    assert sg.human(2 * 1024 * 1024) == "2.0 MB"
