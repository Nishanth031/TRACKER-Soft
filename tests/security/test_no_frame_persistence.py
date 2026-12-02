"""Camera frames and landmarks live in memory only: nothing may write them out."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from .worker_probe import run_probe

pytestmark = pytest.mark.security

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src" / "focus_tracker"
MODELS = ROOT / "models"
FACE_FRAME = ROOT / "tests" / "fixtures" / "face" / "face_frame.png"
SCANNED = ("vision", "worker")
WRITER_ATTRS = {
    "imwrite",
    "VideoWriter",
    "tofile",
    "save",
    "savez",
    "savez_compressed",
    "savetxt",
    "write_bytes",
    "write_text",
    "dump",
}
WRITE_MODES = set("wax+")


def writer_calls(source: str) -> list[str]:
    """Describe every call that could persist data: writer methods and ``open`` for writing."""
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Attribute) and func.attr in WRITER_ATTRS:
            found.append(f"line {node.lineno}: .{func.attr}(")
        if isinstance(func, ast.Name) and func.id == "open":
            mode = node.args[1] if len(node.args) > 1 else None
            for keyword in node.keywords:
                if keyword.arg == "mode":
                    mode = keyword.value
            if isinstance(mode, ast.Constant) and WRITE_MODES & set(str(mode.value)):
                found.append(f"line {node.lineno}: open(..., write mode)")
            elif mode is not None and not isinstance(mode, ast.Constant):
                found.append(f"line {node.lineno}: open(..., non-constant mode)")
    return found


def test_vision_and_worker_contain_no_call_that_writes_files() -> None:
    offenders = {
        str(path.relative_to(ROOT)): calls
        for package in SCANNED
        for path in sorted((SRC / package).glob("*.py"))
        if (calls := writer_calls(path.read_text(encoding="utf-8")))
    }
    assert offenders == {}


def test_the_scanner_flags_each_kind_of_writer() -> None:
    source = (
        "import cv2\n"
        "cv2.imwrite('a.png', f)\n"
        "frame.tofile('b')\n"
        "open('c', 'wb')\n"
        "open('d', mode='a')\n"
        "open('e', m)\n"
        "open('f')\n"
        "open('g', 'rb')\n"
    )
    assert len(writer_calls(source)) == 5


@pytest.mark.skipif(
    not FACE_FRAME.is_file() or not (MODELS / "manifest.toml").is_file(),
    reason="face fixture or models not committed yet",
)
def test_a_full_worker_run_writes_no_file_and_calls_no_writer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pytest.importorskip("focus_tracker.vision.pipeline")
    temp_dir, data_dir, cwd = (tmp_path / name for name in ("temp", "data", "cwd"))
    for directory in (temp_dir, data_dir, cwd):
        directory.mkdir()
    monkeypatch.chdir(cwd)
    for variable in ("TMP", "TEMP", "TMPDIR"):
        monkeypatch.setenv(variable, str(temp_dir))
    for variable in ("LOCALAPPDATA", "APPDATA", "XDG_DATA_HOME", "FOCUS_TRACKER_DATA_DIR"):
        monkeypatch.setenv(variable, str(data_dir))
    watched = [str(temp_dir), str(data_dir), str(cwd)]
    spec = {"kind": "synthetic", "image_path": str(FACE_FRAME)}
    run = run_probe("persistence", str(MODELS), spec, watch_dirs=watched)
    assert run.statuses[-1] == ("stopped", "released")
    assert run.frames > 0
    assert run.probe["writes"] == []
    assert sorted(run.probe["before"]) == sorted(watched)
    assert run.probe["after"] == run.probe["before"]
    assert all(listing == [] for listing in run.probe["after"].values())
    assert [p.name for p in tmp_path.rglob("*") if p.is_file()] == []


def test_the_probe_counters_and_listings_notice_a_write(tmp_path: Path) -> None:
    run = run_probe("selftest", str(MODELS), {"kind": "blank"}, watch_dirs=[str(tmp_path)])
    assert "builtins.open" in run.probe["writes"]
    assert "audit:open" in run.probe["writes"]
    assert run.probe["before"][str(tmp_path)] == []
    assert run.probe["after"][str(tmp_path)] == ["slipped:0"]
