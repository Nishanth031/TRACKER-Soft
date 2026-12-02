"""In-session: a quiet dot, elapsed time, pause and stop, and the camera indicator.

The camera indicator is text plus colour, never colour alone, and always reflects
the source's real state so the user can trust it.
"""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QWidget

from focus_tracker.core.model import State
from focus_tracker.ui import text
from focus_tracker.ui.screens.layout import button, label, page_layout
from focus_tracker.ui.tokens import SPACE, Palette
from focus_tracker.ui.widgets import StatusDot


class InSessionPage(QWidget):
    pause_toggled = Signal()
    stop_requested = Signal()

    def __init__(self, palette: Palette, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = page_layout(self)
        self.goal = label(text.NO_GOAL, "title")
        layout.addWidget(self.goal)

        status_row = QHBoxLayout()
        status_row.setSpacing(SPACE.sm)
        self.dot = StatusDot(palette)
        self.state = label(text.STATE_LABEL[State.IDLE])
        self.state.setAccessibleName("Focus state")
        status_row.addWidget(self.dot)
        status_row.addWidget(self.state)
        status_row.addStretch()
        layout.addLayout(status_row)

        self.elapsed = label(text.clock(0), "display")
        self.elapsed.setAccessibleName("Elapsed time")
        layout.addWidget(self.elapsed)

        self.camera = label(text.CAMERA_OFF, "muted")
        self.camera.setAccessibleName("Camera status")
        layout.addWidget(self.camera)

        buttons = QHBoxLayout()
        self.pause_button = button("&Pause")
        self.stop_button = button("St&op", "primary")
        self.pause_button.clicked.connect(self.pause_toggled.emit)
        self.stop_button.clicked.connect(self.stop_requested.emit)
        buttons.addWidget(self.pause_button)
        buttons.addWidget(self.stop_button)
        buttons.addStretch()
        layout.addLayout(buttons)
        layout.addStretch()

    def show_status(self, goal: str, state: State, elapsed_s: float, camera_active: bool) -> None:
        self.goal.setText(goal or text.NO_GOAL)
        self.dot.set_state(state)
        self.state.setText(text.STATE_LABEL[state])
        self.elapsed.setText(text.clock(elapsed_s))
        self.pause_button.setText("&Resume" if state is State.PAUSED else "&Pause")
        self.camera.setText(text.CAMERA_ON if camera_active else text.CAMERA_OFF)
        self.camera.setProperty("role", "camera" if camera_active else "muted")
        self.camera.style().unpolish(self.camera)
        self.camera.style().polish(self.camera)
