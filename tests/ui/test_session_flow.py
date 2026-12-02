"""Start, nudge, pause and stop with a fake source; the camera is released on close."""

from __future__ import annotations

from collections.abc import Callable

import pytest

from focus_tracker.core.model import EventKind, Reason, State
from focus_tracker.ui import text
from focus_tracker.ui.controller import SessionPlan
from focus_tracker.ui.source import WorkerSource
from focus_tracker.ui.window import MainWindow
from tests.ui.conftest import FakeCameraHandle, Rig

PLAN = SessionPlan(goal="Chapter 3", duration_s=3600.0, reading=False)


def test_a_session_starts_focused_and_turns_the_camera_on(rig: Rig) -> None:
    controller = rig.controller()
    controller.start(PLAN)
    rig.run(controller, 5)
    assert controller.state is State.FOCUSED
    assert controller.camera_active
    assert rig.sink.events[0].kind is EventKind.SESSION_STARTED


def test_looking_away_long_enough_sends_a_plain_nudge(rig: Rig) -> None:
    controller = rig.controller()
    controller.start(PLAN)
    rig.run(controller, 5)
    rig.source.yaw = 60.0
    rig.run(controller, 120)
    assert controller.state is State.DISTRACTED
    assert rig.notifier.messages
    title, message = rig.notifier.messages[0]
    assert message.startswith("You've been looking away for")
    assert "!" not in title + message


def test_pause_releases_the_camera_and_resume_reacquires_it(rig: Rig) -> None:
    controller = rig.controller()
    controller.start(PLAN)
    controller.pause()
    assert controller.state is State.PAUSED
    assert not controller.camera_active
    controller.resume()
    assert controller.camera_active


def test_stop_releases_the_camera_and_summarises(rig: Rig) -> None:
    controller = rig.controller()
    controller.start(PLAN)
    rig.run(controller, 5)
    rig.source.face = False
    rig.run(controller, 25)
    summary = controller.stop()
    assert summary is not None
    assert not controller.camera_active
    assert summary.elapsed_s == pytest.approx(30.0)
    assert 5.0 <= summary.focused_s < 10.0
    assert summary.top_distractions == ((Reason.ABSENT, 1),)
    assert rig.sink.events[-1].kind is EventKind.SESSION_ENDED


def test_the_session_ends_by_itself_when_the_duration_is_reached(rig: Rig) -> None:
    controller = rig.controller()
    controller.start(SessionPlan(goal="", duration_s=10.0, reading=True))
    rig.run(controller, 11)
    assert not controller.running
    assert not controller.camera_active


def test_a_failed_camera_stops_the_session_with_an_actionable_message(rig: Rig) -> None:
    controller = rig.controller()
    controller.start(PLAN)
    rig.source.failed = True
    assert controller.tick() is not None
    assert "Close other apps using it" in rig.notifier.messages[-1][1]


def test_the_window_shows_the_camera_indicator_during_a_session(
    make_window: Callable[..., MainWindow],
) -> None:
    window = make_window()
    window.start_session(PLAN)
    assert window.session_page.camera.text() == "Camera active"
    window.stop_session()
    assert window.stack.currentWidget() is window.summary_page


def test_closing_the_window_stops_the_source(
    make_window: Callable[..., MainWindow], rig: Rig
) -> None:
    window = make_window()
    window.show()
    window.start_session(PLAN)
    window.close()
    assert rig.source.stops >= 1
    assert not rig.source.active
    assert not window.controller.running


def test_closing_the_window_releases_a_worker_backed_camera(
    make_window: Callable[..., MainWindow], rig: Rig
) -> None:
    handles: list[FakeCameraHandle] = []

    def make_handle() -> FakeCameraHandle:
        handles.append(FakeCameraHandle())
        return handles[-1]

    rig.source = WorkerSource(make_handle)  # type: ignore[assignment]
    window = make_window()
    window.show()
    window.start_session(PLAN)
    assert window.controller.camera_active
    window.close()
    assert [h.released for h in handles] == [True]
    assert not window.controller.camera_active


def test_a_source_that_cannot_start_leaves_the_controller_idle_and_says_so(rig: Rig) -> None:
    def refuse() -> None:
        raise OSError("camera busy")

    rig.source.start = refuse  # type: ignore[method-assign]
    controller = rig.controller()
    controller.start(PLAN)
    assert not controller.running
    assert controller.state is State.IDLE
    assert [m for _, m in rig.notifier.messages] == [text.CAMERA_FAILED]
    assert rig.source.stops >= 1
