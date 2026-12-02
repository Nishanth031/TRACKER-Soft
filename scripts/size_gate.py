"""Repository and bundle size gate.

Why: the repo must stay small enough to clone quickly and must never quietly
accumulate recordings or model weights; the packaged app has a hard size budget.
Stdlib only so it runs before any dependency is installed.
"""

from __future__ import annotations

import argparse
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

MB = 1024 * 1024
REPO_CAP = 100 * MB
BUNDLE_TARGET = 250 * MB
BUNDLE_CAP = 400 * MB
FIXTURE_VIDEO_CAP = 20 * MB
MODELS_CAP = 45 * MB
VIDEO_SUFFIXES = frozenset({".mp4", ".avi", ".mov", ".mkv", ".webm", ".y4m"})
EXCLUDE_DIRS = frozenset(
    {
        ".git",
        ".venv",
        "dist",
        "build",
        "__pycache__",
        ".mypy_cache",
        ".ruff_cache",
        ".pytest_cache",
        "eval_data",
        "htmlcov",
    }
)


@dataclass
class Report:
    """Outcome of one gate run."""

    repo_total: int = 0
    bundle_total: int | None = None
    violations: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    top: list[tuple[Path, int]] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return not self.violations


def human(size: int) -> str:
    """Format a byte count for humans."""
    value = float(size)
    for unit in ("B", "KB", "MB"):
        if value < 1024:
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} GB"


def walk_sizes(root: Path, exclude: frozenset[str] | set[str]) -> list[tuple[Path, int]]:
    """Return (path, size) for every regular file under root, skipping excluded dirs.

    Symlinks are neither followed nor counted: a link could point outside the
    repo and make the total meaningless.
    """
    found: list[tuple[Path, int]] = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = [
            d for d in dirnames if d not in exclude and not Path(dirpath, d).is_symlink()
        ]
        for name in filenames:
            path = Path(dirpath, name)
            if path.is_symlink():
                continue
            found.append((path, path.stat().st_size))
    return found


def evaluate(repo: Path, bundle: Path | None, top: int = 20) -> Report:
    """Apply every size rule to the repo (and bundle, when given)."""
    report = Report()
    files = walk_sizes(repo, EXCLUDE_DIRS)
    report.repo_total = sum(size for _, size in files)
    report.top = sorted(files, key=lambda item: (-item[1], str(item[0])))[:top]

    if report.repo_total > REPO_CAP:
        report.violations.append(f"repo is {human(report.repo_total)}, cap is {human(REPO_CAP)}")

    fixtures = repo / "tests" / "fixtures"
    for path, size in files:
        if (
            path.suffix.lower() in VIDEO_SUFFIXES
            and fixtures in path.parents
            and size > FIXTURE_VIDEO_CAP
        ):
            report.violations.append(
                f"fixture video {path.relative_to(repo).as_posix()} is {human(size)}, "
                f"cap is {human(FIXTURE_VIDEO_CAP)}"
            )

    models = repo / "models"
    models_total = sum(size for path, size in files if models in path.parents)
    if models_total > MODELS_CAP:
        report.violations.append(f"models/ is {human(models_total)}, cap is {human(MODELS_CAP)}")

    if bundle is not None:
        report.bundle_total = sum(size for _, size in walk_sizes(bundle, set()))
        if report.bundle_total > BUNDLE_CAP:
            report.violations.append(
                f"bundle is {human(report.bundle_total)}, cap is {human(BUNDLE_CAP)}"
            )
        elif report.bundle_total > BUNDLE_TARGET:
            report.warnings.append(
                f"bundle is {human(report.bundle_total)}, target is {human(BUNDLE_TARGET)}"
            )
    return report


def main(argv: list[str] | None = None) -> int:
    """CLI entry point: 0 on pass, 1 on any violation."""
    parser = argparse.ArgumentParser(description="Repository and bundle size gate.")
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--bundle", type=Path, default=None)
    parser.add_argument("--top", type=int, default=20)
    args = parser.parse_args(argv)

    report = evaluate(args.repo, args.bundle, args.top)
    print(f"Repo total: {human(report.repo_total)} ({report.repo_total} bytes)")
    if report.bundle_total is not None:
        print(f"Bundle total: {human(report.bundle_total)}")
    print(f"Largest {args.top} files:")
    for path, size in report.top:
        print(f"  {human(size):>10}  {path.relative_to(args.repo).as_posix()}")
    for warning in report.warnings:
        print(f"WARNING: {warning}")
    for violation in report.violations:
        print(f"FAIL: {violation}")
    print("PASS" if report.passed else "FAIL")
    return 0 if report.passed else 1


if __name__ == "__main__":
    sys.exit(main())
