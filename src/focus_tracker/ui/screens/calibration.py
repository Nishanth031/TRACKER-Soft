"""Calibration page and the three-step wizard that fills it.

The wizard owns the camera only while it runs: the source is started when the
user presses Start and stopped on success, failure, cancel and window close, so
a forgotten calibration page can never leave the camera on. A failed step is
retried on its own because the recorder keeps the steps already accepted.
"""

from __future__ import annotations

from enum import Enum, auto
from typing import Final

from PySide6.QtCore import QTimer, Signal
from PySide6.QtWidgets import QHBoxLayout, QProgressBar, QWidget

from focus_tracker.core.calibrate import (
    PHASE_ORDER,
    PHASE_PROMPTS,
    PHASE_SECONDS,
    CalibrationRecorder,
)
from focus_tracker.core.calibration import Calibration
from focus_tracker.core.clock import Clock
from focus_tracker.storage.calibration_store import save_calibration
from focus_tracker.storage.errors import StorageError
from focus_tracker.ui import text
from focus_tracker.ui.screens.layout import button, label, page_layout
from focus_tracker.ui.source import FrameSource
from focus_tracker.ui.tokens import DURATIONS, SPACE

INTRO: Final = (
    "Three short steps, about 25 seconds in all. The camera is on only while you calibrate, "
    "and nothing is recorded or saved except a few numbers about your head position."
)
CAMERA_LOST: Final = (
    "The camera stopped during this step. Close other apps using it, then try again."
)
SAVE_FAILED: Final = "The calibration could not be saved. Check the disk and try again."
DONE: Final = "Calibration saved. Your focus checks now use your own head position."
_PROGRESS_STEPS: Final = 100


class _Mode(Enum):
    IDLE = auto()
    RUNNING = auto()
    FAILED = auto()
    DONE = auto()


class CalibrationWizard(QWidget):
    """Prompt, progress bar, retry and cancel for the calibration steps."""

    saved = Signal(object)

    def __init__(
        self,
        source: FrameSource,
        clock: Clock,
        data_dir: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._source = source
        self._clock = clock
        self._data_dir = data_dir
        self._recorder = CalibrationRecorder()
        self._pending: Calibration | None = None
        self._mode = _Mode.IDLE

        column = page_layout(self)
        column.setContentsMargins(0, 0, 0, 0)
        self.step = label("", "muted")
        self.prompt = label(INTRO)
        self.message = label("")
        self.progress = QProgressBar()
        self.progress.setRange(0, _PROGRESS_STEPS)
        self.progress.setTextVisible(False)
        self.progress.setAccessibleName("Calibration step progress")
        self.start_button = button("Start", "primary")
        self.retry_button = button("Try again", "primary")
        self.cancel_button = button("Cancel")
        self.done_button = button("Done", "primary")
        row = QHBoxLayout()
        row.setSpacing(SPACE.sm)
        for widget in (self.start_button, self.retry_button, self.done_button, self.cancel_button):
            row.addWidget(widget)
        row.addStretch()
        for item in (self.step, self.prompt, self.progress, self.message):
            column.addWidget(item)
        column.addLayout(row)
        column.addStretch()

        self.timer = QTimer(self)
        self.timer.setInterval(DURATIONS.tick)
        self.timer.timeout.connect(self.tick)
        self.start_button.clicked.connect(self.begin)
        self.retry_button.clicked.connect(self.retry)
        self.cancel_button.clicked.connect(self.cancel)
        self.done_button.clicked.connect(self.cancel)
        self._show(_Mode.IDLE)

    @property
    def running(self) -> bool:
        return self._mode is _Mode.RUNNING

    @property
    def done(self) -> bool:
        return self._mode is _Mode.DONE

    def begin(self) -> None:
        """Start from the first step with a fresh recorder."""
        self._recorder = CalibrationRecorder()
        self._pending = None
        self._start_phase()

    def retry(self) -> None:
        """Repeat only the step that failed, or only the save if that was what failed."""
        if self._pending is not None:
            self._save(self._pending)
        else:
            self._start_phase()

    def cancel(self) -> None:
        """Stop the camera and return to the start; safe to call at any time."""
        self.timer.stop()
        self._source.stop()
        self._pending = None
        self._show(_Mode.IDLE)

    def tick(self) -> None:
        if self._mode is not _Mode.RUNNING:
            return
        now = self._clock.now()
        for frame in self._source.poll():
            self._recorder.add(frame)
        if self._source.failed:
            self._fail(CAMERA_LOST)
            return
        phase = self._recorder.phase
        if phase is not None:
            left = self._recorder.seconds_left(now)
            self.progress.setValue(round((1 - left / PHASE_SECONDS[phase]) * _PROGRESS_STEPS))
        if self._recorder.is_phase_over(now):
            self._finish_phase()

    def _start_phase(self) -> None:
        self._source.start()
        self._recorder.start_phase(self._clock.now())
        self.progress.setValue(0)
        self._show(_Mode.RUNNING)
        self.timer.start()

    def _finish_phase(self) -> None:
        outcome = self._recorder.finish_phase()
        if outcome.failure is not None:
            self._fail(outcome.failure.message)
        elif self._recorder.is_complete:
            self._save(self._recorder.result().calibration)
        else:
            self._recorder.start_phase(self._clock.now())
            self.progress.setValue(0)
            self._show(_Mode.RUNNING)

    def _save(self, calibration: Calibration) -> None:
        self.timer.stop()
        self._source.stop()
        try:
            save_calibration(self._data_dir, calibration)
        except StorageError:
            self._pending = calibration
            self._show(_Mode.FAILED, SAVE_FAILED)
            return
        self._pending = None
        self._show(_Mode.DONE)
        self.saved.emit(calibration)

    def _fail(self, message: str) -> None:
        self.timer.stop()
        self._source.stop()
        self._show(_Mode.FAILED, message)

    def _show(self, mode: _Mode, message: str = "") -> None:
        self._mode = mode
        phase = self._recorder.phase
        self.message.setText(DONE if mode is _Mode.DONE else message)
        self.message.setVisible(bool(self.message.text()))
        in_steps = mode in (_Mode.RUNNING, _Mode.FAILED) and phase is not None
        self.step.setVisible(in_steps)
        self.progress.setVisible(mode is _Mode.RUNNING)
        if in_steps and phase is not None:
            number = PHASE_ORDER.index(phase) + 1
            self.step.setText(f"Step {number} of {len(PHASE_ORDER)}")
            self.prompt.setText(PHASE_PROMPTS[phase])
        elif mode is _Mode.IDLE:
            self.prompt.setText(INTRO)
        self.prompt.setVisible(mode is not _Mode.DONE)
        self.start_button.setVisible(mode is _Mode.IDLE)
        self.retry_button.setVisible(mode is _Mode.FAILED)
        self.cancel_button.setVisible(mode in (_Mode.RUNNING, _Mode.FAILED))
        self.done_button.setVisible(mode is _Mode.DONE)


class CalibrationPage(QWidget):
    """A stable slot so the window knows one page and the wizard mounts into it."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._layout = page_layout(self)
        self._layout.addWidget(label("Calibration", "title"))
        self._content: QWidget = label(text.CALIBRATION_PENDING, "muted")
        self._layout.addWidget(self._content)
        self._layout.addStretch()

    @property
    def content(self) -> QWidget:
        return self._content

    def set_content(self, widget: QWidget) -> None:
        self._layout.replaceWidget(self._content, widget)
        self._content.deleteLater()
        self._content = widget
