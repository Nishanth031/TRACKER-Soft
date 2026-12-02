"""A whole session through the real core, storage and summary, and the effect of calibration."""

from __future__ import annotations

import os
from pathlib import Path

from focus_tracker.core.calibration import Calibration
from focus_tracker.core.config import default_config
from focus_tracker.core.model import Command, CommandKind, Event, EventKind, Reason, State
from focus_tracker.core.replay import ScriptedSource, Segment, run_replay
from focus_tracker.core.summary import summarise
from focus_tracker.storage import Repository
from focus_tracker.storage.calibration_store import load_calibration, save_calibration

SESSION_END = 72.0
SEGMENTS = [
    Segment(20.0),
    Segment(12.0, yaw=40.0),
    Segment(20.0),
    Segment(10.0, face=False),
    Segment(10.0),
]


def play(calibration: Calibration, segments: list[Segment] | None = None) -> list[Event]:
    script = [
        (0.0, Command(CommandKind.START)),
        *ScriptedSource.from_segments(segments or SEGMENTS).items(),
        (SESSION_END, Command(CommandKind.STOP)),
    ]
    script.sort(key=lambda entry: entry[0])
    return run_replay(ScriptedSource(script), default_config(), calibration)


def transitions(events: list[Event]) -> list[tuple[State | None, State | None, Reason | None]]:
    return [(e.from_state, e.to_state, e.reason) for e in events if e.kind is EventKind.TRANSITION]


def test_a_full_session_replays_to_the_correct_summary(tmp_path: Path) -> None:
    data_dir = os.path.join(str(tmp_path), "data")
    save_calibration(data_dir, Calibration(0.0, 0.0, 0.28, None, True))
    calibration = load_calibration(data_dir)
    assert calibration is not None

    events = play(calibration)

    with Repository.open(data_dir, wall_clock=lambda: 1_700_000_000.0) as repo:
        for event in events:
            repo.handle(event)
        snapshot = repo.snapshot()
    assert len(snapshot.sessions) == 1
    assert snapshot.sessions[0].duration_s == SESSION_END
    assert len(snapshot.transitions) == len(transitions(events))

    summary = summarise(events)
    assert summary.duration_s == SESSION_END
    assert summary.drift_count == 2
    assert [r.reason for r in summary.top_reasons] == [Reason.LOOKING_AWAY, Reason.ABSENT]
    assert sum(summary.time_per_state.values()) == SESSION_END
    off_task = sum(
        summary.time_per_state[s] for s in (State.DRIFTING, State.DISTRACTED, State.AWAY)
    )
    assert summary.focused_s + off_task == SESSION_END
    assert summary.focused_s < 62.0
    assert summary.feedback.endswith("the largest cause was looking away from the screen.")
    assert "!" not in summary.feedback


def test_the_same_signals_give_different_events_under_different_calibrations() -> None:
    turned = [Segment(30.0, yaw=35.0)]
    neutral_at_camera = Calibration(0.0, 0.0, 0.28, None, True)
    neutral_turned = Calibration(35.0, 0.0, 0.28, None, True)

    away = play(neutral_at_camera, turned)
    at_ease = play(neutral_turned, turned)

    assert (State.DRIFTING, State.DISTRACTED, Reason.LOOKING_AWAY) in transitions(away)
    assert summarise(away).drift_count == 1
    assert summarise(at_ease).drift_count == 0
    assert [t for t in transitions(at_ease) if t[1] is not State.FOCUSED] == [
        (State.FOCUSED, State.IDLE, None)
    ]


def test_calibration_changes_the_summary_as_well_as_the_events() -> None:
    turned = [Segment(30.0, yaw=35.0)]
    strict = summarise(play(Calibration(0.0, 0.0, 0.28, None, True), turned))
    relaxed = summarise(play(Calibration(35.0, 0.0, 0.28, None, True), turned))
    assert relaxed.focused_s > strict.focused_s
    assert relaxed.top_reasons == ()
    assert strict.top_reasons[0].reason is Reason.LOOKING_AWAY


def test_being_uncalibrated_widens_margins_so_a_moderate_turn_is_tolerated() -> None:
    moderate = [Segment(30.0, yaw=28.0)]
    calibrated = summarise(play(Calibration(0.0, 0.0, 0.28, None, True), moderate))
    uncalibrated = summarise(play(Calibration.uncalibrated(), moderate))
    assert calibrated.drift_count == 1
    assert uncalibrated.drift_count == 0
