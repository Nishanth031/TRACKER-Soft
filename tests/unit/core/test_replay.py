"""Specification of the replay harness: sources, session wiring and the tick grid."""

from __future__ import annotations

import pytest

from focus_tracker.core.calibration import Calibration
from focus_tracker.core.clock import FakeClock
from focus_tracker.core.config import default_config
from focus_tracker.core.model import Command, CommandKind, EventKind, State
from focus_tracker.core.replay import ScriptedSource, Segment, Session, run_replay
from focus_tracker.core.signals import ActivitySample, AppCategory, SignalFrame

CAL = Calibration(0.0, 0.0, 0.28, None, True)


def kinds(source: ScriptedSource) -> list[type]:
    return [type(item) for _, item in source.items()]


def test_script_times_must_not_go_backwards() -> None:
    with pytest.raises(ValueError, match="non-decreasing"):
        ScriptedSource([(1.0, Command(CommandKind.START)), (0.5, Command(CommandKind.STOP))])


def test_segments_expand_to_frames_at_frame_rate_and_activity_at_one_hz() -> None:
    source = ScriptedSource.from_segments([Segment(2.0)])
    items = list(source.items())
    frames = [(t, i) for t, i in items if isinstance(i, SignalFrame)]
    samples = [(t, i) for t, i in items if isinstance(i, ActivitySample)]
    assert [t for t, _ in frames] == pytest.approx([k / 10 for k in range(20)])
    assert [t for t, _ in samples] == [0.0, 1.0]
    assert [t for t, _ in items] == sorted(t for t, _ in items)


def test_phone_model_runs_at_phone_rate_and_only_those_frames_carry_boxes() -> None:
    items = ScriptedSource.from_segments([Segment(2.0, phone=True)]).items()
    frames = [i for _, i in items if isinstance(i, SignalFrame)]
    ran = [f for f in frames if f.phone_ran]
    assert len(ran) == 4
    assert all(len(f.phones) == 1 for f in ran)
    assert all(not f.phones for f in frames if not f.phone_ran)


def test_a_segment_without_a_face_has_no_pose() -> None:
    items = ScriptedSource.from_segments([Segment(1.0, face=False)]).items()
    frame = next(i for _, i in items if isinstance(i, SignalFrame))
    assert not frame.face_present
    assert frame.yaw_deg is None
    assert frame.ear is None


def test_a_stalled_segment_sends_activity_but_no_frames() -> None:
    items = list(ScriptedSource.from_segments([Segment(3.0, stalled=True)]).items())
    assert items
    assert all(isinstance(i, ActivitySample) for _, i in items)


def test_segment_categories_and_idle_reach_the_activity_samples() -> None:
    seg = Segment(1.0, category=AppCategory.DISTRACTING, idle_s=7.0)
    sample = next(
        i for _, i in ScriptedSource.from_segments([seg]).items() if isinstance(i, ActivitySample)
    )
    assert (sample.category, sample.idle_s) == (AppCategory.DISTRACTING, 7.0)


def test_session_feed_returns_events_only_for_commands() -> None:
    clock = FakeClock()
    session = Session(default_config(), CAL, clock, clock)
    assert [e.kind for e in session.feed(Command(CommandKind.START))] == [
        EventKind.SESSION_STARTED,
        EventKind.TRANSITION,
    ]
    sample = ActivitySample(0.0, AppCategory.STUDY, 0.0)
    assert session.feed(sample) == []
    assert session.state is State.FOCUSED


def test_session_tick_ends_a_timed_break() -> None:
    clock = FakeClock()
    session = Session(default_config(), CAL, clock, clock)
    session.feed(Command(CommandKind.START))
    session.feed(Command(CommandKind.BREAK, duration_s=5.0))
    clock.advance(5.0)
    events = session.tick()
    assert [(e.from_state, e.to_state) for e in events] == [(State.BREAK, State.FOCUSED)]


def test_replay_of_an_empty_source_has_no_events() -> None:
    assert run_replay(ScriptedSource([]), default_config(), CAL) == []


def test_replay_rejects_a_non_positive_tick_rate() -> None:
    with pytest.raises(ValueError, match="tick_hz"):
        run_replay(ScriptedSource([]), default_config(), CAL, tick_hz=0.0)


def test_replay_is_deterministic() -> None:
    source = ScriptedSource(
        [
            (0.0, Command(CommandKind.START)),
            *ScriptedSource.from_segments([Segment(20.0, phone=True)]).items(),
        ]
    )
    first = run_replay(source, default_config(), CAL)
    assert first == run_replay(source, default_config(), CAL)


def test_a_command_is_visible_to_the_tick_at_the_same_instant() -> None:
    source = ScriptedSource(
        [(0.0, Command(CommandKind.START)), (1.0, Command(CommandKind.BREAK, duration_s=1.0))]
    )
    events = run_replay(source, default_config(), CAL, tick_hz=1.0)
    assert [e.to_state for e in events if e.kind is EventKind.TRANSITION] == [
        State.FOCUSED,
        State.BREAK,
    ]


def test_break_end_resets_evidence_so_pre_break_pending_does_not_carry_over() -> None:
    script = [
        (0.0, Command(CommandKind.START)),
        *ScriptedSource.from_segments([Segment(3.0, category=AppCategory.DISTRACTING)]).items(),
        (3.0, Command(CommandKind.BREAK, duration_s=1.0)),
        (6.0, Command(CommandKind.STOP)),
    ]
    events = run_replay(ScriptedSource(script), default_config(), CAL)
    after_break = [e for e in events if e.t > 3.0 and e.kind is EventKind.TRANSITION]
    assert [e.to_state for e in after_break] == [State.FOCUSED, State.IDLE]
