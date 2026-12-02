"""Model manifest and the verified loader.

Why: a model file is code-adjacent input to a native runtime. Every byte that
reaches ONNX Runtime is hashed against ``models/manifest.toml`` first, and the
session is built from those same bytes so the file cannot change between the
check and the load. Only ``os.path`` is used because ``pathlib`` pulls in
``urllib`` on CPython 3.12 and the worker must stay free of network modules.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final

if TYPE_CHECKING:
    import onnxruntime as ort

MANIFEST_NAME: Final = "manifest.toml"
CPU_PROVIDER: Final = "CPUExecutionProvider"
MAX_THREADS: Final = 2
FETCH_HINT: Final = "run `uv run python scripts/fetch_models.py` to fetch it"

_REQUIRED_KEYS: Final = frozenset(
    {"file", "source_url", "licence", "licence_url", "bytes", "input_spec", "output_spec", "notes"}
)
_OPTIONAL_KEYS: Final = frozenset(
    {
        "sha256",
        "status",
        "optional",
        "upstream_url",
        "upstream_sha256",
        "regeneration",
    }
)
_SHA256 = re.compile(r"[0-9a-f]{64}")
_SAFE_FILE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*\.onnx")
_MODEL_NAME = re.compile(r"[a-z][a-z0-9_]*")


class ModelIntegrityError(Exception):
    """A model is missing, pending, malformed in the manifest, or fails its hash or size check."""


@dataclass(frozen=True)
class ModelSpec:
    """One manifest entry; ``pending`` means no hash is recorded and the model is unusable."""

    name: str
    file: str
    sha256: str
    bytes: int
    input_spec: str
    output_spec: str
    source_url: str = ""
    licence: str = ""
    licence_url: str = ""
    notes: str = ""
    optional: bool = False
    pending: bool = False
    upstream_url: str = ""
    upstream_sha256: str = ""
    regeneration: str = ""


@dataclass(frozen=True)
class TensorSpec:
    """Expected name, element type and shape of one ONNX tensor; ``None`` is a dynamic dimension."""

    name: str
    dtype: str
    shape: tuple[int | None, ...]


def manifest_path(models_dir: str) -> str:
    """Location of the manifest inside a models directory."""
    return os.path.join(models_dir, MANIFEST_NAME)


def _text(table: Mapping[str, Any], key: str, name: str) -> str:
    value = table.get(key, "")
    if not isinstance(value, str):
        raise ModelIntegrityError(f"manifest: {name}.{key} must be a string")
    return value


def _spec_from_table(name: str, table: Mapping[str, Any]) -> ModelSpec:
    if not _MODEL_NAME.fullmatch(name):
        raise ModelIntegrityError(f"manifest: invalid model name {name!r}")
    unknown = set(table) - _REQUIRED_KEYS - _OPTIONAL_KEYS
    if unknown:
        raise ModelIntegrityError(f"manifest: {name} has unknown keys {sorted(unknown)}")
    missing = _REQUIRED_KEYS - set(table)
    if missing:
        raise ModelIntegrityError(f"manifest: {name} is missing keys {sorted(missing)}")
    has_hash = "sha256" in table
    pending = table.get("status") == "pending"
    if has_hash == pending:
        raise ModelIntegrityError(
            f'manifest: {name} needs exactly one of sha256 or status = "pending"'
        )
    if "status" in table and not pending:
        raise ModelIntegrityError(f'manifest: {name}.status can only be "pending"')
    digest = _text(table, "sha256", name)
    if has_hash and not _SHA256.fullmatch(digest):
        raise ModelIntegrityError(f"manifest: {name}.sha256 is not 64 lowercase hex digits")
    size = table["bytes"]
    if isinstance(size, bool) or not isinstance(size, int) or size <= 0:
        raise ModelIntegrityError(f"manifest: {name}.bytes must be a positive integer")
    optional = table.get("optional", False)
    if not isinstance(optional, bool):
        raise ModelIntegrityError(f"manifest: {name}.optional must be a boolean")
    file = _text(table, "file", name)
    if not _SAFE_FILE.fullmatch(file):
        raise ModelIntegrityError(f"manifest: {name}.file must be a plain .onnx file name")
    upstream = _text(table, "upstream_sha256", name)
    if upstream and not _SHA256.fullmatch(upstream):
        raise ModelIntegrityError(
            f"manifest: {name}.upstream_sha256 is not 64 lowercase hex digits"
        )
    return ModelSpec(
        name=name,
        file=file,
        sha256=digest,
        bytes=size,
        input_spec=_text(table, "input_spec", name),
        output_spec=_text(table, "output_spec", name),
        source_url=_text(table, "source_url", name),
        licence=_text(table, "licence", name),
        licence_url=_text(table, "licence_url", name),
        notes=_text(table, "notes", name),
        optional=optional,
        pending=pending,
        upstream_url=_text(table, "upstream_url", name),
        upstream_sha256=_text(table, "upstream_sha256", name),
        regeneration=_text(table, "regeneration", name),
    )


def parse_manifest(text: str) -> dict[str, ModelSpec]:
    """Parse manifest text; unknown or missing keys are errors, never silently ignored."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ModelIntegrityError(f"manifest is not valid TOML: {exc}") from exc
    extra = set(data) - {"models"}
    models = data.get("models")
    if extra or not isinstance(models, dict) or not models:
        raise ModelIntegrityError("manifest must contain only a non-empty [models.*] table")
    specs: dict[str, ModelSpec] = {}
    for name, table in models.items():
        if not isinstance(table, dict):
            raise ModelIntegrityError(f"manifest: {name} must be a table")
        specs[name] = _spec_from_table(name, table)
    files = [s.file for s in specs.values()]
    if len(files) != len(set(files)):
        raise ModelIntegrityError("manifest: two models share one file")
    return specs


def read_manifest(models_dir: str) -> dict[str, ModelSpec]:
    """Read ``manifest.toml`` from ``models_dir``."""
    path = manifest_path(models_dir)
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
    except OSError as exc:
        raise ModelIntegrityError("manifest.toml cannot be read") from exc
    return parse_manifest(text)


def verify_bytes(data: bytes, spec: ModelSpec) -> None:
    """Check size and SHA-256 of ``data`` against ``spec``; pure, so the fetch script reuses it."""
    if spec.pending:
        raise ModelIntegrityError(f"{spec.name}: hash is pending in the manifest")
    if len(data) != spec.bytes:
        raise ModelIntegrityError(f"{spec.name}: size {len(data)} does not match {spec.bytes}")
    actual = hashlib.sha256(data).hexdigest()
    if not hmac.compare_digest(actual, spec.sha256):
        raise ModelIntegrityError(f"{spec.name}: sha256 {actual} does not match the manifest")


def _spec(name: str, models_dir: str) -> ModelSpec:
    specs = read_manifest(models_dir)
    if name not in specs:
        raise ModelIntegrityError(f"unknown model {name!r}")
    return specs[name]


def load_verified_bytes(name: str, models_dir: str) -> bytes:
    """Return the model bytes after the manifest hash check, read once so nothing can swap them."""
    spec = _spec(name, models_dir)
    if spec.pending:
        raise ModelIntegrityError(f"{name}: hash is pending in the manifest")
    try:
        with open(os.path.join(models_dir, spec.file), "rb") as handle:
            data = handle.read()
    except FileNotFoundError as exc:
        raise ModelIntegrityError(f"{name}: {spec.file} is missing; {FETCH_HINT}") from exc
    except OSError as exc:
        raise ModelIntegrityError(f"{name}: {spec.file} cannot be read") from exc
    verify_bytes(data, spec)
    return data


def create_session(
    name: str,
    models_dir: str,
    threads: int = 2,
    providers: Sequence[str] = (CPU_PROVIDER,),
) -> ort.InferenceSession:
    """Build an ONNX Runtime session from verified bytes.

    Threads are capped at two so inference cannot take over a student's laptop.
    Anything but the CPU provider must be passed explicitly by the caller.
    """
    import onnxruntime as ort

    if tuple(providers) != (CPU_PROVIDER,):
        raise ModelIntegrityError("only the CPU execution provider is allowed")
    data = load_verified_bytes(name, models_dir)
    options = ort.SessionOptions()
    options.intra_op_num_threads = max(1, min(threads, MAX_THREADS))
    options.inter_op_num_threads = 1
    # The default spin-wait kept about two cores busy at 5 fps in the M5 bench (ADR 0007).
    options.add_session_config_entry("session.intra_op.allow_spinning", "0")
    return ort.InferenceSession(data, sess_options=options, providers=list(providers))


_TENSOR = re.compile(r"(?P<name>[\w.:/-]+):(?P<dtype>\w+)\[(?P<dims>[^\]]*)\]")
_ORT_DTYPES: Final = {
    "tensor(float)": "float32",
    "tensor(float16)": "float16",
    "tensor(int64)": "int64",
    "tensor(uint8)": "uint8",
}


def parse_tensor_specs(text: str) -> list[TensorSpec]:
    """Parse ``name:dtype[d0,d1,...]`` items separated by semicolons; ``?`` marks a dynamic dim."""
    specs: list[TensorSpec] = []
    for item in text.split(";"):
        match = _TENSOR.fullmatch(item.strip())
        if match is None:
            raise ModelIntegrityError(f"tensor spec {item.strip()!r} is not name:dtype[dims]")
        dims = tuple(
            None if part.strip() == "?" else int(part) for part in match["dims"].split(",")
        )
        specs.append(TensorSpec(match["name"], match["dtype"], dims))
    return specs


def describe_ort_tensor(name: str, ort_type: str, shape: Sequence[object]) -> TensorSpec:
    """Normalise an ORT input or output description into a ``TensorSpec``."""
    dims = tuple(d if isinstance(d, int) else None for d in shape)
    return TensorSpec(name, _ORT_DTYPES.get(ort_type, ort_type), dims)
