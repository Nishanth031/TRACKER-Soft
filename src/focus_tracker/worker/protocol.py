"""Wire format between the worker and the parent.

The child sends one JSON document per ``send_bytes`` call. The parent reads with a
hard length cap, parses strictly (no NaN or Infinity, UTF-8 only) and validates
through the core dataclasses, so a misbehaving child can at worst produce a
``SchemaError``. ``Connection.send`` and ``recv`` are never used because they
pickle. Status codes are a closed set so no path or personal text can cross.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Final, Literal, NoReturn, Protocol, get_args

from focus_tracker.core.errors import SchemaError
from focus_tracker.core.signals import (
    SCHEMA_VERSION,
    SignalFrame,
    check_mapping,
    check_schema_version,
)

MAX_MESSAGE_BYTES: Final = 16384


class Channel(Protocol):
    """The byte-level subset of ``multiprocessing.connection.Connection`` the worker uses.

    ``Pipe`` returns a different class on Windows and POSIX; this keeps typing
    honest on both and leaves out ``send`` and ``recv``, which pickle.
    """

    def send_bytes(self, buf: bytes, /) -> None: ...

    def recv_bytes(self, maxlength: int | None = None, /) -> bytes: ...

    def poll(self, timeout: float | None = 0.0, /) -> bool: ...

    def close(self) -> None: ...


StatusKind = Literal["ready", "stopped", "error", "security"]

STATUS_CODES: Final[frozenset[str]] = frozenset(
    {
        "ok",
        "tier_eco",
        "tier_balanced",
        "tier_high",
        "released",
        "release_failed",
        "camera_open_failed",
        "model_integrity",
        "model_missing",
        "pipeline_failed",
        "worker_died",
        "message_invalid",
        "message_too_large",
        "network_attempt",
        "worker_crashed",
    }
)

_KINDS: Final[dict[str, StatusKind]] = {k: k for k in get_args(StatusKind)}
_ENVELOPE_KEYS: Final = frozenset({"type", "body"})
_STATUS_KEYS: Final = frozenset({"kind", "code", "schema_version"})


@dataclass(frozen=True, slots=True)
class WorkerStatus:
    """A lifecycle notice from the worker: a fixed kind and a fixed code, never free text."""

    kind: StatusKind
    code: str
    schema_version: int = SCHEMA_VERSION

    def __post_init__(self) -> None:
        check_schema_version("schema_version", self.schema_version)
        if self.kind not in get_args(StatusKind):
            raise SchemaError(f"status.kind: unknown kind {self.kind!r}")
        if self.code not in STATUS_CODES:
            raise SchemaError(f"status.code: unknown code {self.code!r}")


def encode(msg: SignalFrame | WorkerStatus) -> bytes:
    """Serialise a message, refusing non-finite numbers and anything over the size cap."""
    if isinstance(msg, SignalFrame):
        envelope = {"type": "signal", "body": msg.to_dict()}
    else:
        body = {"kind": msg.kind, "code": msg.code, "schema_version": msg.schema_version}
        envelope = {"type": "status", "body": body}
    try:
        raw = json.dumps(envelope, allow_nan=False, separators=(",", ":")).encode("utf-8")
    except ValueError as exc:
        raise SchemaError(f"message is not strict JSON: {exc}") from exc
    if len(raw) > MAX_MESSAGE_BYTES:
        raise SchemaError(f"message is {len(raw)} bytes, the cap is {MAX_MESSAGE_BYTES}")
    return raw


def _reject_constant(token: str) -> NoReturn:
    raise SchemaError(f"non-finite constant {token} is not allowed")


def decode(raw: bytes) -> SignalFrame | WorkerStatus:
    """Parse and validate one message from the worker; raise ``SchemaError`` on any defect."""
    if len(raw) > MAX_MESSAGE_BYTES:
        raise SchemaError(f"message is {len(raw)} bytes, the cap is {MAX_MESSAGE_BYTES}")
    try:
        document = json.loads(raw.decode("utf-8"), parse_constant=_reject_constant)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise SchemaError(f"message is not valid JSON: {type(exc).__name__}") from exc
    envelope = check_mapping("message", document, _ENVELOPE_KEYS)
    kind_of_message, body = envelope["type"], envelope["body"]
    if kind_of_message == "signal":
        if not isinstance(body, dict):
            raise SchemaError("message.body: expected an object")
        return SignalFrame.from_dict(body)
    if kind_of_message == "status":
        fields = check_mapping("status", body, _STATUS_KEYS)
        check_schema_version("schema_version", fields["schema_version"])
        kind, code = fields["kind"], fields["code"]
        if not isinstance(kind, str) or kind not in _KINDS:
            raise SchemaError("status.kind: unknown kind")
        if not isinstance(code, str):
            raise SchemaError("status.code: expected a string")
        return WorkerStatus(kind=_KINDS[kind], code=code)
    raise SchemaError("message.type: expected 'signal' or 'status'")
