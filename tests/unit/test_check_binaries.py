"""Specification of scripts/check_binaries.py."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "check_binaries", ROOT / "scripts" / "check_binaries.py"
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["check_binaries"] = module
    spec.loader.exec_module(module)
    return module


cb = _load()


@pytest.mark.parametrize(
    "path",
    ["tests/fixtures/a.png", "docs/media/shot.GIF", "tests/fixtures/clip.mp4", "src/x.py"],
)
def test_allowed_paths(path: str) -> None:
    assert cb.problems(path, 100) == []


@pytest.mark.parametrize("path", ["src/x.png", "A.PNG", "../outside/a.mp4", "data/frames.npy"])
def test_media_outside_allowed_dirs_is_rejected(path: str) -> None:
    assert cb.problems(path, 100)


def test_windows_separators_are_normalised() -> None:
    assert cb.problems("tests\\fixtures\\a.png", 100) == []
    assert cb.problems("src\\a.png", 100)


@pytest.mark.parametrize("name", ["m.pt", "m.pth", "m.pkl", "m.pickle", "m.tflite", "m.h5"])
def test_unsafe_model_formats_rejected_even_in_fixtures(name: str) -> None:
    assert cb.problems(f"tests/fixtures/{name}", 10)


def test_size_threshold() -> None:
    assert cb.problems("src/data.txt", cb.MAX_FILE_BYTES) == []
    assert cb.problems("src/data.txt", cb.MAX_FILE_BYTES + 1)


def test_onnx_models_exempt_from_file_limit() -> None:
    assert cb.problems("models/face.onnx", 20 * cb.MB) == []
    assert cb.problems("src/face.onnx", 20 * cb.MB)


def test_main_reports_and_skips_missing_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    Path("bad.png").write_bytes(b"x")
    Path("ok.txt").write_text("hi", encoding="utf-8")
    assert cb.main(["ok.txt", "deleted.txt"]) == 0
    assert cb.main(["ok.txt", "bad.png"]) == 1
    assert "bad.png" in capsys.readouterr().err


def test_media_dirs_match_the_pre_tool_hook() -> None:
    hook = ROOT / ".claude" / "hooks" / "pre_tool_guard.py"
    if not hook.exists():
        pytest.skip("hook not written yet")
    text = hook.read_text(encoding="utf-8")
    for directory in cb.ALLOWED_MEDIA_DIRS:
        assert directory.rstrip("/") in text, directory
