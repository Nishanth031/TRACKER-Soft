"""The summary turns an event list into time per state, drifts, causes and one neutral sentence."""

from __future__ import annotations

import pytest

from focus_tracker.core.model import Event, EventKind, Level, Reason, State
from focus_tracker.core.summary import summarise


def started(t: float = 0.0) -> Event:
    return Event(t, EventKind.SESSION_STARTED)


def ended(t: float) -> Event:
    return Event(t, EventKind.SESSION_ENDED)


def move(t: float, frm: State, to: State, reason: Reason | None = None) -> Event:
    return Event(t, EventKind.TRANSITION, from_state=frm, to_state=to, reason=reason)


def test_an_empty_event_list_gives_an_empty_summary() -> None:
    s = summarise([])
    assert s.duration_s == 0.0
    assert s.focused_minutes == 0.0
    assert s.drift_count == 0
    assert s.top_reasons == ()
    assert s.feedback == "No active session time was recorded."


def test_time_per_state_adds_up_to_the_session_duration() -> None:
    s = summarise(
        [
            started(),
            move(0, State.IDLE, State.FOCUSED),
            move(60, State.FOCUSED, State.DRIFTING, Reason.PHONE),
            move(70, State.DRIFTING, State.FOCUSED),
            move(130, State.FOCUSED, State.PAUSED),
            move(160, State.PAUSED, State.FOCUSED),
            move(180, State.FOCUSED, State.IDLE),
            ended(180),
        ]
    )
    assert s.duration_s == 180.0
    assert s.time_per_state[State.FOCUSED] == pytest.approx(60 + 60 + 20)
    assert s.time_per_state[State.DRIFTING] == pytest.approx(10)
    assert s.time_per_state[State.PAUSED] == pytest.approx(30)
    assert sum(s.time_per_state.values()) == pytest.approx(s.duration_s)
    assert s.focused_minutes == pytest.approx(140 / 60)


def test_a_drift_is_counted_when_focus_is_left_not_when_it_deepens() -> None:
    s = summarise(
        [
            started(),
            move(0, State.IDLE, State.FOCUSED),
            move(10, State.FOCUSED, State.DRIFTING, Reason.APP),
            move(20, State.DRIFTING, State.DISTRACTED, Reason.APP),
            move(40, State.DISTRACTED, State.FOCUSED),
            move(50, State.FOCUSED, State.AWAY, Reason.ABSENT),
            move(60, State.AWAY, State.FOCUSED),
            ended(70),
        ]
    )
    assert s.drift_count == 2


def test_pauses_and_breaks_are_not_drifts() -> None:
    s = summarise(
        [
            started(),
            move(0, State.IDLE, State.FOCUSED),
            move(10, State.FOCUSED, State.PAUSED),
            move(20, State.PAUSED, State.FOCUSED),
            move(30, State.FOCUSED, State.BREAK),
            move(40, State.BREAK, State.FOCUSED),
            ended(50),
        ]
    )
    assert s.drift_count == 0
    assert s.time_per_state[State.BREAK] == pytest.approx(10)


def test_top_reasons_are_ranked_by_time_off_task() -> None:
    s = summarise(
        [
            started(),
            move(0, State.IDLE, State.FOCUSED),
            move(10, State.FOCUSED, State.DRIFTING, Reason.PHONE),
            move(15, State.DRIFTING, State.FOCUSED),
            move(20, State.FOCUSED, State.DISTRACTED, Reason.APP),
            move(50, State.DISTRACTED, State.FOCUSED),
            move(60, State.FOCUSED, State.AWAY, Reason.ABSENT),
            move(80, State.AWAY, State.FOCUSED),
            move(90, State.FOCUSED, State.DRIFTING, Reason.PHONE),
            move(95, State.DRIFTING, State.FOCUSED),
            ended(100),
        ]
    )
    assert [(r.reason, r.seconds) for r in s.top_reasons] == [
        (Reason.APP, 30.0),
        (Reason.ABSENT, 20.0),
        (Reason.PHONE, 10.0),
    ]


def test_only_the_three_largest_reasons_are_kept() -> None:
    events = [started(), move(0, State.IDLE, State.FOCUSED)]
    t = 0.0
    for reason, length in [
        (Reason.PHONE, 40),
        (Reason.APP, 30),
        (Reason.LOOKING_AWAY, 20),
        (Reason.LOOKING_DOWN, 10),
    ]:
        events.append(move(t + 1, State.FOCUSED, State.DISTRACTED, reason))
        events.append(move(t + 1 + length, State.DISTRACTED, State.FOCUSED))
        t += length + 1
    events.append(ended(t + 5))
    s = summarise(events)
    assert [r.reason for r in s.top_reasons] == [Reason.PHONE, Reason.APP, Reason.LOOKING_AWAY]


def test_nudges_are_counted_and_suppressed_ones_are_not() -> None:
    s = summarise(
        [
            started(),
            move(0, State.IDLE, State.FOCUSED),
            Event(5, EventKind.NUDGE, reason=Reason.PHONE, level=Level.CUE),
            Event(6, EventKind.NUDGE_SUPPRESSED, reason=Reason.PHONE, level=Level.NOTIFY),
            ended(10),
        ]
    )
    assert s.nudge_count == 1


def test_a_session_without_an_end_event_ends_at_the_last_event() -> None:
    s = summarise([started(), move(0, State.IDLE, State.FOCUSED), Event(30, EventKind.NUDGE)])
    assert s.duration_s == 30.0
    assert s.focused_s == 30.0


def test_events_are_sorted_before_use() -> None:
    s = summarise(
        [
            ended(20),
            move(0, State.IDLE, State.FOCUSED),
            started(),
            move(20, State.FOCUSED, State.IDLE),
        ]
    )
    assert s.focused_s == 20.0


def test_feedback_for_a_clean_session_is_a_plain_statement() -> None:
    s = summarise([started(), move(0, State.IDLE, State.FOCUSED), ended(1800)])
    assert s.feedback == "Focused for 30.0 of 30.0 active minutes, with no drifts."


def test_feedback_names_the_largest_cause() -> None:
    s = summarise(
        [
            started(),
            move(0, State.IDLE, State.FOCUSED),
            move(600, State.FOCUSED, State.DISTRACTED, Reason.PHONE),
            move(660, State.DISTRACTED, State.FOCUSED),
            ended(1200),
        ]
    )
    assert s.feedback == (
        "Focused for 19.0 of 20.0 active minutes, with 1 drift; the largest cause was phone use."
    )


def test_feedback_has_no_praise_or_exclamation_marks() -> None:
    for drifts in (0, 1, 4):
        events = [started(), move(0, State.IDLE, State.FOCUSED)]
        for i in range(drifts):
            base = 100.0 * (i + 1)
            events.append(move(base, State.FOCUSED, State.DRIFTING, Reason.LOOKING_AWAY))
            events.append(move(base + 5, State.DRIFTING, State.FOCUSED))
        events.append(ended(1000))
        text = summarise(events).feedback.lower()
        assert "!" not in text
        for word in ("great", "good", "well done", "excellent", "amazing", "keep it up"):
            assert word not in text


def test_transitions_outside_the_session_window_are_ignored() -> None:
    s = summarise(
        [
            move(-5, State.IDLE, State.FOCUSED),
            started(0),
            move(0, State.IDLE, State.FOCUSED),
            ended(10),
            move(20, State.FOCUSED, State.AWAY, Reason.ABSENT),
        ]
    )
    assert s.duration_s == 10.0
    assert s.drift_count == 0
    assert s.time_per_state[State.AWAY] == 0.0


def test_a_drift_without_a_recorded_reason_is_still_counted() -> None:
    s = summarise(
        [
            started(),
            move(0, State.IDLE, State.FOCUSED),
            move(60, State.FOCUSED, State.DRIFTING),
            move(70, State.DRIFTING, State.FOCUSED),
            ended(120),
        ]
    )
    assert s.drift_count == 1
    assert s.top_reasons == ()
    assert s.feedback == "Focused for 1.8 of 2.0 active minutes, with 1 drift."
