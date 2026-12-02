"""Specification of condition derivation, one test per row of the plan's table."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

from focus_tracker.core.calibration import Calibration
from focus_tracker.core.conditions import ConditionEvaluator
from focus_tracker.core.config import default_config
from focus_tracker.core.model import ConditionLevel, Conditions, Reason
from focus_tracker.core.signals import ActivitySample, AppCategory, PhoneBox, SignalFrame

NONE, PENDING, CONFIRMED = ConditionLevel.NONE, ConditionLevel.PENDING, ConditionLevel.CONFIRMED
CALIBRATED = Calibration(0.0, 0.0, 0.28, None, True)
BIG_PHONE = PhoneBox(0.4, 0.4, 0.2, 0.2, 0.9)
NO_FACE: dict[str, Any] = {"face": False, "yaw": None, "pitch": None, "ear": None, "iris": None}


def frame(
    t: float,
    *,
    face: bool = True,
    conf: float = 0.95,
    yaw: float | None = 0.0,
    pitch: float | None = 0.0,
    ear: float | None = 0.3,
    iris: tuple[float, float] | None = (0.0, 0.0),
    phone_ran: bool = False,
    phones: tuple[PhoneBox, ...] = (),
) -> SignalFrame:
    return SignalFrame(
        seq=int(t * 10),
        t_mono=t,
        face_present=face,
        face_confidence=conf,
        yaw_deg=yaw,
        pitch_deg=pitch,
        roll_deg=0.0,
        ear=ear,
        iris_offset=iris,
        phone_ran=phone_ran,
        phones=phones,
        timings=(),
    )


def activity(
    t: float, category: AppCategory = AppCategory.STUDY, idle: float = 0.0
) -> ActivitySample:
    return ActivitySample(t_mono=t, category=category, idle_s=idle)


def evaluator(cal: Calibration = CALIBRATED) -> ConditionEvaluator:
    return ConditionEvaluator(default_config(), cal)


def drive(ev: ConditionEvaluator, start: float, end: float, **kw: Any) -> Conditions:
    """Feed a frame every 0.5 s from ``start`` to ``end`` inclusive; return the last verdict."""
    t, out = start, Conditions.none()
    while t <= end:
        ev.on_signal(frame(t, **kw))
        out = ev.evaluate(t)
        t += 0.5
    return out


@pytest.mark.parametrize(
    ("reason", "hold", "kw"),
    [
        (Reason.ABSENT, 5.0, NO_FACE),
        (Reason.LOOKING_AWAY, 6.0, {"yaw": 40.0}),
        (Reason.LOOKING_DOWN, 20.0, {"pitch": -30.0}),
    ],
)
def test_camera_reason_is_pending_after_onset_and_confirmed_at_its_hold(
    reason: Reason, hold: float, kw: dict[str, Any]
) -> None:
    ev = evaluator()
    assert drive(ev, 0.0, 1.0, **kw).levels[reason] is NONE
    assert drive(ev, 1.5, 1.5, **kw).levels[reason] is PENDING
    assert drive(ev, 2.0, hold - 0.5, **kw).levels[reason] is PENDING
    assert drive(ev, hold, hold, **kw).levels[reason] is CONFIRMED


def test_low_face_confidence_counts_as_absent() -> None:
    assert drive(evaluator(), 0.0, 5.0, conf=0.5).levels[Reason.ABSENT] is CONFIRMED


def test_looking_away_also_triggers_on_iris_offset() -> None:
    out = drive(evaluator(), 0.0, 6.0, iris=(0.7, 0.0))
    assert out.levels[Reason.LOOKING_AWAY] is CONFIRMED


def test_yaw_is_measured_from_the_calibrated_neutral() -> None:
    ev = evaluator(Calibration(30.0, 0.0, 0.28, None, True))
    assert drive(ev, 0.0, 10.0, yaw=40.0).levels[Reason.LOOKING_AWAY] is NONE
    assert drive(ev, 10.5, 20.0, yaw=-5.0).levels[Reason.LOOKING_AWAY] is CONFIRMED


def test_head_pose_reasons_do_not_fire_without_a_face() -> None:
    out = drive(evaluator(), 0.0, 30.0, face=False, yaw=90.0, pitch=-90.0)
    assert out.levels[Reason.LOOKING_AWAY] is NONE
    assert out.levels[Reason.LOOKING_DOWN] is NONE


def test_confirmed_condition_survives_flicker_shorter_than_clear() -> None:
    ev = evaluator()
    drive(ev, 0.0, 6.0, yaw=40.0)
    assert drive(ev, 6.5, 7.0, yaw=0.0).levels[Reason.LOOKING_AWAY] is CONFIRMED
    assert drive(ev, 7.5, 7.5, yaw=40.0).levels[Reason.LOOKING_AWAY] is CONFIRMED


def test_condition_clears_after_the_clear_time_of_normal_behaviour() -> None:
    ev = evaluator()
    drive(ev, 0.0, 6.0, yaw=40.0)
    assert drive(ev, 6.5, 8.0, yaw=0.0).levels[Reason.LOOKING_AWAY] is CONFIRMED
    assert drive(ev, 8.5, 8.5, yaw=0.0).levels[Reason.LOOKING_AWAY] is NONE


def test_reading_mode_suppresses_looking_down_only() -> None:
    ev = evaluator()
    ev.set_reading_mode(True)
    out = drive(ev, 0.0, 25.0, pitch=-30.0, yaw=40.0)
    assert out.levels[Reason.LOOKING_DOWN] is NONE
    assert out.levels[Reason.LOOKING_AWAY] is CONFIRMED


def test_enabling_reading_mode_drops_looking_down_immediately() -> None:
    ev = evaluator()
    assert drive(ev, 0.0, 20.0, pitch=-30.0).levels[Reason.LOOKING_DOWN] is CONFIRMED
    ev.set_reading_mode(True)
    assert drive(ev, 20.5, 20.5, pitch=-30.0).levels[Reason.LOOKING_DOWN] is NONE


def test_one_phone_hit_is_pending_and_two_in_three_is_confirmed() -> None:
    ev = evaluator()
    ev.on_signal(frame(0.0, phone_ran=True, phones=(BIG_PHONE,)))
    assert ev.evaluate(0.0).levels[Reason.PHONE] is PENDING
    ev.on_signal(frame(0.5, phone_ran=True, phones=(BIG_PHONE,)))
    assert ev.evaluate(0.5).levels[Reason.PHONE] is CONFIRMED


def test_weak_or_tiny_phone_boxes_are_not_hits() -> None:
    ev = evaluator()
    weak = PhoneBox(0.4, 0.4, 0.2, 0.2, 0.44)
    tiny = PhoneBox(0.4, 0.4, 0.05, 0.05, 0.9)
    for t in (0.0, 0.5, 1.0):
        ev.on_signal(frame(t, phone_ran=True, phones=(weak, tiny)))
    assert ev.evaluate(1.0).levels[Reason.PHONE] is NONE


def test_frames_where_the_phone_model_did_not_run_do_not_dilute_the_window() -> None:
    ev = evaluator()
    ev.on_signal(frame(0.0, phone_ran=True, phones=(BIG_PHONE,)))
    for t in (0.1, 0.2, 0.3, 0.4):
        ev.on_signal(frame(t))
    ev.on_signal(frame(0.5, phone_ran=True, phones=(BIG_PHONE,)))
    assert ev.evaluate(0.5).levels[Reason.PHONE] is CONFIRMED


def test_phone_steps_down_to_pending_then_none_after_it_is_removed() -> None:
    ev = evaluator()
    levels: dict[float, ConditionLevel] = {}
    for i in range(10):
        t = i * 0.5
        seen = t < 1.0
        ev.on_signal(frame(t, phone_ran=True, phones=(BIG_PHONE,) if seen else ()))
        levels[t] = ev.evaluate(t).levels[Reason.PHONE]
    assert levels[0.5] is CONFIRMED
    assert levels[3.0] is CONFIRMED
    assert levels[3.5] is PENDING
    assert levels[4.0] is NONE


def test_distracting_app_confirms_at_app_hold_without_any_camera() -> None:
    ev = evaluator()
    ev.on_activity(activity(0.0, AppCategory.DISTRACTING))
    assert ev.evaluate(0.0).levels[Reason.APP] is NONE
    assert ev.evaluate(1.5).levels[Reason.APP] is PENDING
    assert ev.evaluate(9.5).levels[Reason.APP] is PENDING
    assert ev.evaluate(10.0).levels[Reason.APP] is CONFIRMED


@pytest.mark.parametrize(
    "category", [AppCategory.STUDY, AppCategory.UNKNOWN, AppCategory.UNAVAILABLE]
)
def test_non_distracting_categories_never_raise_app(category: AppCategory) -> None:
    ev = evaluator()
    ev.on_activity(activity(0.0, category))
    assert ev.evaluate(30.0).levels[Reason.APP] is NONE


def test_idle_input_alone_is_not_a_reason() -> None:
    ev = evaluator()
    ev.on_activity(activity(0.0, idle=500.0))
    out = drive(ev, 0.0, 30.0)
    assert all(level is NONE for level in out.levels.values())


def _blink(ev: ConditionEvaluator, start: float, end: float, open_per_ten: int) -> Conditions:
    """Frames every 0.5 s where the last ``10 - open_per_ten`` of each 10 have closed eyes."""
    t, out, i = start, Conditions.none(), 0
    while t <= end:
        closed = i % 10 >= open_per_ten
        ev.on_signal(frame(t, ear=0.05 if closed else 0.3))
        out = ev.evaluate(t)
        t, i = t + 0.5, i + 1
    return out


def test_drowsy_needs_the_minimum_amount_of_data() -> None:
    ev = evaluator()
    assert _blink(ev, 0.0, 29.5, 0).levels[Reason.DROWSY] is NONE
    assert _blink(ev, 30.0, 30.0, 0).levels[Reason.DROWSY] is CONFIRMED


def test_drowsy_fires_when_perclos_is_above_the_threshold() -> None:
    assert _blink(evaluator(), 0.0, 40.0, 6).levels[Reason.DROWSY] is CONFIRMED


def test_drowsy_does_not_fire_when_perclos_stays_below_the_threshold() -> None:
    assert _blink(evaluator(), 0.0, 100.0, 8).levels[Reason.DROWSY] is NONE


def test_old_closed_eye_samples_leave_the_perclos_window() -> None:
    ev = evaluator()
    _blink(ev, 0.0, 40.0, 0)
    assert drive(ev, 40.5, 110.0).levels[Reason.DROWSY] is NONE


def test_missing_ear_values_are_not_counted_as_closed() -> None:
    assert drive(evaluator(), 0.0, 40.0, ear=None).levels[Reason.DROWSY] is NONE


def test_ear_baseline_scales_the_closed_eye_threshold() -> None:
    ev = evaluator(replace(CALIBRATED, ear_baseline=0.5))
    assert drive(ev, 0.0, 40.0, ear=0.25).levels[Reason.DROWSY] is CONFIRMED
    assert drive(evaluator(), 0.0, 40.0, ear=0.25).levels[Reason.DROWSY] is NONE


def test_stale_camera_forces_camera_reasons_to_none_and_flags_stale() -> None:
    ev = evaluator()
    drive(ev, 0.0, 5.0, yaw=40.0)
    assert ev.evaluate(8.0).stale is False
    out = ev.evaluate(8.5)
    assert out.stale is True
    assert all(out.levels[r] is NONE for r in Reason if r is not Reason.APP)


def test_frame_age_equal_to_the_limit_is_still_fresh() -> None:
    ev = evaluator()
    ev.on_signal(frame(0.0))
    assert ev.evaluate(3.0).stale is False
    assert ev.evaluate(3.1).stale is True


def test_no_frame_yet_is_stale() -> None:
    assert evaluator().evaluate(0.0).stale is True


def test_app_still_confirms_while_the_camera_is_stale() -> None:
    ev = evaluator()
    ev.on_activity(activity(0.0, AppCategory.DISTRACTING))
    out = Conditions.none()
    for i in range(21):
        out = ev.evaluate(i * 0.5)
    assert out.stale is True
    assert out.levels[Reason.APP] is CONFIRMED


def test_conditions_restart_from_zero_after_a_stall() -> None:
    ev = evaluator()
    drive(ev, 0.0, 5.0, yaw=40.0)
    ev.evaluate(20.0)
    assert drive(ev, 20.5, 21.0, yaw=40.0).levels[Reason.LOOKING_AWAY] is NONE


def test_frames_older_than_the_latest_are_ignored() -> None:
    ev = evaluator()
    ev.on_signal(frame(5.0))
    ev.on_signal(frame(1.0, **NO_FACE))
    assert ev.evaluate(5.0).levels[Reason.ABSENT] is NONE


def test_idle_with_a_stale_camera_confirms_absent() -> None:
    ev = evaluator()
    ev.on_activity(activity(0.0, idle=120.0))
    out = ev.evaluate(0.0)
    assert out.stale is True
    assert out.levels[Reason.ABSENT] is CONFIRMED


def test_short_idle_with_a_stale_camera_does_not_confirm_absent() -> None:
    ev = evaluator()
    ev.on_activity(activity(0.0, idle=119.0))
    assert ev.evaluate(0.0).levels[Reason.ABSENT] is NONE


def test_idle_with_a_live_camera_does_not_override_presence() -> None:
    ev = evaluator()
    ev.on_activity(activity(0.0, idle=300.0))
    assert drive(ev, 0.0, 10.0).levels[Reason.ABSENT] is NONE


def test_uncalibrated_uses_wider_margins_and_longer_holds() -> None:
    assert (
        drive(evaluator(Calibration.uncalibrated()), 0.0, 20.0, yaw=28.0).levels[
            Reason.LOOKING_AWAY
        ]
        is NONE
    )
    ev = evaluator(Calibration.uncalibrated())
    assert drive(ev, 0.0, 8.5, yaw=35.0).levels[Reason.LOOKING_AWAY] is PENDING
    assert drive(ev, 9.0, 9.0, yaw=35.0).levels[Reason.LOOKING_AWAY] is CONFIRMED


def test_calibrated_neutral_changes_the_outcome_for_the_same_signal() -> None:
    shifted = evaluator(Calibration(15.0, 0.0, 0.28, None, True))
    assert drive(shifted, 0.0, 6.0, yaw=30.0).levels[Reason.LOOKING_AWAY] is NONE
    assert drive(evaluator(), 0.0, 6.0, yaw=30.0).levels[Reason.LOOKING_AWAY] is CONFIRMED


def test_reset_clears_all_accumulated_state() -> None:
    ev = evaluator()
    ev.on_activity(activity(0.0, AppCategory.DISTRACTING))
    drive(ev, 0.0, 10.0, yaw=40.0)
    ev.reset()
    out = ev.evaluate(10.5)
    assert out.stale is True
    assert all(level is NONE for level in out.levels.values())
