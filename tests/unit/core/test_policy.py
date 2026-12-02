"""Specification of the nudge policy."""

from __future__ import annotations

import datetime
from dataclasses import replace

from focus_tracker.core.clock import FakeClock
from focus_tracker.core.config import QuietHours, default_config
from focus_tracker.core.model import Event, EventKind, Level, Reason, State
from focus_tracker.core.policy import NudgePolicy

T = datetime.time
TEN_AM = T(10, 0)


def make(
    wall: datetime.time = TEN_AM, windows: tuple[tuple[T, T], ...] = ()
) -> tuple[NudgePolicy, FakeClock]:
    clock = FakeClock(wall=wall)
    cfg = default_config()
    return NudgePolicy(cfg.policy, QuietHours(windows), clock), clock


def enter(
    p: NudgePolicy, t: float, reason: Reason, frm: State = State.FOCUSED
) -> tuple[list[Event], Event]:
    event = Event(t, EventKind.TRANSITION, frm, State.DISTRACTED, reason)
    return p.on_events([event], State.DISTRACTED, t), event


def leave(p: NudgePolicy, t: float, to: State = State.FOCUSED) -> None:
    p.on_events([Event(t, EventKind.TRANSITION, State.DISTRACTED, to)], to, t)


def shape(events: list[Event]) -> list[tuple[EventKind, Reason | None, Level | None, str | None]]:
    return [(e.kind, e.reason, e.level, e.detail) for e in events]


def test_entering_distracted_fires_one_cue() -> None:
    p, _ = make()
    out, _ = enter(p, 10.0, Reason.PHONE)
    assert shape(out) == [(EventKind.NUDGE, Reason.PHONE, Level.CUE, None)]
    assert out[0].t == 10.0


def test_other_transitions_do_not_nudge() -> None:
    p, _ = make()
    for to in (State.DRIFTING, State.AWAY, State.FOCUSED, State.PAUSED):
        event = Event(1.0, EventKind.TRANSITION, State.FOCUSED, to, Reason.ABSENT)
        assert p.on_events([event], to, 1.0) == []


def test_no_repeat_cue_while_staying_distracted() -> None:
    p, _ = make()
    enter(p, 10.0, Reason.PHONE)
    assert p.on_events([], State.DISTRACTED, 11.0) == []
    assert p.tick(State.DISTRACTED, Reason.PHONE, 11.0) == []


def test_same_reason_within_cooldown_is_suppressed() -> None:
    p, _ = make()
    enter(p, 10.0, Reason.PHONE)
    leave(p, 20.0)
    out, _ = enter(p, 50.0, Reason.PHONE)
    assert shape(out) == [(EventKind.NUDGE_SUPPRESSED, Reason.PHONE, Level.CUE, "cooldown")]


def test_same_reason_fires_again_exactly_at_the_cooldown() -> None:
    p, _ = make()
    enter(p, 10.0, Reason.PHONE)
    leave(p, 20.0)
    assert enter(p, 129.9, Reason.PHONE)[0][0].kind is EventKind.NUDGE_SUPPRESSED
    leave(p, 130.0)
    assert enter(p, 130.0, Reason.PHONE)[0][0].kind is EventKind.NUDGE


def test_a_different_reason_inside_the_global_gap_is_suppressed_as_min_gap() -> None:
    p, _ = make()
    enter(p, 10.0, Reason.PHONE)
    leave(p, 15.0)
    out, _ = enter(p, 20.0, Reason.APP)
    assert shape(out) == [(EventKind.NUDGE_SUPPRESSED, Reason.APP, Level.CUE, "min_gap")]


def test_a_different_reason_after_the_global_gap_fires() -> None:
    p, _ = make()
    enter(p, 10.0, Reason.PHONE)
    leave(p, 15.0)
    assert enter(p, 40.0, Reason.APP)[0][0].kind is EventKind.NUDGE


def test_escalates_to_notify_at_60s_and_prompt_at_300s_of_continuous_distraction() -> None:
    p, _ = make()
    enter(p, 10.0, Reason.APP)
    assert p.tick(State.DISTRACTED, Reason.APP, 69.9) == []
    notify = p.tick(State.DISTRACTED, Reason.APP, 70.0)
    assert shape(notify) == [(EventKind.NUDGE, Reason.APP, Level.NOTIFY, None)]
    assert p.tick(State.DISTRACTED, Reason.APP, 200.0) == []
    prompt = p.tick(State.DISTRACTED, Reason.APP, 310.0)
    assert shape(prompt) == [(EventKind.NUDGE, Reason.APP, Level.PROMPT, None)]
    assert p.tick(State.DISTRACTED, Reason.APP, 400.0) == []


def test_a_long_gap_between_ticks_jumps_to_the_highest_due_level_once() -> None:
    p, _ = make()
    enter(p, 0.0, Reason.APP)
    out = p.tick(State.DISTRACTED, Reason.APP, 500.0)
    assert [e.level for e in out] == [Level.PROMPT]
    assert p.tick(State.DISTRACTED, Reason.APP, 501.0) == []


def test_prompt_is_skipped_when_disabled() -> None:
    cfg = default_config()
    policy_cfg = replace(cfg.policy, prompt_enabled=False)
    p = NudgePolicy(policy_cfg, QuietHours(()), FakeClock())
    enter(p, 0.0, Reason.APP)
    assert [e.level for e in p.tick(State.DISTRACTED, Reason.APP, 60.0)] == [Level.NOTIFY]
    assert p.tick(State.DISTRACTED, Reason.APP, 400.0) == []


def test_leaving_distracted_resets_escalation() -> None:
    p, _ = make()
    enter(p, 0.0, Reason.APP)
    leave(p, 30.0, State.DRIFTING)
    assert p.tick(State.DRIFTING, Reason.APP, 90.0) == []
    enter(p, 300.0, Reason.PHONE, State.DRIFTING)
    assert p.tick(State.DISTRACTED, Reason.PHONE, 330.0) == []
    assert [e.level for e in p.tick(State.DISTRACTED, Reason.PHONE, 360.0)] == [Level.NOTIFY]


def test_escalation_is_not_blocked_by_the_cooldown_it_started_under() -> None:
    p, _ = make()
    enter(p, 0.0, Reason.PHONE)
    assert [e.level for e in p.tick(State.DISTRACTED, Reason.PHONE, 60.0)] == [Level.NOTIFY]


def test_a_cue_held_back_by_cooldown_does_not_escalate_either() -> None:
    p, _ = make()
    enter(p, 0.0, Reason.PHONE)
    leave(p, 5.0)
    enter(p, 40.0, Reason.PHONE)
    assert p.tick(State.DISTRACTED, Reason.PHONE, 400.0) == []


def test_a_reason_change_is_noted_on_the_next_escalation() -> None:
    p, _ = make()
    enter(p, 0.0, Reason.LOOKING_AWAY)
    out = p.tick(State.DISTRACTED, Reason.PHONE, 60.0)
    assert shape(out) == [(EventKind.NUDGE, Reason.PHONE, Level.NOTIFY, "reason_changed")]


def test_quiet_hours_suppress_the_cue() -> None:
    p, _ = make(wall=T(23, 0), windows=((T(22, 0), T(7, 0)),))
    out, _ = enter(p, 10.0, Reason.PHONE)
    assert shape(out) == [(EventKind.NUDGE_SUPPRESSED, Reason.PHONE, Level.CUE, "quiet_hours")]
    assert p.tick(State.DISTRACTED, Reason.PHONE, 400.0) == []


def test_quiet_hours_wrapping_midnight_cover_the_early_morning() -> None:
    p, _ = make(wall=T(3, 30), windows=((T(22, 0), T(7, 0)),))
    assert enter(p, 10.0, Reason.PHONE)[0][0].detail == "quiet_hours"


def test_outside_quiet_hours_nudges_normally() -> None:
    p, _ = make(wall=T(12, 0), windows=((T(22, 0), T(7, 0)),))
    assert enter(p, 10.0, Reason.PHONE)[0][0].kind is EventKind.NUDGE


def test_quiet_hours_starting_mid_episode_suppress_the_escalation() -> None:
    p, clock = make(windows=((T(22, 0), T(7, 0)),))
    enter(p, 0.0, Reason.APP)
    clock.set_wall(T(22, 30))
    out = p.tick(State.DISTRACTED, Reason.APP, 60.0)
    assert shape(out) == [(EventKind.NUDGE_SUPPRESSED, Reason.APP, Level.NOTIFY, "quiet_hours")]


def test_a_suppressed_nudge_does_not_start_a_cooldown() -> None:
    p, clock = make(wall=T(23, 0), windows=((T(22, 0), T(7, 0)),))
    enter(p, 10.0, Reason.PHONE)
    leave(p, 20.0)
    clock.set_wall(T(12, 0))
    assert enter(p, 30.0, Reason.PHONE)[0][0].kind is EventKind.NUDGE


def test_away_never_nudges_and_has_no_escalation() -> None:
    p, _ = make()
    event = Event(5.0, EventKind.TRANSITION, State.FOCUSED, State.AWAY, Reason.ABSENT)
    assert p.on_events([event], State.AWAY, 5.0) == []
    assert p.tick(State.AWAY, Reason.ABSENT, 500.0) == []


def test_drowsy_gives_one_break_suggestion_cue_and_never_escalates() -> None:
    p, _ = make()
    out, _ = enter(p, 10.0, Reason.DROWSY)
    assert shape(out) == [(EventKind.NUDGE, Reason.DROWSY, Level.CUE, "break_suggestion")]
    assert p.tick(State.DISTRACTED, Reason.DROWSY, 400.0) == []


def test_drowsy_has_its_own_600s_cooldown() -> None:
    p, _ = make()
    enter(p, 0.0, Reason.DROWSY)
    leave(p, 10.0)
    assert enter(p, 500.0, Reason.DROWSY)[0][0].detail == "cooldown"
    leave(p, 510.0)
    assert enter(p, 600.0, Reason.DROWSY)[0][0].kind is EventKind.NUDGE


def test_session_end_clears_cooldowns() -> None:
    p, _ = make()
    enter(p, 0.0, Reason.PHONE)
    p.on_events(
        [
            Event(5.0, EventKind.TRANSITION, State.DISTRACTED, State.IDLE),
            Event(5.0, EventKind.SESSION_ENDED),
        ],
        State.IDLE,
        5.0,
    )
    assert enter(p, 6.0, Reason.PHONE, State.IDLE)[0][0].kind is EventKind.NUDGE


def test_pausing_during_distraction_stops_escalation() -> None:
    p, _ = make()
    enter(p, 0.0, Reason.APP)
    leave(p, 20.0, State.PAUSED)
    assert p.tick(State.PAUSED, None, 100.0) == []
