"""The wire format: strict JSON, a hard length cap, the exact schema and a fixed status set."""

from __future__ import annotations

import json

import pytest

from focus_tracker.core.errors import SchemaError
from focus_tracker.core.signals import JSONValue
from focus_tracker.worker.protocol import MAX_MESSAGE_BYTES, WorkerStatus, decode, encode

from .fakes import make_signal


def _signal_body() -> dict[str, JSONValue]:
    return make_signal(4).to_dict()


def _raw(envelope: object) -> bytes:
    return json.dumps(envelope).encode()


def test_a_signal_frame_round_trips() -> None:
    frame = make_signal(7)
    assert decode(encode(frame)) == frame


def test_a_status_round_trips() -> None:
    status = WorkerStatus(kind="stopped", code="released")
    assert decode(encode(status)) == status


def test_encoded_messages_fit_the_cap() -> None:
    assert len(encode(make_signal(1))) < MAX_MESSAGE_BYTES


def test_oversize_input_is_rejected_before_parsing() -> None:
    with pytest.raises(SchemaError, match="cap"):
        decode(b" " * (MAX_MESSAGE_BYTES + 1))


@pytest.mark.parametrize("token", ["NaN", "Infinity", "-Infinity"])
def test_non_finite_constants_are_rejected(token: str) -> None:
    text = json.dumps({"type": "signal", "body": _signal_body()})
    assert '"t_mono": 4.0' in text
    with pytest.raises(SchemaError, match="non-finite"):
        decode(text.replace('"t_mono": 4.0', f'"t_mono": {token}').encode())


@pytest.mark.parametrize("raw", [b"", b"not json", b"\xff\xfe", b"[]", b"null", b"1"])
def test_garbage_is_rejected(raw: bytes) -> None:
    with pytest.raises(SchemaError):
        decode(raw)


def test_deeply_nested_input_is_rejected_not_crashed() -> None:
    with pytest.raises(SchemaError):
        decode(b"[" * 5000 + b"]" * 5000)


def test_an_unknown_envelope_key_is_rejected() -> None:
    with pytest.raises(SchemaError, match="unknown"):
        decode(_raw({"type": "signal", "body": _signal_body(), "extra": 1}))


def test_an_unknown_message_type_is_rejected() -> None:
    with pytest.raises(SchemaError, match="type"):
        decode(_raw({"type": "pickle", "body": {}}))


def test_an_extra_signal_key_is_rejected() -> None:
    body = _signal_body() | {"window_title": "secret"}
    with pytest.raises(SchemaError, match="unknown"):
        decode(_raw({"type": "signal", "body": body}))


def test_a_wrong_schema_version_is_rejected() -> None:
    body = _signal_body() | {"schema_version": 2}
    with pytest.raises(SchemaError, match="version"):
        decode(_raw({"type": "signal", "body": body}))


def test_an_out_of_range_value_is_rejected() -> None:
    body = _signal_body() | {"face_confidence": 1.5}
    with pytest.raises(SchemaError):
        decode(_raw({"type": "signal", "body": body}))


def test_a_signal_body_that_is_not_an_object_is_rejected() -> None:
    with pytest.raises(SchemaError, match="object"):
        decode(_raw({"type": "signal", "body": [1]}))


def test_a_status_with_a_free_text_code_is_rejected() -> None:
    body = {"kind": "error", "code": "C:/Users/someone/secret.png", "schema_version": 1}
    with pytest.raises(SchemaError, match="code"):
        decode(_raw({"type": "status", "body": body}))


def test_a_status_with_an_unknown_kind_is_rejected() -> None:
    body = {"kind": "boom", "code": "ok", "schema_version": 1}
    with pytest.raises(SchemaError, match="kind"):
        decode(_raw({"type": "status", "body": body}))


def test_a_status_with_a_wrong_version_is_rejected() -> None:
    body = {"kind": "ready", "code": "ok", "schema_version": 9}
    with pytest.raises(SchemaError, match="version"):
        decode(_raw({"type": "status", "body": body}))


def test_a_status_with_a_non_string_code_is_rejected() -> None:
    body = {"kind": "ready", "code": 5, "schema_version": 1}
    with pytest.raises(SchemaError, match="code"):
        decode(_raw({"type": "status", "body": body}))


def test_constructing_a_status_with_an_unknown_code_fails() -> None:
    with pytest.raises(SchemaError):
        WorkerStatus(kind="error", code="whatever")
