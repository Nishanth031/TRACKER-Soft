"""Build the onedir bundle with PyInstaller, then prune what the app never loads.

Why: PyInstaller's Qt hooks copy translations, QML trees and a software OpenGL
renderer that a QtWidgets-only app does not use. Removing them after the build keeps
the bundle inside the size budget. PyInstaller is a build tool only and is never
imported by the app (see ADR 0009).
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPEC = ROOT / "packaging" / "focus_tracker.spec"
DIST = ROOT / "dist"
WORK = ROOT / "build"
BUNDLE_NAME = "FocusTracker"

# The live camera uses the OS capture backend; the FFmpeg plugin only decodes video files,
# which the packaged UI never opens, and it is 40 MB.
PRUNE_DIR_NAMES = frozenset({"translations", "qml", "examples", "docs", "doc"})
PRUNE_FILE_GLOBS = (
    "Qt6Network*",
    "Qt6Qml*",
    "Qt6Quick*",
    "Qt6WebEngine*",
    "Qt63D*",
    "Qt6Multimedia*",
    "Qt6Pdf*",
    "Qt6VirtualKeyboard*",
    "opengl32sw*",
    "d3dcompiler*",
    "QtNetwork*",
    "QtQml*",
    "QtQuick*",
    "opencv_videoio_ffmpeg*",
)
PRUNE_PLUGIN_DIRS = ("networkinformation", "tls", "qmltooling", "multimedia")


def run_pyinstaller() -> None:
    """Invoke PyInstaller as a module with an argv list, never through a shell."""
    argv = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--distpath",
        str(DIST),
        "--workpath",
        str(WORK),
        str(SPEC),
    ]
    subprocess.run(argv, check=True, cwd=ROOT)  # noqa: S603


def prune(bundle: Path) -> list[Path]:
    """Delete unused Qt payload from the bundle and return what was removed.

    Model files are never touched, whatever their names.
    """
    removed: list[Path] = []
    for path in sorted(bundle.rglob("*"), key=lambda p: len(p.parts)):
        if not path.exists() or path.is_symlink():
            continue
        parts = path.relative_to(bundle).parts
        if "models" in parts:
            continue
        if path.is_dir() and (
            path.name in PRUNE_DIR_NAMES or (path.name in PRUNE_PLUGIN_DIRS and "plugins" in parts)
        ):
            shutil.rmtree(path)
            removed.append(path)
        elif path.is_file() and any(path.match(g) for g in PRUNE_FILE_GLOBS):
            path.unlink()
            removed.append(path)
    return removed


def main() -> int:
    """Build and prune; return a process exit code."""
    run_pyinstaller()
    bundle = DIST / BUNDLE_NAME
    removed = prune(bundle)
    print(f"pruned {len(removed)} paths")
    if not ((bundle / f"{BUNDLE_NAME}.exe").exists() or (bundle / BUNDLE_NAME).exists()):
        print("FAIL: executable missing after build")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
