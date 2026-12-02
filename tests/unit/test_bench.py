"""The bench path: it reports per-stage numbers and only ever asks ORT for the CPU provider."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from focus_tracker import bench
from focus_tracker.core.tiers import PhoneModel, Tier
from focus_tracker.platform.power import FakePower
from focus_tracker.vision.models import (
    CPU_PROVIDER,
    MAX_THREADS,
    ModelIntegrityError,
    create_session,
)

MODELS = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "..", "models"))
needs_models = pytest.mark.skipif(
    not os.path.isfile(os.path.join(MODELS, "face_landmarks.onnx")), reason="models not present"
)


@needs_models
def test_bench_runs_the_real_pipeline_and_prints_a_table(
    capsys: pytest.CaptureFixture[str],
) -> None:
    fake = FakePower(cpu_seconds=0.0, peak_rss_bytes=100 * 1024 * 1024)
    results = bench.run_bench(MODELS, 1.5, Tier.ECO, fake)
    assert [r.tier for r in results] == [Tier.ECO]
    result = results[0]
    assert result.phone_model is PhoneModel.NANO
    assert result.frames >= 3
    assert result.achieved_fps <= result.target_fps + 1.0
    for stage in ("landmarks", "pose"):
        stats = result.stages[stage]
        assert stats is not None
        assert 0 < stats.p50_ms <= stats.p95_ms
    assert result.peak_rss_mb == pytest.approx(100.0)
    out = capsys.readouterr().out
    assert "eco" in out
    assert "landmarks p50/p95" in out


@needs_models
def test_bench_never_selects_a_gpu_provider_or_more_than_two_threads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import onnxruntime as ort

    seen: list[tuple[list[str], int]] = []
    real = ort.InferenceSession

    class Spy(real):  # type: ignore[misc]
        def __init__(self, data: bytes, sess_options: ort.SessionOptions, providers: list[str]):
            seen.append((list(providers), sess_options.intra_op_num_threads))
            super().__init__(data, sess_options=sess_options, providers=providers)

    monkeypatch.setattr(ort, "InferenceSession", Spy)
    bench.run_bench(MODELS, 0.5, Tier.ECO, FakePower())
    assert len(seen) == 2
    assert all(providers == [CPU_PROVIDER] for providers, _ in seen)
    assert all(1 <= threads <= MAX_THREADS for _, threads in seen)


def test_session_builder_used_by_bench_refuses_gpu_providers() -> None:
    with pytest.raises(ModelIntegrityError):
        create_session("yolox_nano", MODELS, 2, providers=("CUDAExecutionProvider",))
    with pytest.raises(ModelIntegrityError):
        create_session("yolox_nano", MODELS, 2, providers=("CUDAExecutionProvider", CPU_PROVIDER))


def test_rejects_a_non_positive_duration() -> None:
    with pytest.raises(ValueError):
        bench.run_bench(MODELS, 0)


def test_table_marks_missing_measurements_as_not_available() -> None:
    result = bench.BenchResult(
        Tier.HIGH, PhoneModel.SMALL, 30.0, 18.0, 90, dict.fromkeys(bench.STAGES), None, None
    )
    row = bench.format_results([result]).splitlines()[1]
    assert row.startswith("high")
    assert "yolox_s" in row
    assert "n/a" in row


def test_small_model_counts_as_fetched_only_when_the_file_exists(tmp_path: Path) -> None:
    manifest = Path(MODELS, "manifest.toml").read_text(encoding="utf-8")
    (tmp_path / "manifest.toml").write_text(manifest, encoding="utf-8")
    assert not bench.small_model_fetched(str(tmp_path))
    (tmp_path / "yolox_s.onnx").write_bytes(b"x")
    assert bench.small_model_fetched(str(tmp_path))
