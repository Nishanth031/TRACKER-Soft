"""Focus state machine: turns per-tick ``Conditions`` and user commands into transitions.

The machine owns only state and its transitions. Whether a transition deserves a
nudge is the policy's decision, so the two can be tested apart.

Clear hysteresis (a condition must stay false for ``clear_s`` before it drops)
lives in the condition evaluator, which already reports a condition at its old
level until then. The machine acts on levels as given and does not wait a second
time, otherwise every return to FOCUSED would take twice as long.
"""

from __future__ import annotations

from typing import Final

from focus_tracker.core.config import Config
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

DEFAULT_BREAK_S: Final = 300.0

_ACTIVE: Final = frozenset({State.FOCUSED, State.DRIFTING, State.DISTRACTED, State.AWAY})


class FocusStateMachine:
    def __init__(self, config: Config) -> None:
        del config  # thresholds are applied by the evaluator; kept for a stable constructor
        self._state = State.IDLE
        self._reason: Reason | None = None
        self._reading_mode = False
        self._break_end = 0.0

    @property
    def state(self) -> State:
        return self._state

    @property
    def reason(self) -> Reason | None:
        """Why the machine is in DRIFTING, DISTRACTED or AWAY; None otherwise."""
        return self._reason

    @property
    def reading_mode(self) -> bool:
        return self._reading_mode

    def command(self, cmd: Command, now: float) -> list[Event]:
        """Apply a user command; one that does not fit the current state is a no-op."""
        kind, state = cmd.kind, self._state
        if kind is CommandKind.SET_READING_MODE:
            self._reading_mode = bool(cmd.enabled)
            return []
        if kind is CommandKind.START and state is State.IDLE:
            return [Event(now, EventKind.SESSION_STARTED), *self._move(State.FOCUSED, now)]
        if kind is CommandKind.STOP and state is not State.IDLE:
            return [*self._move(State.IDLE, now), Event(now, EventKind.SESSION_ENDED)]
        if kind is CommandKind.PAUSE and state in _ACTIVE:
            return self._move(State.PAUSED, now)
        if kind is CommandKind.RESUME and state is State.PAUSED:
            return self._move(State.FOCUSED, now)
        if kind is CommandKind.BREAK and state in _ACTIVE:
            self._break_end = now + (cmd.duration_s or DEFAULT_BREAK_S)
            return self._move(State.BREAK, now)
        if kind is CommandKind.END_BREAK and state is State.BREAK:
            return self._move(State.FOCUSED, now)
        return []

    def step(self, conditions: Conditions, now: float) -> list[Event]:
        """Advance one tick. IDLE and PAUSED ignore conditions; BREAK only watches its timer."""
        state = self._state
        if state is State.BREAK:
            return self._move(State.FOCUSED, now) if now >= self._break_end else []
        if state not in _ACTIVE:
            return []

        exclude = frozenset({Reason.LOOKING_DOWN}) if self._reading_mode else frozenset()
        confirmed = conditions.top(ConditionLevel.CONFIRMED, exclude)
        if confirmed is Reason.ABSENT:
            return self._move(State.AWAY, now, Reason.ABSENT)
        if confirmed is not None:
            return self._move(State.DISTRACTED, now, confirmed)

        pending = conditions.top(ConditionLevel.PENDING, exclude)
        if pending is None:
            return self._move(State.FOCUSED, now)
        if state in (State.FOCUSED, State.DISTRACTED):
            return self._move(State.DRIFTING, now, pending)
        return []

    def _move(self, to: State, now: float, reason: Reason | None = None) -> list[Event]:
        """Enter ``to``. Re-entering DISTRACTED with a new reason is not a transition."""
        frm = self._state
        if frm is to:
            if to is State.DISTRACTED:
                self._reason = reason
            return []
        self._state = to
        self._reason = reason
        return [Event(now, EventKind.TRANSITION, from_state=frm, to_state=to, reason=reason)]
