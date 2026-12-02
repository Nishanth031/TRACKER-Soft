"""``focus-tracker bench``: run the real pipeline per tier and report what it cost.

Why: tier numbers must come from measurement, not from the table in the report. Each
tier runs the real models in-process on the committed synthetic face frame, paced at the
tier's frame rate with late frames dropped, with ONNX Runtime capped at two threads.
Peak memory is the process-wide peak, so it only grows across tiers run in one process.
"""

from __future__ import annotations

import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

import numpy as np

from focus_tracker.core.tiers import PhoneModel, Tier, TierProfile, profile_for
from focus_tracker.platform.power import CpuMeter, PowerProbe, get_power
from focus_tracker.vision.camera import source_from_spec
from focus_tracker.vision.models import MAX_THREADS, read_manifest
from focus_tracker.vision.pipeline import Pipeline

STAGES: Final = ("detect", "landmarks", "pose", "phone")
WARMUP_FRAMES: Final = 3
DEFAULT_SECONDS: Final = 10.0
FACE_FIXTURE: Final = str(
    Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "face" / "face_frame.png"
)


@dataclass(frozen=True, slots=True)
class StageStats:
    p50_ms: float
    p95_ms: float
    samples: int


@dataclass(frozen=True, slots=True)
class BenchResult:
    tier: Tier
    phone_model: PhoneModel
    target_fps: float
    achieved_fps: float
    frames: int
    stages: dict[str, StageStats | None]
    cpu_pct: float | None
    peak_rss_mb: float | None


def small_model_fetched(models_dir: str) -> bool:
    """YOLOX-S is optional and git-ignored; it counts as fetched when the file is present."""
    spec = read_manifest(models_dir).get(PhoneModel.SMALL.value)
    return spec is not None and (Path(models_dir) / spec.file).is_file()


def _build_pipeline(models_dir: str, profile: TierProfile) -> Pipeline:
    from focus_tracker.vision.face_detector import YuNetDetector
    from focus_tracker.vision.landmarks import OnnxLandmarkModel
    from focus_tracker.vision.models import create_session, load_verified_bytes
    from focus_tracker.vision.phone import YoloxPhoneDetector

    detector = YuNetDetector.from_bytes(load_verified_bytes("yunet_2023mar", models_dir))
    landmarks = OnnxLandmarkModel(create_session("face_landmarks", models_dir, MAX_THREADS))
    phone = YoloxPhoneDetector(create_session(profile.phone_model.value, models_dir, MAX_THREADS))
    return Pipeline(detector, landmarks, phone, profile.phone_every, time.perf_counter)


def _stats(values: Sequence[float]) -> StageStats | None:
    if not values:
        return None
    arr = np.asarray(values, dtype=np.float64)
    return StageStats(float(np.percentile(arr, 50)), float(np.percentile(arr, 95)), len(values))


def _bench_tier(
    models_dir: str, seconds: float, tier: Tier, small: bool, power: PowerProbe
) -> BenchResult:
    profile = profile_for(tier, small)
    pipeline = _build_pipeline(models_dir, profile)
    needed = int(profile.fps * seconds) + WARMUP_FRAMES + 2
    source = source_from_spec(
        {"kind": "synthetic", "image_path": FACE_FIXTURE, "present": needed, "absent": 1}
    )
    samples: dict[str, list[float]] = {stage: [] for stage in STAGES}
    try:
        for _ in range(WARMUP_FRAMES):
            frame = source.read()
            if frame is None:
                raise RuntimeError("synthetic source ended during warm-up")
            pipeline.process(frame)
        meter = CpuMeter(power)
        interval = 1.0 / profile.fps
        start = time.perf_counter()
        deadline = start
        frames = 0
        while time.perf_counter() - start < seconds:
            frame = source.read()
            if frame is None:
                break
            signal = pipeline.process(frame)
            frames += 1
            for timing in signal.timings:
                if timing.stage in samples:
                    samples[timing.stage].append(timing.ms)
            deadline += interval
            now = time.perf_counter()
            if deadline > now:
                time.sleep(deadline - now)
            else:
                deadline = now
        elapsed = time.perf_counter() - start
        cpu = meter.sample()
    finally:
        source.release()
    rss = power.peak_rss_bytes()
    return BenchResult(
        tier=tier,
        phone_model=profile.phone_model,
        target_fps=profile.fps,
        achieved_fps=frames / elapsed if elapsed > 0 else 0.0,
        frames=frames,
        stages={stage: _stats(values) for stage, values in samples.items()},
        cpu_pct=cpu,
        peak_rss_mb=None if rss is None else rss / (1024 * 1024),
    )


def format_results(results: Sequence[BenchResult]) -> str:
    """Plain table: one row per tier, latency as p50/p95 in ms."""
    header = f"{'tier':<9}{'model':<12}{'fps':>11}{'cpu %':>8}{'rss MB':>9}  " + "  ".join(
        f"{s + ' p50/p95':<16}" for s in STAGES
    )
    lines = [header]
    for r in results:
        cells = []
        for stage in STAGES:
            st = r.stages[stage]
            cells.append(f"{'n/a':<16}" if st is None else f"{st.p50_ms:6.1f}/{st.p95_ms:<9.1f}")
        cpu = "n/a" if r.cpu_pct is None else f"{r.cpu_pct:.1f}"
        rss = "n/a" if r.peak_rss_mb is None else f"{r.peak_rss_mb:.0f}"
        fps = f"{r.achieved_fps:.1f}/{r.target_fps:g}"
        lines.append(
            f"{r.tier.label:<9}{r.phone_model.value:<12}{fps:>11}{cpu:>8}{rss:>9}  "
            + "  ".join(cells)
        )
    return "\n".join(lines)


def run_bench(
    models_dir: str,
    seconds: float = DEFAULT_SECONDS,
    tier: Tier | None = None,
    power: PowerProbe | None = None,
) -> list[BenchResult]:
    """Benchmark one tier, or Eco, Balanced and High in that order when ``tier`` is None.

    Prints the table and returns the results. Models are loaded only through
    ``create_session``, which accepts the CPU provider and nothing else.
    """
    if seconds <= 0:
        raise ValueError("seconds must be positive")
    probe = power if power is not None else get_power()
    small = small_model_fetched(models_dir)
    tiers = [Tier.ECO, Tier.BALANCED, Tier.HIGH] if tier is None else [Tier(tier)]
    results = [_bench_tier(models_dir, seconds, t, small, probe) for t in tiers]
    print(format_results(results))
    return results


if __name__ == "__main__":
    from focus_tracker.cli import DEFAULT_MODELS_DIR

    run_bench(DEFAULT_MODELS_DIR)
