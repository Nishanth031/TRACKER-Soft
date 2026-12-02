"""The calibration wizard accepts steady, visible phases and explains every rejection."""

from __future__ import annotations

import random

import pytest

from focus_tracker.core.calibrate import (
    PHASE_ORDER,
    PHASE_SECONDS,
    CalibrationPhase,
    CalibrationRecorder,
    FailureKind,
    PhaseOutcome,
)
from focus_tracker.core.signals import SignalFrame

HZ = 10.0


def frame(
    t: float,
    yaw: float | None = 0.0,
    pitch: float | None = 0.0,
    ear: float | None = 0.3,
    face: bool = True,
    conf: float = 0.95,
) -> SignalFrame:
    return SignalFrame(
        seq=int(t * 1000),
        t_mono=t,
        face_present=face,
        face_confidence=conf,
        yaw_deg=yaw,
        pitch_deg=pitch,
        roll_deg=0.0,
        ear=ear,
        iris_offset=(0.0, 0.0),
        phone_ran=False,
        phones=(),
        timings=(),
    )


def record(
    rec: CalibrationRecorder,
    start: float,
    yaw: float = 0.0,
    pitch: float = 0.0,
    ear: float = 0.3,
    jitter: float = 0.0,
    seed: int = 1,
    **kw: object,
) -> PhaseOutcome:
    """Run the current phase for its full duration with optional gaussian jitter."""
    rng = random.Random(seed)  # noqa: S311  deterministic test jitter
    rec.start_phase(start)
    seconds = PHASE_SECONDS[rec.phase] if rec.phase else 0.0
    for i in range(int(seconds * HZ)):
        rec.add(
            frame(
                start + i / HZ,
                yaw + rng.gauss(0, jitter),
                pitch + rng.gauss(0, jitter),
                ear,
                **kw,  # type: ignore[arg-type]
            )
        )
    return rec.finish_phase()


def complete(rec: CalibrationRecorder) -> None:
    assert record(rec, 0.0, yaw=3.0, pitch=2.0, ear=0.31).ok
    assert record(rec, 20.0, yaw=3.0, pitch=-25.0, ear=0.2).ok
    assert record(rec, 40.0, yaw=5.0, pitch=-35.0, ear=0.25).ok


def test_the_whole_wizard_takes_between_20_and_30_seconds() -> None:
    assert 20.0 <= CalibrationRecorder().total_seconds <= 30.0
    assert sum(PHASE_SECONDS.values()) == CalibrationRecorder().total_seconds


def test_phases_run_in_the_order_screen_desk_phone() -> None:
    rec = CalibrationRecorder()
    seen: list[CalibrationPhase] = []
    while rec.phase is not None:
        seen.append(rec.phase)
        start = 100.0 * len(seen)
        record(rec, start, pitch=-30.0 * (len(seen) - 1))
    assert tuple(seen) == PHASE_ORDER
    assert rec.is_complete


def test_result_uses_screen_pose_ear_baseline_and_phone_pitch() -> None:
    rec = CalibrationRecorder()
    complete(rec)
    result = rec.result()
    cal = result.calibration
    assert cal.is_calibrated
    assert cal.neutral_yaw_deg == pytest.approx(3.0)
    assert cal.neutral_pitch_deg == pytest.approx(2.0)
    assert cal.ear_baseline == pytest.approx(0.31)
    assert cal.phone_pitch_deg == pytest.approx(-35.0)
    assert result.desk.pitch_deg == pytest.approx(-25.0)


def test_quality_stats_report_frames_and_spread() -> None:
    rec = CalibrationRecorder()
    outcome = record(rec, 0.0, jitter=1.0)
    assert outcome.stats is not None
    assert outcome.stats.frames == 90
    assert outcome.stats.valid_frames == 90
    assert outcome.stats.valid_fraction == 1.0
    assert 0.3 < outcome.stats.yaw_spread_deg < 3.0


def test_outlier_frames_do_not_move_the_median() -> None:
    rec = CalibrationRecorder()
    rec.start_phase(0.0)
    for i in range(100):
        spike = 40.0 if i % 10 == 0 else 0.0
        rec.add(frame(1.0 + i / HZ, yaw=10.0 + spike, pitch=1.0))
    outcome = rec.finish_phase()
    assert outcome.stats is not None
    assert outcome.stats.yaw_deg == pytest.approx(10.0)


def test_frames_during_the_settle_time_are_ignored() -> None:
    rec = CalibrationRecorder()
    rec.start_phase(0.0)
    for i in range(10):
        rec.add(frame(i / HZ, yaw=80.0))
    for i in range(100):
        rec.add(frame(1.0 + i / HZ, yaw=2.0))
    outcome = rec.finish_phase()
    assert outcome.stats is not None
    assert outcome.stats.yaw_deg == pytest.approx(2.0)
    assert outcome.stats.frames == 100


def test_too_few_frames_is_rejected_with_a_camera_hint() -> None:
    rec = CalibrationRecorder()
    rec.start_phase(0.0)
    for i in range(5):
        rec.add(frame(1.0 + i / HZ))
    outcome = rec.finish_phase()
    assert not outcome.ok
    assert outcome.failure is not None
    assert outcome.failure.kind is FailureKind.NO_FRAMES
    assert "camera" in outcome.failure.message
    assert rec.phase is CalibrationPhase.SCREEN


def test_a_face_that_is_mostly_missing_is_rejected() -> None:
    rec = CalibrationRecorder()
    rec.start_phase(0.0)
    for i in range(100):
        visible = i < 30
        rec.add(frame(1.0 + i / HZ, face=visible, yaw=0.0 if visible else None, pitch=0.0, ear=0.3))
    outcome = rec.finish_phase()
    assert outcome.failure is not None
    assert outcome.failure.kind is FailureKind.FACE_LOST
    assert "face" in outcome.failure.message


def test_low_confidence_faces_do_not_count_as_valid() -> None:
    rec = CalibrationRecorder(face_min_conf=0.6)
    outcome = record(rec, 0.0, conf=0.3)
    assert outcome.failure is not None
    assert outcome.failure.kind is FailureKind.FACE_LOST


def test_a_moving_head_is_rejected_as_unsteady() -> None:
    rec = CalibrationRecorder()
    outcome = record(rec, 0.0, jitter=20.0)
    assert outcome.failure is not None
    assert outcome.failure.kind is FailureKind.UNSTEADY


def test_an_implausible_eye_openness_is_rejected() -> None:
    rec = CalibrationRecorder()
    outcome = record(rec, 0.0, ear=0.05)
    assert outcome.failure is not None
    assert outcome.failure.kind is FailureKind.EAR_IMPLAUSIBLE


def test_desk_phase_must_tilt_down_from_the_screen() -> None:
    rec = CalibrationRecorder()
    assert record(rec, 0.0, pitch=0.0).ok
    outcome = record(rec, 20.0, pitch=-2.0)
    assert outcome.failure is not None
    assert outcome.failure.kind is FailureKind.NOT_LOOKING_DOWN
    assert rec.phase is CalibrationPhase.DESK


def test_phone_position_must_differ_from_the_screen() -> None:
    rec = CalibrationRecorder()
    assert record(rec, 0.0, pitch=0.0).ok
    assert record(rec, 20.0, pitch=-30.0).ok
    outcome = record(rec, 40.0, pitch=1.0)
    assert outcome.failure is not None
    assert outcome.failure.kind is FailureKind.NOT_DISTINCT


def test_a_rejected_phase_can_be_retried_without_redoing_earlier_ones() -> None:
    rec = CalibrationRecorder()
    assert record(rec, 0.0, pitch=0.0).ok
    assert not record(rec, 20.0, pitch=0.0).ok
    assert record(rec, 40.0, pitch=-30.0).ok
    assert rec.phase is CalibrationPhase.PHONE


def test_retrying_discards_frames_from_the_failed_attempt() -> None:
    rec = CalibrationRecorder()
    assert not record(rec, 0.0, yaw=50.0, jitter=20.0).ok
    outcome = record(rec, 20.0, yaw=1.0)
    assert outcome.stats is not None
    assert outcome.stats.yaw_deg == pytest.approx(1.0)


def test_timer_helpers_follow_the_phase_duration() -> None:
    rec = CalibrationRecorder()
    assert rec.seconds_left(0.0) == 0.0
    rec.start_phase(5.0)
    assert rec.seconds_left(7.0) == pytest.approx(PHASE_SECONDS[CalibrationPhase.SCREEN] - 2.0)
    assert not rec.is_phase_over(7.0)
    assert rec.is_phase_over(5.0 + PHASE_SECONDS[CalibrationPhase.SCREEN])


def test_frames_before_a_phase_starts_are_ignored() -> None:
    rec = CalibrationRecorder()
    rec.add(frame(10.0))
    with pytest.raises(RuntimeError, match="no calibration phase"):
        rec.finish_phase()


def test_result_before_completion_is_an_error() -> None:
    with pytest.raises(RuntimeError, match="not complete"):
        CalibrationRecorder().result()


def test_starting_after_completion_is_an_error() -> None:
    rec = CalibrationRecorder()
    complete(rec)
    with pytest.raises(RuntimeError, match="already complete"):
        rec.start_phase(99.0)
