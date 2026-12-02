"""End-to-end scenarios: scripted behaviour through evaluator, machine and policy.

Each test asserts the exact event timeline. Times follow from the default
thresholds (drift onset 1.5 s, clear 2 s, absent 5 s, looking away 6 s, looking
down 20 s, app 10 s, phone 2-of-3 at 2 Hz) on a 10 Hz tick grid.
"""

from __future__ import annotations

import datetime
from collections.abc import Sequence

import pytest

from focus_tracker.core.calibration import Calibration
from focus_tracker.core.clock import FakeClock
from focus_tracker.core.config import Config, default_config, parse_config
from focus_tracker.core.model import (
    Command,
    CommandKind,
    Event,
    EventKind,
    Level,
    Reason,
    State,
)
from focus_tracker.core.replay import Item, ScriptedSource, Segment, run_replay
from focus_tracker.core.signals import AppCategory

CALIBRATED = Calibration(0.0, 0.0, 0.28, None, True)
START = (0.0, Command(CommandKind.START))

Row = tuple[float, EventKind, State | None, State | None, Reason | None, Level | None, str | None]


def play(
    segments: Sequence[Segment],
    extra: Sequence[tuple[float, Item]] = (),
    config: Config | None = None,
    calibration: Calibration = CALIBRATED,
    wall: FakeClock | None = None,
) -> list[Row]:
    script = [START, *ScriptedSource.from_segments(segments).items(), *extra]
    script.sort(key=lambda entry: entry[0])
    events = run_replay(ScriptedSource(script), config or default_config(), calibration, wall=wall)
    return [rows(e) for e in events]


def rows(e: Event) -> Row:
    return (e.t, e.kind, e.from_state, e.to_state, e.reason, e.level, e.detail)


def assert_timeline(actual: list[Row], expected: list[Row]) -> None:
    assert [r[1:] for r in actual] == [r[1:] for r in expected]
    assert [r[0] for r in actual] == pytest.approx([r[0] for r in expected])


STARTED: list[Row] = [
    (0.0, EventKind.SESSION_STARTED, None, None, None, None, None),
    (0.0, EventKind.TRANSITION, State.IDLE, State.FOCUSED, None, None, None),
]


def transition(t: float, frm: State, to: State, reason: Reason | None = None) -> Row:
    return (t, EventKind.TRANSITION, frm, to, reason, None, None)


def nudge(t: float, reason: Reason, level: Level) -> Row:
    return (t, EventKind.NUDGE, None, None, reason, level, None)


def suppressed(t: float, reason: Reason, why: str, level: Level = Level.CUE) -> Row:
    return (t, EventKind.NUDGE_SUPPRESSED, None, None, reason, level, why)


def test_1_a_focused_minute_produces_only_the_session_start() -> None:
    assert_timeline(play([Segment(60)]), STARTED)


def test_2_phone_episode_nudges_once_and_clears() -> None:
    timeline = play([Segment(10), Segment(20, phone=True), Segment(20)])
    assert_timeline(
        timeline,
        [
            *STARTED,
            transition(10.0, State.FOCUSED, State.DRIFTING, Reason.PHONE),
            transition(10.5, State.DRIFTING, State.DISTRACTED, Reason.PHONE),
            nudge(10.5, Reason.PHONE, Level.CUE),
            transition(32.5, State.DISTRACTED, State.DRIFTING, Reason.PHONE),
            transition(33.0, State.DRIFTING, State.FOCUSED),
        ],
    )


def test_3_leaving_the_desk_is_away_and_never_a_nudge() -> None:
    timeline = play([Segment(5), Segment(30, face=False), Segment(10)])
    assert_timeline(
        timeline,
        [
            *STARTED,
            transition(6.5, State.FOCUSED, State.DRIFTING, Reason.ABSENT),
            transition(10.0, State.DRIFTING, State.AWAY, Reason.ABSENT),
            transition(37.0, State.AWAY, State.FOCUSED),
        ],
    )


def test_4_looking_down_distracts_after_20s_unless_reading_mode_is_on() -> None:
    segments = [Segment(5), Segment(30, pitch=-30.0)]
    assert_timeline(
        play(segments),
        [
            *STARTED,
            transition(6.5, State.FOCUSED, State.DRIFTING, Reason.LOOKING_DOWN),
            transition(25.0, State.DRIFTING, State.DISTRACTED, Reason.LOOKING_DOWN),
            nudge(25.0, Reason.LOOKING_DOWN, Level.CUE),
        ],
    )
    reading = Command(CommandKind.SET_READING_MODE, enabled=True)
    assert_timeline(play(segments, extra=[(0.0, reading)]), STARTED)


def test_5_a_distracting_app_escalates_cue_then_notify_then_prompt() -> None:
    timeline = play([Segment(360, category=AppCategory.DISTRACTING)])
    assert_timeline(
        timeline,
        [
            *STARTED,
            transition(1.5, State.FOCUSED, State.DRIFTING, Reason.APP),
            transition(10.0, State.DRIFTING, State.DISTRACTED, Reason.APP),
            nudge(10.0, Reason.APP, Level.CUE),
            nudge(70.0, Reason.APP, Level.NOTIFY),
            nudge(310.0, Reason.APP, Level.PROMPT),
        ],
    )


def test_6_a_second_phone_episode_inside_the_cooldown_is_suppressed() -> None:
    timeline = play(
        [Segment(10), Segment(10, phone=True), Segment(30), Segment(10, phone=True), Segment(10)]
    )
    nudges = [r for r in timeline if r[1] in (EventKind.NUDGE, EventKind.NUDGE_SUPPRESSED)]
    assert_timeline(
        nudges,
        [nudge(10.5, Reason.PHONE, Level.CUE), suppressed(50.5, Reason.PHONE, "cooldown")],
    )


def test_7_pausing_stops_nudges_and_resume_starts_from_scratch() -> None:
    commands = [(20.0, Command(CommandKind.PAUSE)), (40.0, Command(CommandKind.RESUME))]
    timeline = play([Segment(10), Segment(50, phone=True), Segment(10)], extra=commands)
    assert_timeline(
        timeline[2:9],
        [
            transition(10.0, State.FOCUSED, State.DRIFTING, Reason.PHONE),
            transition(10.5, State.DRIFTING, State.DISTRACTED, Reason.PHONE),
            nudge(10.5, Reason.PHONE, Level.CUE),
            transition(20.0, State.DISTRACTED, State.PAUSED),
            transition(40.0, State.PAUSED, State.FOCUSED),
            transition(40.5, State.FOCUSED, State.DRIFTING, Reason.PHONE),
            transition(41.0, State.DRIFTING, State.DISTRACTED, Reason.PHONE),
        ],
    )
    between = [r for r in timeline if 20.0 <= r[0] < 40.0]
    assert [r[3] for r in between] == [State.PAUSED]
    assert suppressed(41.0, Reason.PHONE, "cooldown") in [
        (pytest.approx(r[0]), *r[1:]) for r in timeline
    ]


def test_8_quiet_hours_turn_the_nudge_into_a_suppressed_event() -> None:
    config = parse_config('[quiet_hours]\nwindows = ["22:00-07:00"]', "test")
    wall = FakeClock(wall=datetime.time(23, 0))
    timeline = play([Segment(10), Segment(20, phone=True), Segment(20)], config=config, wall=wall)
    assert suppressed(10.5, Reason.PHONE, "quiet_hours") in timeline
    assert not [r for r in timeline if r[1] is EventKind.NUDGE]


def test_9_a_stalled_worker_never_causes_a_nudge() -> None:
    timeline = play([Segment(5), Segment(2, yaw=60.0), Segment(10, stalled=True)])
    assert not [r for r in timeline if r[1] is EventKind.NUDGE]
    assert timeline[-1][3] is State.FOCUSED


def test_10_calibration_changes_the_outcome_for_the_same_head_pose() -> None:
    segments = [Segment(5), Segment(20, yaw=30.0)]
    away_from_neutral = play(segments, calibration=CALIBRATED)
    assert nudge(11.0, Reason.LOOKING_AWAY, Level.CUE) in away_from_neutral

    offset_neutral = Calibration(15.0, 0.0, 0.28, None, True)
    assert_timeline(play(segments, calibration=offset_neutral), STARTED)


def test_10b_uncalibrated_users_get_wider_margins_and_longer_holds() -> None:
    segments = [Segment(5), Segment(20, yaw=40.0)]
    calibrated = play(segments, calibration=CALIBRATED)
    uncalibrated = play(segments, calibration=Calibration.uncalibrated())
    assert nudge(11.0, Reason.LOOKING_AWAY, Level.CUE) in calibrated
    assert nudge(14.0, Reason.LOOKING_AWAY, Level.CUE) in uncalibrated
