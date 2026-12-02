"""Pre-commit hook: keep large files, media and pickled models out of the repo.

Why: recordings and frames are personal data, and pickle-based model formats can
execute code on load. Only the fixtures and docs media folders may hold media.
"""

from __future__ import annotations

import sys
from pathlib import Path, PurePosixPath

MB = 1024 * 1024
MAX_FILE_BYTES = 1 * MB
ALLOWED_MEDIA_DIRS = ("tests/fixtures/", "docs/media/")
MEDIA_SUFFIXES = frozenset(
    {
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".bmp",
        ".webp",
        ".tif",
        ".tiff",
        ".mp4",
        ".avi",
        ".mov",
        ".mkv",
        ".webm",
        ".y4m",
        ".npy",
    }
)
FORBIDDEN_SUFFIXES = frozenset({".pt", ".pth", ".pkl", ".pickle", ".tflite", ".h5"})


def _normalise(path: str) -> str:
    text = path.replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    return text


def problems(path: str, size: int) -> list[str]:
    """Return the rule violations for one file (empty means it is fine).

    Media inside the allowed folders is exempt from the 1 MB limit because
    scripts/size_gate.py caps fixture videos separately.
    """
    rel = _normalise(path)
    suffix = PurePosixPath(rel).suffix.lower()
    found: list[str] = []
    in_media_dir = rel.startswith(ALLOWED_MEDIA_DIRS)

    if suffix in FORBIDDEN_SUFFIXES:
        found.append(f"{rel}: {suffix} files are forbidden (unsafe or unreviewed model format)")
    if suffix in MEDIA_SUFFIXES and not in_media_dir:
        found.append(f"{rel}: media is only allowed under tests/fixtures/ or docs/media/")
    is_model = rel.startswith("models/") and suffix == ".onnx"
    exempt = is_model or (in_media_dir and suffix in MEDIA_SUFFIXES)
    if size > MAX_FILE_BYTES and not exempt:
        found.append(f"{rel}: {size / MB:.1f} MB exceeds the {MAX_FILE_BYTES // MB} MB file limit")
    return found


def main(argv: list[str]) -> int:
    """Check every file name given by pre-commit; 1 if any violates a rule."""
    failures: list[str] = []
    for name in argv:
        path = Path(name)
        if not path.is_file():
            continue
        failures.extend(problems(name, path.stat().st_size))
    for line in failures:
        print(line, file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
