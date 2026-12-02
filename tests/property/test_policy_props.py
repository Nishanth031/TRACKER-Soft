"""Invariants of the nudge policy over random distraction episodes."""

from __future__ import annotations

from hypothesis import given
from hypothesis import strategies as st

from focus_tracker.core.clock import FakeClock
from focus_tracker.core.config import default_config
from focus_tracker.core.model import Event, EventKind, Level, Reason, State
from focus_tracker.core.policy import NudgePolicy

episodes = st.lists(
    st.tuples(
        st.sampled_from(list(Reason)[1:]),
        st.floats(0.0, 200.0),
        st.floats(0.0, 700.0),
    ),
    min_size=1,
    max_size=15,
)


def play(
    script: list[tuple[Reason, float, float]],
) -> list[tuple[int, Event]]:
    """Run episodes of (reason, gap before, length); returns nudges tagged by episode index."""
    cfg = default_config()
    policy = NudgePolicy(cfg.policy, cfg.quiet_hours, FakeClock())
    out: list[tuple[int, Event]] = []
    now = 0.0
    for index, (reason, gap, length) in enumerate(script):
        now += gap
        enter = Event(now, EventKind.TRANSITION, State.FOCUSED, State.DISTRACTED, reason)
        out += [(index, e) for e in policy.on_events([enter], State.DISTRACTED, now)]
        end = now + length
        while now < end:
            now = min(now + 5.0, end)
            out += [(index, e) for e in policy.tick(State.DISTRACTED, reason, now)]
        leave = Event(now, EventKind.TRANSITION, State.DISTRACTED, State.FOCUSED)
        policy.on_events([leave], State.FOCUSED, now)
    return out


@given(episodes)
def test_opening_cues_for_the_same_reason_respect_the_cooldown(
    script: list[tuple[Reason, float, float]],
) -> None:
    cfg = default_config().policy
    last: dict[Reason, float] = {}
    for _, e in play(script):
        if e.kind is EventKind.NUDGE and e.level is Level.CUE and e.reason is not None:
            cooldown = cfg.drowsy_cooldown_s if e.reason is Reason.DROWSY else cfg.cooldown_s
            if e.reason in last:
                assert e.t - last[e.reason] >= cooldown
            last[e.reason] = e.t


@given(episodes)
def test_each_level_fires_at_most_once_per_episode(
    script: list[tuple[Reason, float, float]],
) -> None:
    seen: set[tuple[int, Level | None]] = set()
    for index, e in play(script):
        if e.kind is EventKind.NUDGE:
            assert (index, e.level) not in seen
            seen.add((index, e.level))


@given(episodes)
def test_levels_within_an_episode_only_go_up(
    script: list[tuple[Reason, float, float]],
) -> None:
    highest: dict[int, int] = {}
    for index, e in play(script):
        if e.kind is EventKind.NUDGE and e.level is not None:
            assert e.level > highest.get(index, 0)
            highest[index] = e.level


@given(episodes)
def test_a_nudge_is_never_sent_to_a_non_distracted_user(
    script: list[tuple[Reason, float, float]],
) -> None:
    cfg = default_config()
    policy = NudgePolicy(cfg.policy, cfg.quiet_hours, FakeClock())
    for state in (State.FOCUSED, State.DRIFTING, State.AWAY, State.PAUSED, State.BREAK):
        assert policy.tick(state, script[0][0], 1000.0) == []
