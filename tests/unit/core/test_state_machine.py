"""Specification of the focus state machine against the transition table in docs/plans/M1.md."""

from __future__ import annotations

import pytest

from focus_tracker.core.config import default_config
from focus_tracker.core.model import (
    Command,
    CommandKind,
    ConditionLevel,
    Conditions,
    Event,
    EventKind,
    Reason,
    State,
)
from focus_tracker.core.state_machine import FocusStateMachine

NONE, PENDING, CONFIRMED = ConditionLevel.NONE, ConditionLevel.PENDING, ConditionLevel.CONFIRMED


def cond(**levels: ConditionLevel) -> Conditions:
    base = {r: NONE for r in Reason}
    base.update({Reason(k): v for k, v in levels.items()})
    return Conditions(base, stale=False)


def started() -> FocusStateMachine:
    m = FocusStateMachine(default_config())
    m.command(Command(CommandKind.START), 0.0)
    return m


def moved(events: list[Event]) -> list[tuple[State | None, State | None, Reason | None]]:
    return [(e.from_state, e.to_state, e.reason) for e in events if e.kind is EventKind.TRANSITION]


def test_row1_start_emits_session_started_then_idle_to_focused() -> None:
    m = FocusStateMachine(default_config())
    events = m.command(Command(CommandKind.START), 3.0)
    assert [e.kind for e in events] == [EventKind.SESSION_STARTED, EventKind.TRANSITION]
    assert moved(events) == [(State.IDLE, State.FOCUSED, None)]
    assert m.state is State.FOCUSED


@pytest.mark.parametrize("setup", ["focused", "drifting", "distracted", "away", "paused", "break"])
def test_row2_stop_from_any_non_idle_state_ends_the_session(setup: str) -> None:
    m = started()
    levels = {
        "drifting": cond(phone=PENDING),
        "distracted": cond(phone=CONFIRMED),
        "away": cond(absent=CONFIRMED),
    }
    if setup in levels:
        m.step(levels[setup], 1.0)
    elif setup == "paused":
        m.command(Command(CommandKind.PAUSE), 1.0)
    elif setup == "break":
        m.command(Command(CommandKind.BREAK), 1.0)
    events = m.command(Command(CommandKind.STOP), 2.0)
    assert [e.kind for e in events] == [EventKind.TRANSITION, EventKind.SESSION_ENDED]
    assert m.state is State.IDLE
    assert m.reason is None


def test_stop_while_idle_is_a_no_op() -> None:
    m = FocusStateMachine(default_config())
    assert m.command(Command(CommandKind.STOP), 0.0) == []


@pytest.mark.parametrize("kind", [CommandKind.PAUSE, CommandKind.RESUME, CommandKind.BREAK])
def test_commands_that_need_a_session_are_no_ops_while_idle(kind: CommandKind) -> None:
    m = FocusStateMachine(default_config())
    assert m.command(Command(kind), 0.0) == []
    assert m.state is State.IDLE


def test_start_twice_is_a_no_op() -> None:
    m = started()
    assert m.command(Command(CommandKind.START), 1.0) == []


def test_resume_and_end_break_are_no_ops_in_other_states() -> None:
    m = started()
    assert m.command(Command(CommandKind.RESUME), 1.0) == []
    assert m.command(Command(CommandKind.END_BREAK), 1.0) == []
    assert m.state is State.FOCUSED


def test_break_from_paused_is_a_no_op() -> None:
    m = started()
    m.command(Command(CommandKind.PAUSE), 1.0)
    assert m.command(Command(CommandKind.BREAK), 2.0) == []
    assert m.state is State.PAUSED


@pytest.mark.parametrize(
    "levels",
    [{}, {"phone": PENDING}, {"phone": CONFIRMED}, {"absent": CONFIRMED}],
    ids=["focused", "drifting", "distracted", "away"],
)
def test_row3_pause_from_any_active_state(levels: dict[str, ConditionLevel]) -> None:
    m = started()
    m.step(cond(**levels), 1.0)
    events = m.command(Command(CommandKind.PAUSE), 2.0)
    assert moved(events)[0][1] is State.PAUSED
    assert m.state is State.PAUSED


def test_row4_resume_returns_to_focused() -> None:
    m = started()
    m.command(Command(CommandKind.PAUSE), 1.0)
    events = m.command(Command(CommandKind.RESUME), 2.0)
    assert moved(events) == [(State.PAUSED, State.FOCUSED, None)]


def test_row5_break_then_row6_end_break() -> None:
    m = started()
    events = m.command(Command(CommandKind.BREAK, duration_s=60.0), 1.0)
    assert moved(events) == [(State.FOCUSED, State.BREAK, None)]
    events = m.command(Command(CommandKind.END_BREAK), 5.0)
    assert moved(events) == [(State.BREAK, State.FOCUSED, None)]


def test_row6_break_auto_ends_when_its_duration_has_elapsed() -> None:
    m = started()
    m.command(Command(CommandKind.BREAK, duration_s=60.0), 10.0)
    assert m.step(cond(), 69.9) == []
    assert m.state is State.BREAK
    assert moved(m.step(cond(), 70.0)) == [(State.BREAK, State.FOCUSED, None)]


def test_break_without_a_duration_lasts_five_minutes() -> None:
    m = started()
    m.command(Command(CommandKind.BREAK), 0.0)
    assert m.step(cond(), 299.9) == []
    assert moved(m.step(cond(), 300.0)) == [(State.BREAK, State.FOCUSED, None)]


@pytest.mark.parametrize("setup", ["paused", "break", "idle"])
def test_row7_inactive_states_ignore_conditions(setup: str) -> None:
    m = FocusStateMachine(default_config())
    if setup != "idle":
        m.command(Command(CommandKind.START), 0.0)
        m.command(Command(CommandKind.PAUSE if setup == "paused" else CommandKind.BREAK), 1.0)
    before = m.state
    assert m.step(cond(phone=CONFIRMED, absent=CONFIRMED), 2.0) == []
    assert m.state is before


def test_row8_confirmed_absence_is_away() -> None:
    m = started()
    events = m.step(cond(absent=CONFIRMED), 1.0)
    assert moved(events) == [(State.FOCUSED, State.AWAY, Reason.ABSENT)]


def test_row8_absent_outranks_a_confirmed_looking_away() -> None:
    m = started()
    m.step(cond(absent=CONFIRMED, looking_away=CONFIRMED), 1.0)
    assert m.state is State.AWAY


@pytest.mark.parametrize("reason", [r for r in Reason if r is not Reason.ABSENT])
def test_row9_any_other_confirmed_reason_is_distracted(reason: Reason) -> None:
    m = started()
    events = m.step(cond(**{reason.value: CONFIRMED}), 1.0)
    assert moved(events) == [(State.FOCUSED, State.DISTRACTED, reason)]


def test_row9_priority_picks_phone_over_app_over_looking_away() -> None:
    m = started()
    m.step(cond(looking_away=CONFIRMED, app=CONFIRMED, phone=CONFIRMED), 1.0)
    assert m.reason is Reason.PHONE


def test_row10_a_changing_top_reason_is_not_a_transition() -> None:
    m = started()
    m.step(cond(looking_away=CONFIRMED), 1.0)
    events = m.step(cond(looking_away=CONFIRMED, phone=CONFIRMED), 2.0)
    assert events == []
    assert m.state is State.DISTRACTED
    assert m.reason is Reason.PHONE


def test_row11_pending_reason_from_focused_is_drifting() -> None:
    m = started()
    events = m.step(cond(looking_away=PENDING), 1.0)
    assert moved(events) == [(State.FOCUSED, State.DRIFTING, Reason.LOOKING_AWAY)]


def test_drifting_stays_put_while_a_reason_is_still_pending() -> None:
    m = started()
    m.step(cond(app=PENDING), 1.0)
    assert m.step(cond(app=PENDING), 2.0) == []
    assert m.step(cond(phone=PENDING), 3.0) == []


def test_row12_all_clear_returns_drifting_distracted_and_away_to_focused() -> None:
    for first in (cond(app=PENDING), cond(app=CONFIRMED), cond(absent=CONFIRMED)):
        m = started()
        m.step(first, 1.0)
        events = m.step(cond(), 2.0)
        assert [(e.to_state, e.reason) for e in events] == [(State.FOCUSED, None)]


def test_row13_distracted_with_only_pending_left_drops_to_drifting() -> None:
    m = started()
    m.step(cond(phone=CONFIRMED), 1.0)
    events = m.step(cond(phone=PENDING), 2.0)
    assert moved(events) == [(State.DISTRACTED, State.DRIFTING, Reason.PHONE)]


def test_row14_away_stays_away_while_another_reason_is_only_pending() -> None:
    m = started()
    m.step(cond(absent=CONFIRMED), 1.0)
    assert m.step(cond(app=PENDING), 2.0) == []
    assert m.state is State.AWAY


def test_away_to_distracted_when_a_reason_confirms_while_the_face_is_back() -> None:
    m = started()
    m.step(cond(absent=CONFIRMED), 1.0)
    events = m.step(cond(phone=CONFIRMED), 2.0)
    assert moved(events) == [(State.AWAY, State.DISTRACTED, Reason.PHONE)]


def test_row15_reading_mode_ignores_looking_down_only() -> None:
    m = started()
    m.command(Command(CommandKind.SET_READING_MODE, enabled=True), 0.5)
    assert m.reading_mode is True
    assert m.step(cond(looking_down=CONFIRMED), 1.0) == []
    assert m.step(cond(looking_down=PENDING), 1.5) == []
    m.step(cond(looking_down=CONFIRMED, phone=CONFIRMED), 2.0)
    assert m.reason is Reason.PHONE


def test_row15_enabling_reading_mode_releases_a_looking_down_distraction() -> None:
    m = started()
    m.step(cond(looking_down=CONFIRMED), 1.0)
    assert m.state is State.DISTRACTED
    assert m.command(Command(CommandKind.SET_READING_MODE, enabled=True), 2.0) == []
    assert moved(m.step(cond(looking_down=CONFIRMED), 2.1)) == [
        (State.DISTRACTED, State.FOCUSED, None)
    ]


def test_reading_mode_can_be_turned_off_again() -> None:
    m = started()
    m.command(Command(CommandKind.SET_READING_MODE, enabled=True), 0.0)
    m.command(Command(CommandKind.SET_READING_MODE, enabled=False), 0.1)
    assert m.reading_mode is False
    m.step(cond(looking_down=CONFIRMED), 1.0)
    assert m.state is State.DISTRACTED


def test_reading_mode_persists_across_sessions() -> None:
    m = started()
    m.command(Command(CommandKind.SET_READING_MODE, enabled=True), 0.0)
    m.command(Command(CommandKind.STOP), 1.0)
    assert m.reading_mode is True


def test_step_while_idle_does_nothing() -> None:
    m = FocusStateMachine(default_config())
    assert m.step(cond(phone=CONFIRMED), 1.0) == []
    assert m.state is State.IDLE
