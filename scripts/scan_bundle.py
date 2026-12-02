"""Scan a built bundle for network or telemetry code and write SHA256SUMS.

Why: the app promises no network access and ships only allowlisted packages. The scan
fails the release if the bundle contains a package outside the allowlist, a Qt
networking library, a banned framework, a TLS library, or a known telemetry marker,
instead of trusting that the excludes in the spec worked. Stdlib only.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import sys
from pathlib import Path

BANNED_NAME = re.compile(
    r"(QtNetwork|Qt6Network|QtWebEngine|Qt6WebEngine|QtQml|Qt6Qml|QtQuick|Qt6Quick"
    r"|mediapipe|torch|tensorflow|ultralytics|tflite"
    r"|(?:^|[\\/])(?:requests|urllib3|aiohttp|sentry_sdk|posthog|mixpanel)(?:[\\/.]|$))",
    re.IGNORECASE,
)
TELEMETRY_MARKERS = (
    b"sentry.io",
    b"google-analytics",
    b"segment.io",
    b"mixpanel.com",
    b"amplitude.com",
    b"posthog.com",
    b"crashlytics",
)
# Top-level folders allowed inside the onedir ``_internal`` directory: the runtime
# allowlist (tests/security/approved_runtime_packages.toml), the app and its models.
ALLOWED_PACKAGE_DIRS = frozenset(
    {"cv2", "focus_tracker", "models", "numpy", "numpy.libs", "onnxruntime", "PySide6", "shiboken6"}
)
ALLOWED_DIST_INFO = re.compile(
    r"^(numpy|onnxruntime|opencv_python_headless|pyside6_essentials|shiboken6)-[^/]+\.dist-info$",
    re.IGNORECASE,
)
BANNED_TOP_FILE = re.compile(r"^(_ssl\.|libssl|_asyncio\.|_overlapped\.)", re.IGNORECASE)
SKIP_SUFFIXES = frozenset({".onnx", ".pyd", ".dll", ".so"})
MAX_SCAN_BYTES = 64 * 1024 * 1024


def files_in(bundle: Path) -> list[Path]:
    """Every regular file under the bundle, sorted, without following symlinks."""
    return sorted(p for p in bundle.rglob("*") if p.is_file() and not p.is_symlink())


def package_findings(bundle: Path) -> list[str]:
    """One finding per top-level entry under ``_internal`` that is not allowed."""
    internal = bundle / "_internal"
    if not internal.is_dir():
        return []
    findings: list[str] = []
    for entry in sorted(internal.iterdir()):
        if entry.is_dir():
            if entry.name not in ALLOWED_PACKAGE_DIRS and not ALLOWED_DIST_INFO.match(entry.name):
                findings.append(f"package outside the runtime allowlist: _internal/{entry.name}")
        elif BANNED_TOP_FILE.match(entry.name):
            findings.append(f"network or TLS library: _internal/{entry.name}")
    return findings


def scan(bundle: Path) -> list[str]:
    """Return one finding per disallowed package, banned file name or telemetry marker.

    Native libraries and models are checked by name only: scanning binary blobs for
    URLs would flag every vendored licence string and teach people to ignore the scan.
    """
    findings = package_findings(bundle)
    for path in files_in(bundle):
        rel = path.relative_to(bundle).as_posix()
        if BANNED_NAME.search(rel):
            findings.append(f"banned module or library: {rel}")
            continue
        if path.suffix.lower() in SKIP_SUFFIXES or path.stat().st_size > MAX_SCAN_BYTES:
            continue
        data = path.read_bytes().lower()
        for marker in TELEMETRY_MARKERS:
            if marker in data:
                findings.append(f"telemetry marker {marker.decode()!r}: {rel}")
    return findings


def checksums(bundle: Path) -> str:
    """SHA256SUMS text for every file, paths relative to the bundle."""
    lines = []
    for path in files_in(bundle):
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        lines.append(f"{digest}  {path.relative_to(bundle).as_posix()}")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    """Scan, then write SHA256SUMS next to (not inside) the bundle. Exit 1 on findings."""
    parser = argparse.ArgumentParser(description="Scan a built bundle.")
    parser.add_argument("bundle", type=Path)
    parser.add_argument("--sums", type=Path, default=None)
    args = parser.parse_args(argv)
    findings = scan(args.bundle)
    for finding in findings:
        print(f"FAIL: {finding}")
    sums = args.sums or args.bundle.parent / "SHA256SUMS"
    sums.write_text(checksums(args.bundle), encoding="utf-8")
    print(f"scanned {len(files_in(args.bundle))} files, wrote {sums}")
    print("FAIL" if findings else "PASS")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
