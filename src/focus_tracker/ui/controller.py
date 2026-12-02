"""Drives one focus session from the UI without knowing about widgets.

Everything it talks to is injected (the core ``Session``, an ``EventSink``, a
``FrameSource``, a ``Notifier`` and a clock), so the whole start, nudge and stop
flow is testable with fakes and no camera. Kept free of Qt for the same reason.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field

from focus_tracker.core.clock import Clock
from focus_tracker.core.model import Command, CommandKind, Event, EventKind, Reason, State
from focus_tracker.core.replay import Session
from focus_tracker.core.signals import ActivitySample
from focus_tracker.core.sink import EventSink
from focus_tracker.platform.interfaces import Notifier
from focus_tracker.ui import text
from focus_tracker.ui.source import FrameSource

_OFF_TASK = frozenset({State.DRIFTING, State.DISTRACTED, State.AWAY})


@dataclass(frozen=True, slots=True)
class SessionPlan:
    goal: str
    duration_s: float
    reading: bool


@dataclass(frozen=True, slots=True)
class SessionSummary:
    goal: str
    elapsed_s: float
    focused_s: float
    drifts: int
    nudges: int
    top_distractions: tuple[tuple[Reason, int], ...]


@dataclass(slots=True)
class _Tally:
    started_at: float
    focused_s: float = 0.0
    drifts: int = 0
    nudges: int = 0
    reasons: Counter[Reason] = field(default_factory=Counter)
    off_task_since: float | None = None


class SessionController:
    """Owns the lifecycle so stop, pause and close always release the source."""

    def __init__(
        self,
        make_session: Callable[[], Session],
        sink: EventSink,
        source: FrameSource,
        notifier: Notifier,
        clock: Clock,
        activity: Callable[[], ActivitySample] | None = None,
    ) -> None:
        self._make_session = make_session
        self._sink = sink
        self._source = source
        self._notifier = notifier
        self._clock = clock
        self._activity = activity
        self._session: Session | None = None
        self._plan: SessionPlan | None = None
        self._tally: _Tally | None = None
        self._last_t = 0.0
        self.on_change: Callable[[], None] = lambda: None

    @property
    def state(self) -> State:
        return self._session.state if self._session is not None else State.IDLE

    @property
    def running(self) -> bool:
        return self._session is not None

    @property
    def camera_active(self) -> bool:
        return self._source.active

    @property
    def plan(self) -> SessionPlan | None:
        return self._plan

    @property
    def elapsed_s(self) -> float:
        if self._tally is None:
            return 0.0
        return self._clock.now() - self._tally.started_at

    def start(self, plan: SessionPlan) -> None:
        """Begin a session, or tell the user why the camera could not start.

        The source starts first so a failure leaves the controller idle instead of
        showing a running session with no camera behind it.
        """
        if self._session is not None:
            raise RuntimeError("a session is already running")
        try:
            self._source.start()
        except Exception:  # a worker can fail to start for many reasons; all mean no camera
            self._source.stop()
            self._notifier.notify(text.APP_NAME, text.CAMERA_FAILED)
            return
        self._session = self._make_session()
        self._plan = plan
        now = self._clock.now()
        self._tally = _Tally(started_at=now)
        self._last_t = now
        self._feed(Command(CommandKind.SET_READING_MODE, enabled=plan.reading))
        self._feed(Command(CommandKind.START))
        self.on_change()

    def pause(self) -> None:
        if self._session is None or self.state is State.PAUSED:
            return
        self._feed(Command(CommandKind.PAUSE))
        self._source.stop()
        self.on_change()

    def resume(self) -> None:
        if self._session is None or self.state is not State.PAUSED:
            return
        self._source.start()
        self._feed(Command(CommandKind.RESUME))
        self.on_change()

    def stop(self) -> SessionSummary | None:
        """End the session and release the camera. Safe to call when idle."""
        self._source.stop()
        if self._session is None:
            return None
        self._feed(Command(CommandKind.STOP))
        summary = self._summary()
        self._session = self._plan = self._tally = None
        self.on_change()
        return summary

    def tick(self) -> SessionSummary | None:
        """Advance one step. Returns a summary when the session ends by itself."""
        if self._session is None:
            return None
        if self._source.failed:
            self._notifier.notify(text.APP_NAME, text.CAMERA_FAILED)
            return self.stop()
        self._accrue()
        for frame in self._source.poll():
            self._session.feed(frame)
        if self._activity is not None and self.state is not State.PAUSED:
            self._session.feed(self._activity())
        self._dispatch(self._session.tick())
        if self._plan is not None and self.elapsed_s >= self._plan.duration_s:
            return self.stop()
        self.on_change()
        return None

    def _feed(self, command: Command) -> None:
        if self._session is not None:
            self._accrue()
            self._dispatch(self._session.feed(command))

    def _dispatch(self, events: list[Event]) -> None:
        tally = self._tally
        for event in events:
            self._sink.handle(event)
            if tally is None:
                continue
            if event.kind is EventKind.TRANSITION:
                self._on_transition(tally, event)
            elif event.kind is EventKind.NUDGE:
                tally.nudges += 1
                since = tally.off_task_since
                held = event.t - since if since is not None else 0.0
                self._notifier.notify(text.NUDGE_TITLE, text.nudge_message(event.reason, held))

    def _on_transition(self, tally: _Tally, event: Event) -> None:
        if event.to_state is State.DRIFTING:
            tally.drifts += 1
        if event.to_state in (State.DISTRACTED, State.AWAY) and event.reason is not None:
            tally.reasons[event.reason] += 1
        if event.to_state in _OFF_TASK:
            if tally.off_task_since is None:
                tally.off_task_since = event.t
        else:
            tally.off_task_since = None

    def _accrue(self) -> None:
        """Credit focused time since the last step, using the state held during it."""
        now = self._clock.now()
        if self._tally is not None and self.state is State.FOCUSED:
            self._tally.focused_s += now - self._last_t
        self._last_t = now

    def _summary(self) -> SessionSummary:
        t, plan = self._tally, self._plan
        if t is None or plan is None:
            raise RuntimeError("no session to summarise")
        return SessionSummary(
            goal=plan.goal,
            elapsed_s=self._clock.now() - t.started_at,
            focused_s=t.focused_s,
            drifts=t.drifts,
            nudges=t.nudges,
            top_distractions=tuple(t.reasons.most_common(3)),
        )
