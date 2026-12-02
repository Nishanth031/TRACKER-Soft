"""Developer tool: download models into ``models/`` and verify them against the manifest.

Why: this is the only place model bytes enter the repo. It is the only script
allowed to use the network, it is never imported by the app, and it refuses any
file whose SHA-256 differs from the manifest. For an entry whose hash is still
pending it prints the computed hash and writes it into the manifest only with
``--record`` (the first-creation path), after you have reviewed it.

    uv run python scripts/fetch_models.py                 # every model that has a hash
    uv run python scripts/fetch_models.py yolox_s         # one model, including optional ones
    uv run python scripts/fetch_models.py NAME --record [--expect SHA256]
    uv run python scripts/fetch_models.py NAME --cross-check   # also hash the upstream_url copy
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import sys
import tempfile
import urllib.request
from pathlib import Path
from typing import Any
from urllib.error import URLError

from focus_tracker.vision.models import (
    ModelIntegrityError,
    ModelSpec,
    read_manifest,
    verify_bytes,
)

ROOT = Path(__file__).resolve().parents[1]
MODELS_DIR = ROOT / "models"
MAX_DOWNLOAD = 64 * 1024 * 1024
CHUNK = 1 << 20
TIMEOUT_S = 60


class _HttpsOnlyRedirects(urllib.request.HTTPRedirectHandler):
    """Refuse a redirect off HTTPS so a model cannot be served over plain HTTP."""

    def redirect_request(
        self, req: Any, fp: Any, code: Any, msg: Any, headers: Any, newurl: Any
    ) -> Any:
        if not str(newurl).startswith("https://"):
            raise URLError(f"refusing non-https redirect to {newurl}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download(url: str) -> bytes:
    """Fetch ``url`` into memory over HTTPS, capped at ``MAX_DOWNLOAD`` bytes."""
    if not url.startswith("https://"):
        raise ModelIntegrityError(f"refusing non-https url {url}")
    opener = urllib.request.build_opener(_HttpsOnlyRedirects)
    chunks: list[bytes] = []
    total = 0
    with opener.open(url, timeout=TIMEOUT_S) as response:
        while block := response.read(CHUNK):
            total += len(block)
            if total > MAX_DOWNLOAD:
                raise ModelIntegrityError(f"download of {url} exceeds {MAX_DOWNLOAD} bytes")
            chunks.append(block)
    return b"".join(chunks)


def verify_download(data: bytes, spec: ModelSpec) -> None:
    """Refuse bytes that do not match the manifest; a pure function so tests need no network."""
    verify_bytes(data, spec)


def upstream_applies_to_download(spec: ModelSpec) -> bool:
    """``upstream_sha256`` covers the download only when no other upstream_url is named."""
    return bool(spec.upstream_sha256) and spec.upstream_url in ("", spec.source_url)


def record_hash(manifest_text: str, name: str, digest: str, size: int) -> str:
    """Return the manifest with the pending marker of ``name`` replaced by its hash and size."""
    start = manifest_text.find(f"[models.{name}]")
    if start < 0:
        raise ModelIntegrityError(f"{name} is not in the manifest")
    end = manifest_text.find("\n[models.", start + 1)
    end = len(manifest_text) if end < 0 else end
    section = manifest_text[start:end]
    if 'status = "pending"' not in section:
        raise ModelIntegrityError(f"{name} is not pending; its hash is already recorded")
    section = section.replace('status = "pending"', f'sha256 = "{digest}"')
    section = re.sub(r"(?m)^bytes = \d+$", f"bytes = {size}", section)
    return manifest_text[:start] + section + manifest_text[end:]


def _write_atomic(path: Path, data: bytes) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".part")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        Path(tmp).replace(path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _cross_check(spec: ModelSpec, primary: bytes) -> None:
    other = download(spec.upstream_url)
    digest = hashlib.sha256(other).hexdigest()
    print(f"{spec.name}: upstream_url copy sha256 {digest} ({len(other)} bytes)")
    if spec.upstream_sha256 and digest != spec.upstream_sha256:
        raise ModelIntegrityError(f"{spec.name}: upstream_url copy differs from upstream_sha256")
    if spec.upstream_url.endswith(".onnx"):
        verdict = "byte-identical to" if other == primary else "DIFFERENT from"
        print(f"{spec.name}: upstream_url copy is {verdict} the download")


def fetch_one(spec: ModelSpec, record: bool, expect: str, cross_check: bool) -> None:
    """Download one model, print its hash, then verify, record or install it."""
    data = download(spec.source_url)
    digest = hashlib.sha256(data).hexdigest()
    print(f"{spec.name}: sha256 {digest} ({len(data)} bytes)")
    if upstream_applies_to_download(spec) and digest != spec.upstream_sha256:
        raise ModelIntegrityError(
            f"{spec.name}: differs from upstream-reported {spec.upstream_sha256}"
        )
    if cross_check and spec.upstream_url and spec.upstream_url != spec.source_url:
        _cross_check(spec, data)
    target = MODELS_DIR / spec.file
    if spec.pending:
        if expect and digest != expect:
            raise ModelIntegrityError(f"{spec.name}: differs from the expected {expect}")
        if not record:
            raise ModelIntegrityError(
                f"{spec.name}: hash is pending. Review the hash above, then rerun with --record."
            )
        manifest = MODELS_DIR / "manifest.toml"
        updated = record_hash(manifest.read_text(encoding="utf-8"), spec.name, digest, len(data))
        manifest.write_text(updated, encoding="utf-8", newline="\n")
        print(f"{spec.name}: recorded in manifest.toml")
    else:
        verify_download(data, spec)
    _write_atomic(target, data)
    print(f"{spec.name}: wrote {target.relative_to(ROOT)}")


def main(argv: list[str] | None = None) -> int:
    """Fetch the named models, or every non-optional one with a recorded hash."""
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("names", nargs="*", help="model names; default is all non-optional")
    parser.add_argument("--record", action="store_true", help="write the hash of a pending model")
    parser.add_argument("--expect", default="", help="refuse unless the hash equals this value")
    parser.add_argument(
        "--cross-check", action="store_true", help="also hash the upstream_url copy"
    )
    args = parser.parse_args(argv)
    specs = read_manifest(str(MODELS_DIR))
    names = args.names or [n for n, s in specs.items() if not s.optional and not s.pending]
    unknown = [n for n in names if n not in specs]
    if unknown:
        print(f"fetch_models: unknown model {unknown}", file=sys.stderr)
        return 2
    for name in names:
        try:
            fetch_one(specs[name], args.record, args.expect, args.cross_check)
        except (ModelIntegrityError, URLError, OSError) as exc:
            print(f"fetch_models: REFUSED: {exc}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
