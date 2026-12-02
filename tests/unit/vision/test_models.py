"""Specification of the model manifest, the verified loader and the fetch and verify scripts."""

from __future__ import annotations

import hashlib
import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

from focus_tracker.vision.models import (
    CPU_PROVIDER,
    ModelIntegrityError,
    ModelSpec,
    create_session,
    describe_ort_tensor,
    load_verified_bytes,
    parse_manifest,
    parse_tensor_specs,
    read_manifest,
    verify_bytes,
)

ROOT = Path(__file__).resolve().parents[3]
REAL_MODELS = ROOT / "models"
PAYLOAD = b"not really an onnx file"
DIGEST = hashlib.sha256(PAYLOAD).hexdigest()


def _toml(value: object) -> str:
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, int):
        return str(value)
    return f'"{value}"'


def _entry(name: str = "tiny", **overrides: object) -> str:
    fields: dict[str, object] = {
        "file": f"{name}.onnx",
        "source_url": "https://example.invalid/m.onnx",
        "licence": "MIT",
        "licence_url": "https://example.invalid/LICENSE",
        "bytes": len(PAYLOAD),
        "input_spec": "x:float32[1,2]",
        "output_spec": "y:float32[1,2]",
        "notes": "test",
        "sha256": DIGEST,
    }
    fields.update(overrides)
    lines = [f"[models.{name}]"]
    lines += [f"{key} = {_toml(value)}" for key, value in fields.items() if value is not None]
    return "\n".join(lines) + "\n"


def _write_models(tmp_path: Path, manifest: str, files: dict[str, bytes] | None = None) -> str:
    (tmp_path / "manifest.toml").write_text(manifest, encoding="utf-8")
    for name, data in (files if files is not None else {"tiny.onnx": PAYLOAD}).items():
        (tmp_path / name).write_bytes(data)
    return str(tmp_path)


def _load_script(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


fetch_models = _load_script("fetch_models")
verify_models = _load_script("verify_models")


class TestManifestParsing:
    def test_reads_a_complete_entry(self) -> None:
        specs = parse_manifest(_entry())
        assert specs["tiny"].sha256 == DIGEST
        assert specs["tiny"].bytes == len(PAYLOAD)
        assert not specs["tiny"].pending

    @pytest.mark.parametrize("key", ["file", "bytes", "input_spec", "output_spec", "licence"])
    def test_missing_required_key_is_rejected(self, key: str) -> None:
        with pytest.raises(ModelIntegrityError, match="missing keys"):
            parse_manifest(_entry(**{key: None}))

    def test_unknown_key_is_rejected(self) -> None:
        with pytest.raises(ModelIntegrityError, match="unknown keys"):
            parse_manifest(_entry(surprise="x"))

    def test_hash_and_pending_marker_together_are_rejected(self) -> None:
        with pytest.raises(ModelIntegrityError, match="exactly one"):
            parse_manifest(_entry(status="pending"))

    def test_neither_hash_nor_pending_marker_is_rejected(self) -> None:
        with pytest.raises(ModelIntegrityError, match="exactly one"):
            parse_manifest(_entry(sha256=None))

    def test_malformed_hash_is_rejected(self) -> None:
        with pytest.raises(ModelIntegrityError, match="64 lowercase hex"):
            parse_manifest(_entry(sha256="ABC"))

    @pytest.mark.parametrize("file", ["../evil.onnx", "sub/dir.onnx", "model.pkl", ".hidden.onnx"])
    def test_file_must_be_a_plain_onnx_name(self, file: str) -> None:
        with pytest.raises(ModelIntegrityError, match=r"plain .onnx"):
            parse_manifest(_entry(file=file))

    def test_two_models_cannot_share_a_file(self) -> None:
        text = _entry("a", file="same.onnx") + _entry("b", file="same.onnx")
        with pytest.raises(ModelIntegrityError, match="share one file"):
            parse_manifest(text)

    def test_invalid_toml_is_an_integrity_error(self) -> None:
        with pytest.raises(ModelIntegrityError, match="not valid TOML"):
            parse_manifest("[models.x\n")

    def test_missing_manifest_file_is_an_integrity_error(self, tmp_path: Path) -> None:
        with pytest.raises(ModelIntegrityError, match="cannot be read"):
            read_manifest(str(tmp_path))

    def test_committed_manifest_has_the_four_models_all_pinned(self) -> None:
        specs = read_manifest(str(REAL_MODELS))
        assert set(specs) == {"yunet_2023mar", "yolox_nano", "yolox_s", "face_landmarks"}
        assert specs["yolox_s"].optional
        assert not any(spec.pending for spec in specs.values())


class TestVerifiedLoading:
    def test_returns_the_bytes_when_the_hash_matches(self, tmp_path: Path) -> None:
        directory = _write_models(tmp_path, _entry())
        assert load_verified_bytes("tiny", directory) == PAYLOAD

    def test_a_tampered_byte_raises(self, tmp_path: Path) -> None:
        tampered = bytes([PAYLOAD[0] ^ 1]) + PAYLOAD[1:]
        directory = _write_models(tmp_path, _entry(), {"tiny.onnx": tampered})
        with pytest.raises(ModelIntegrityError, match="sha256"):
            load_verified_bytes("tiny", directory)

    def test_a_size_mismatch_fails_before_hashing(self, tmp_path: Path) -> None:
        directory = _write_models(tmp_path, _entry(), {"tiny.onnx": PAYLOAD + b"x"})
        with pytest.raises(ModelIntegrityError, match="size"):
            load_verified_bytes("tiny", directory)

    def test_a_missing_file_points_at_the_fetch_script(self, tmp_path: Path) -> None:
        directory = _write_models(tmp_path, _entry(optional=True), {})
        with pytest.raises(ModelIntegrityError, match="fetch_models"):
            load_verified_bytes("tiny", directory)

    def test_a_pending_entry_is_unusable(self, tmp_path: Path) -> None:
        directory = _write_models(tmp_path, _entry(sha256=None, status="pending"))
        with pytest.raises(ModelIntegrityError, match="pending"):
            load_verified_bytes("tiny", directory)

    def test_an_unknown_model_name_is_rejected(self, tmp_path: Path) -> None:
        directory = _write_models(tmp_path, _entry())
        with pytest.raises(ModelIntegrityError, match="unknown model"):
            load_verified_bytes("other", directory)

    def test_no_session_is_built_from_a_tampered_file(self, tmp_path: Path) -> None:
        directory = _write_models(tmp_path, _entry(), {"tiny.onnx": b"x" * len(PAYLOAD)})
        with pytest.raises(ModelIntegrityError):
            create_session("tiny", directory)


class TestSessions:
    def test_only_the_cpu_provider_is_used(self) -> None:
        session = create_session("yolox_nano", str(REAL_MODELS))
        assert session.get_providers() == [CPU_PROVIDER]

    def test_other_providers_are_refused(self) -> None:
        with pytest.raises(ModelIntegrityError, match="CPU"):
            create_session("yolox_nano", str(REAL_MODELS), providers=("CUDAExecutionProvider",))

    def test_threads_are_capped_at_two(self, monkeypatch: pytest.MonkeyPatch) -> None:
        import onnxruntime as ort

        seen: list[int] = []
        real = ort.InferenceSession

        def recording(
            data: bytes, sess_options: ort.SessionOptions, providers: list[str]
        ) -> object:
            seen.append(sess_options.intra_op_num_threads)
            return real(data, sess_options=sess_options, providers=providers)

        monkeypatch.setattr(ort, "InferenceSession", recording)
        create_session("yolox_nano", str(REAL_MODELS), threads=16)
        assert seen == [2]

    @pytest.mark.parametrize("name", ["yunet_2023mar", "yolox_nano", "face_landmarks"])
    def test_runtime_tensors_match_the_manifest_specs(self, name: str) -> None:
        spec = read_manifest(str(REAL_MODELS))[name]
        session = create_session(name, str(REAL_MODELS))
        inputs = [describe_ort_tensor(i.name, i.type, i.shape) for i in session.get_inputs()]
        outputs = [describe_ort_tensor(o.name, o.type, o.shape) for o in session.get_outputs()]
        assert inputs == parse_tensor_specs(spec.input_spec)
        assert outputs == parse_tensor_specs(spec.output_spec)

    def test_missing_optional_yolox_s_says_to_run_fetch(self, tmp_path: Path) -> None:
        manifest = (REAL_MODELS / "manifest.toml").read_text(encoding="utf-8")
        (tmp_path / "manifest.toml").write_text(manifest, encoding="utf-8")
        with pytest.raises(ModelIntegrityError, match="fetch_models"):
            create_session("yolox_s", str(tmp_path))


class TestTensorSpecs:
    def test_parses_dynamic_dims_and_several_tensors(self) -> None:
        parsed = parse_tensor_specs("a:float32[?,3];b:int64[2]")
        assert [(t.name, t.dtype, t.shape) for t in parsed] == [
            ("a", "float32", (None, 3)),
            ("b", "int64", (2,)),
        ]

    def test_rejects_free_text(self) -> None:
        with pytest.raises(ModelIntegrityError):
            parse_tensor_specs("pending")


class TestFetchScript:
    def _spec(self, **overrides: object) -> ModelSpec:
        return parse_manifest(_entry(**overrides))["tiny"]

    def test_download_with_the_right_hash_is_accepted(self) -> None:
        fetch_models.verify_download(PAYLOAD, self._spec())

    def test_download_with_a_wrong_hash_is_refused(self) -> None:
        with pytest.raises(ModelIntegrityError, match="sha256"):
            fetch_models.verify_download(b"y" * len(PAYLOAD), self._spec())

    def test_download_with_a_wrong_size_is_refused(self) -> None:
        with pytest.raises(ModelIntegrityError, match="size"):
            verify_bytes(PAYLOAD + b"!", self._spec())

    def test_plain_http_is_refused(self) -> None:
        with pytest.raises(ModelIntegrityError, match="non-https"):
            fetch_models.download("http://example.invalid/m.onnx")

    def test_recording_replaces_only_the_named_pending_marker(self) -> None:
        pending = {"sha256": None, "status": "pending"}
        text = _entry("a", **pending) + "\n" + _entry("b", **pending)
        updated = fetch_models.record_hash(text, "a", "f" * 64, 99)
        specs = parse_manifest(updated)
        assert specs["a"].sha256 == "f" * 64
        assert specs["a"].bytes == 99
        assert specs["b"].pending
        assert specs["b"].bytes == len(PAYLOAD)

    def test_recording_an_already_pinned_model_is_refused(self) -> None:
        with pytest.raises(ModelIntegrityError, match="not pending"):
            fetch_models.record_hash(_entry(), "tiny", "f" * 64, 1)

    def test_upstream_hash_covers_the_download_only_without_a_separate_upstream_url(self) -> None:
        same = self._spec(upstream_sha256="a" * 64)
        other = self._spec(upstream_sha256="a" * 64, upstream_url="https://example.invalid/o")
        assert fetch_models.upstream_applies_to_download(same)
        assert not fetch_models.upstream_applies_to_download(other)


class TestVerifyScript:
    def _fixture(self, tmp_path: Path) -> Path:
        path = tmp_path / "ref.npz"
        path.write_bytes(b"x")
        return path

    def test_passes_when_every_model_is_pinned_and_present(self, tmp_path: Path) -> None:
        directory = Path(_write_models(tmp_path, _entry()))
        problems, notes = verify_models.verify(directory, self._fixture(tmp_path))
        assert problems == []
        assert notes[0] == "1 models OK"

    def test_fails_while_an_entry_is_pending(self, tmp_path: Path) -> None:
        directory = Path(_write_models(tmp_path, _entry(sha256=None, status="pending")))
        problems, _ = verify_models.verify(directory, self._fixture(tmp_path))
        assert any("pending" in p for p in problems)

    def test_fails_while_the_parity_reference_is_missing(self, tmp_path: Path) -> None:
        directory = Path(_write_models(tmp_path, _entry()))
        problems, _ = verify_models.verify(directory, tmp_path / "missing.npz")
        assert any("parity reference is pending" in p for p in problems)

    def test_unfetched_optional_model_is_reported_not_failed(self, tmp_path: Path) -> None:
        directory = Path(_write_models(tmp_path, _entry(optional=True), {}))
        problems, notes = verify_models.verify(directory, self._fixture(tmp_path))
        assert problems == []
        assert "tiny: not fetched, optional" in notes

    def test_fails_on_a_tampered_file(self, tmp_path: Path) -> None:
        directory = Path(_write_models(tmp_path, _entry(), {"tiny.onnx": b"z" * len(PAYLOAD)}))
        problems, _ = verify_models.verify(directory, self._fixture(tmp_path))
        assert problems
