"""The calibration wizard walks the three steps, saves the result and always frees the camera."""

from __future__ import annotations

import dataclasses
from collections.abc import Callable
from pathlib import Path

from PySide6.QtWidgets import QApplication

from focus_tracker.core.calibrate import PHASE_PROMPTS, PHASE_SECONDS, CalibrationPhase
from focus_tracker.core.clock import FakeClock
from focus_tracker.core.signals import SignalFrame
from focus_tracker.storage.calibration_store import load_calibration
from focus_tracker.ui.screens.calibration import CalibrationWizard
from focus_tracker.ui.window import MainWindow
from tests.ui.conftest import FakeSource, Rig

PITCH = {
    CalibrationPhase.SCREEN: 0.0,
    CalibrationPhase.DESK: -20.0,
    CalibrationPhase.PHONE: -10.0,
}


class PitchSource(FakeSource):
    """A fake that looks wherever the test says, one frame per poll."""

    def __init__(self, clock: FakeClock) -> None:
        super().__init__(clock)
        self.pitch = 0.0

    def poll(self) -> list[SignalFrame]:
        return [
            dataclasses.replace(f, pitch_deg=self.pitch if f.face_present else None)
            for f in super().poll()
        ]


def run_phase(
    wizard: CalibrationWizard,
    source: PitchSource,
    phase: CalibrationPhase,
    pitch: float | None = None,
) -> None:
    source.pitch = PITCH[phase] if pitch is None else pitch
    for _ in range(round(PHASE_SECONDS[phase] * 10) + 1):
        source.clock.advance(0.1)
        wizard.tick()


def make_wizard(rig: Rig, tmp_path: Path) -> tuple[CalibrationWizard, PitchSource]:
    source = PitchSource(rig.clock)
    return CalibrationWizard(source, rig.clock, str(tmp_path)), source


def test_three_good_steps_save_a_calibration_and_release_the_camera(
    qapp: QApplication, rig: Rig, tmp_path: Path
) -> None:
    wizard, source = make_wizard(rig, tmp_path)
    saved: list[object] = []
    wizard.saved.connect(saved.append)
    wizard.begin()
    assert source.active
    assert wizard.prompt.text() == PHASE_PROMPTS[CalibrationPhase.SCREEN]
    for phase in PITCH:
        run_phase(wizard, source, phase)
    assert wizard.done
    assert not source.active
    loaded = load_calibration(str(tmp_path))
    assert loaded is not None
    assert loaded.is_calibrated
    assert loaded.phone_pitch_deg == -10.0
    assert saved == [loaded]
    assert wizard.done_button.isHidden() is False


def test_a_failed_step_shows_its_message_and_retry_repeats_only_that_step(
    qapp: QApplication, rig: Rig, tmp_path: Path
) -> None:
    wizard, source = make_wizard(rig, tmp_path)
    wizard.begin()
    run_phase(wizard, source, CalibrationPhase.SCREEN)
    assert wizard.prompt.text() == PHASE_PROMPTS[CalibrationPhase.DESK]

    run_phase(wizard, source, CalibrationPhase.DESK, pitch=0.0)
    assert not wizard.running
    assert not source.active
    assert "did not tilt down" in wizard.message.text()
    assert not wizard.retry_button.isHidden()
    assert wizard.prompt.text() == PHASE_PROMPTS[CalibrationPhase.DESK]

    wizard.retry()
    assert source.active
    assert wizard.prompt.text() == PHASE_PROMPTS[CalibrationPhase.DESK]
    for phase in (CalibrationPhase.DESK, CalibrationPhase.PHONE):
        run_phase(wizard, source, phase)
    assert wizard.done
    assert load_calibration(str(tmp_path)) is not None


def test_a_lost_face_fails_the_step_with_the_core_message(
    qapp: QApplication, rig: Rig, tmp_path: Path
) -> None:
    wizard, source = make_wizard(rig, tmp_path)
    wizard.begin()
    source.face = False
    run_phase(wizard, source, CalibrationPhase.SCREEN)
    assert "face was not clearly visible" in wizard.message.text()
    assert not source.active


def test_a_camera_failure_stops_the_source_and_offers_retry(
    qapp: QApplication, rig: Rig, tmp_path: Path
) -> None:
    wizard, source = make_wizard(rig, tmp_path)
    wizard.begin()
    source.failed = True
    wizard.tick()
    assert not source.active
    assert "camera stopped" in wizard.message.text()
    assert not wizard.retry_button.isHidden()


def test_cancel_stops_the_source_and_saves_nothing(
    qapp: QApplication, rig: Rig, tmp_path: Path
) -> None:
    wizard, source = make_wizard(rig, tmp_path)
    wizard.begin()
    wizard.cancel_button.click()
    assert not source.active
    assert not wizard.running
    assert not wizard.timer.isActive()
    assert load_calibration(str(tmp_path)) is None


def test_closing_the_window_or_leaving_the_page_stops_the_source(
    make_window: Callable[..., MainWindow], rig: Rig, tmp_path: Path
) -> None:
    window = make_window()
    wizard, source = make_wizard(rig, tmp_path)
    window.mount_calibration(wizard)
    window.show_page(window.calibration_page)
    wizard.begin()
    assert source.active
    window.show_page(window.history_page)
    assert not source.active

    window.show_page(window.calibration_page)
    wizard.begin()
    window.close()
    assert not source.active


def test_an_idle_wizard_never_starts_the_camera(
    qapp: QApplication, rig: Rig, tmp_path: Path
) -> None:
    wizard, source = make_wizard(rig, tmp_path)
    source.clock.advance(1.0)
    wizard.tick()
    assert source.starts == 0
    assert not wizard.running
