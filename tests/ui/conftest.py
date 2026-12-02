"""Qt fixtures for UI tests without pytest-qt: one offscreen QApplication and fakes.

The platform is forced to ``offscreen`` before Qt loads so the tests never need a
display, a GPU or a tray.
"""

from __future__ import annotations

import os
import time

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from collections.abc import Callable, Iterator

import pytest
from PySide6.QtWidgets import QApplication

from focus_tracker.core.calibration import Calibration
from focus_tracker.core.clock import FakeClock
from focus_tracker.core.config import default_config
from focus_tracker.core.model import Event
from focus_tracker.core.replay import Session
from focus_tracker.core.signals import SignalFrame
from focus_tracker.platform.interfaces import Notifier
from focus_tracker.storage.repository import SessionRecord
from focus_tracker.ui.controller import SessionController
from focus_tracker.ui.screens import HistoryPage, SettingsPage, SettingsValues, Tier
from focus_tracker.ui.tokens import LIGHT
from focus_tracker.ui.window import MainWindow
from focus_tracker.worker.protocol import WorkerStatus


@pytest.fixture(scope="session")
def qapp() -> QApplication:
    existing = QApplication.instance()
    return existing if isinstance(existing, QApplication) else QApplication([])


def frame(t: float, face: bool, seq: int = 0, yaw: float = 0.0) -> SignalFrame:
    return SignalFrame(
        seq=seq,
        t_mono=t,
        face_present=face,
        face_confidence=0.95 if face else 0.0,
        yaw_deg=yaw if face else None,
        pitch_deg=0.0 if face else None,
        roll_deg=0.0 if face else None,
        ear=0.3 if face else None,
        iris_offset=(0.0, 0.0) if face else None,
        phone_ran=False,
        phones=(),
        timings=(),
    )


class FakeSource:
    """Emits one frame per poll at the clock's time; ``face`` decides what it shows."""

    def __init__(self, clock: FakeClock) -> None:
        self.clock = clock
        self.face = True
        self.yaw = 0.0
        self.active = False
        self.failed = False
        self.starts = 0
        self.stops = 0
        self._seq = 0

    def start(self) -> None:
        self.active = True
        self.starts += 1

    def stop(self) -> None:
        self.active = False
        self.stops += 1

    def poll(self) -> list[SignalFrame]:
        if not self.active:
            return []
        self._seq += 1
        return [frame(self.clock.now(), self.face, self._seq, self.yaw)]


class FakeCameraHandle:
    """Stands in for WorkerHandle; ``stop`` is where the worker releases the camera.

    ``frames`` blocks for ``timeout_s`` like the real handle, then yields what the
    test queued: a status, an exception to raise, or nothing.
    """

    def __init__(self, status: WorkerStatus | None = None, raises: Exception | None = None) -> None:
        self.released = False
        self._status = status
        self._raises = raises

    def start(self) -> None:
        return None

    def stop(self) -> bool:
        self.released = True
        return True

    def frames(self, timeout_s: float | None = None) -> Iterator[object]:
        time.sleep(timeout_s or 0.0)
        if self._raises is not None:
            raise self._raises
        if self._status is not None:
            yield self._status
        else:
            yield frame(0.0, True)


class RecordingSink:
    def __init__(self) -> None:
        self.events: list[Event] = []

    def handle(self, event: Event) -> None:
        self.events.append(event)


class RecordingNotifier:
    def __init__(self) -> None:
        self.messages: list[tuple[str, str]] = []

    def notify(self, title: str, message: str) -> None:
        self.messages.append((title, message))


class Rig:
    """A controller wired to fakes, plus the fakes so a test can inspect them."""

    def __init__(self) -> None:
        self.clock = FakeClock()
        self.source = FakeSource(self.clock)
        self.sink = RecordingSink()
        self.notifier = RecordingNotifier()

    def controller(self, notifier: Notifier | None = None) -> SessionController:
        config = default_config()

        def make_session() -> Session:
            return Session(config, Calibration.uncalibrated(), self.clock, self.clock)

        return SessionController(
            make_session, self.sink, self.source, notifier or self.notifier, self.clock
        )

    def run(self, controller: SessionController, seconds: float, step: float = 0.1) -> None:
        for _ in range(round(seconds / step)):
            self.clock.advance(step)
            controller.tick()


@pytest.fixture
def rig() -> Rig:
    return Rig()


def settings_values() -> SettingsValues:
    return SettingsValues(
        distracting_apps=("discord",),
        thresholds_s={"absent_s": 20, "looking_away_s": 15, "looking_down_s": 20, "app_s": 10},
        tier=Tier.AUTO,
    )


class FakeData:
    def __init__(self) -> None:
        self.sessions: list[SessionRecord] = [SessionRecord(1, 1_700_000_000.0, None, 1500.0)]
        self.exports: list[str] = []
        self.deleted = 0

    def export(self, path: str) -> None:
        self.exports.append(path)

    def delete_all(self) -> None:
        self.deleted += 1
        self.sessions.clear()


@pytest.fixture
def make_window(qapp: QApplication, rig: Rig) -> Iterator[Callable[..., MainWindow]]:
    windows: list[MainWindow] = []

    def build(**settings_kw: object) -> MainWindow:
        data = FakeData()
        history = HistoryPage(lambda: data.sessions)
        settings = SettingsPage(settings_values(), data.export, data.delete_all, **settings_kw)  # type: ignore[arg-type]
        window = MainWindow(lambda _n: rig.controller(), LIGHT, history, settings, use_tray=False)
        windows.append(window)
        return window

    yield build
    for window in windows:
        window.close()
        window.deleteLater()
