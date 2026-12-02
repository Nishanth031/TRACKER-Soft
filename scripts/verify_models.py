"""Developer and CI tool: check every model file and the parity fixture against the manifest.

Why: a model swapped on disk, or an entry still marked pending, must fail loudly
before anything runs. Optional models that were never fetched are reported, not
failed. A fetched optional model is verified like any other. No network.

    uv run python scripts/verify_models.py        # exit 0 only if everything is pinned and matches
"""

from __future__ import annotations

import sys
from pathlib import Path

from focus_tracker.vision.models import ModelIntegrityError, load_verified_bytes, read_manifest

ROOT = Path(__file__).resolve().parents[1]
MODELS_DIR = ROOT / "models"
PARITY_FIXTURE = ROOT / "tests" / "fixtures" / "face" / "facemesh_reference.npz"


def verify(models_dir: Path, parity_fixture: Path) -> tuple[list[str], list[str]]:
    """Return (problems, report lines). Problems are non-empty when verification fails."""
    problems: list[str] = []
    notes: list[str] = []
    ok = 0
    try:
        specs = read_manifest(str(models_dir))
    except ModelIntegrityError as exc:
        return [str(exc)], notes
    for name, spec in specs.items():
        if spec.pending:
            problems.append(f"{name}: hash is pending in the manifest")
            continue
        if spec.optional and not (models_dir / spec.file).exists():
            notes.append(f"{name}: not fetched, optional")
            continue
        try:
            load_verified_bytes(name, str(models_dir))
        except ModelIntegrityError as exc:
            problems.append(str(exc))
        else:
            if spec.optional:
                notes.append(f"{name}: fetched and verified (optional)")
            else:
                ok += 1
    if not parity_fixture.is_file():
        problems.append(f"parity reference is pending: {parity_fixture.name} is missing")
    notes.insert(0, f"{ok} models OK")
    return problems, notes


def main() -> int:
    """Print the result and exit 1 on any problem."""
    problems, notes = verify(MODELS_DIR, PARITY_FIXTURE)
    for line in notes:
        print(line)
    for line in problems:
        print(f"FAIL: {line}", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
