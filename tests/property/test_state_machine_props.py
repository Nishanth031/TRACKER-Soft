"""Invariants of machine plus policy over random interleavings of commands and conditions."""

from __future__ import annotations

from hypothesis import given
from hypothesis import strategies as st

from focus_tracker.core.clock import FakeClock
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
from focus_tracker.core.policy import NudgePolicy
from focus_tracker.core.state_machine import FocusStateMachine

levels = st.dictionaries(st.sampled_from(list(Reason)), st.sampled_from(list(ConditionLevel)))
conditions = levels.map(
    lambda d: Conditions({r: d.get(r, ConditionLevel.NONE) for r in Reason}, False)
)
commands = st.builds(
    lambda k, d, e: Command(k, duration_s=d if k is CommandKind.BREAK else None, enabled=e),
    st.sampled_from(list(CommandKind)),
    st.floats(1.0, 400.0),
    st.booleans(),
)
steps = st.lists(
    st.tuples(st.floats(0.0, 120.0), st.one_of(conditions, commands)), min_size=1, max_size=80
)


def run(script: list[tuple[float, Conditions | Command]]) -> list[tuple[Event, State]]:
    """Drive machine and policy; returns every event with the machine state after it."""
    cfg = default_config()
    clock = FakeClock()
    machine = FocusStateMachine(cfg)
    policy = NudgePolicy(cfg.policy, cfg.quiet_hours, clock)
    out: list[tuple[Event, State]] = []
    now = 0.0
    for dt, item in script:
        now += dt
        clock.advance(dt)
        if isinstance(item, Command):
            events = machine.command(item, now)
        else:
            events = machine.step(item, now)
        events = events + policy.on_events(events, machine.state, now)
        events += policy.tick(machine.state, machine.reason, now)
        out.extend((e, machine.state) for e in events)
    return out


@given(steps)
def test_state_is_always_a_state_and_transitions_chain(
    script: list[tuple[float, Conditions | Command]],
) -> None:
    previous = State.IDLE
    for event, state in run(script):
        assert isinstance(state, State)
        if event.kind is EventKind.TRANSITION:
            assert event.from_state != event.to_state
            assert event.from_state == previous
            previous = event.to_state or previous


@given(steps)
def test_idle_only_before_start_or_after_stop(
    script: list[tuple[float, Conditions | Command]],
) -> None:
    events = run(script)
    active = False
    for i, (event, state) in enumerate(events):
        if event.kind is EventKind.SESSION_STARTED:
            assert not active
            active = True
        elif event.kind is EventKind.SESSION_ENDED:
            assert active
            active = False
        elif event.kind is EventKind.TRANSITION and active and event.to_state is State.IDLE:
            # Stopping emits the move to Idle first; the session must end with the next event.
            assert i + 1 < len(events)
            assert events[i + 1][0].kind is EventKind.SESSION_ENDED
            continue
        if event.kind not in (EventKind.SESSION_STARTED, EventKind.SESSION_ENDED):
            assert (state is State.IDLE) == (not active)


@given(steps)
def test_no_nudges_while_paused_or_on_break(
    script: list[tuple[float, Conditions | Command]],
) -> None:
    for event, state in run(script):
        if event.kind in (EventKind.NUDGE, EventKind.NUDGE_SUPPRESSED):
            assert state is State.DISTRACTED
