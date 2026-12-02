"""Start Session: a goal, a duration and a mode, then Start."""

from __future__ import annotations

from typing import Final

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QRadioButton,
    QSpinBox,
    QWidget,
)

from focus_tracker.ui.controller import SessionPlan
from focus_tracker.ui.screens.layout import button, label, page_layout

DEFAULT_MINUTES: Final = 25
MAX_GOAL_CHARS: Final = 120


class StartPage(QWidget):
    start_requested = Signal(object)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = page_layout(self)
        layout.addWidget(label("Start a session", "title"))

        self.goal = QLineEdit()
        self.goal.setPlaceholderText("For example, finish chapter 3 problems")
        self.goal.setMaxLength(MAX_GOAL_CHARS)
        self.goal.setAccessibleName("Goal")
        self.minutes = QSpinBox()
        self.minutes.setRange(5, 180)
        self.minutes.setSingleStep(5)
        self.minutes.setValue(DEFAULT_MINUTES)
        self.minutes.setSuffix(" min")
        self.minutes.setAccessibleName("Duration in minutes")

        self.screen_mode = QRadioButton("Scr&een work")
        self.reading_mode = QRadioButton("&Reading from paper")
        self.screen_mode.setChecked(True)
        modes = QButtonGroup(self)
        modes.addButton(self.screen_mode)
        modes.addButton(self.reading_mode)
        mode_row = QHBoxLayout()
        mode_row.addWidget(self.screen_mode)
        mode_row.addWidget(self.reading_mode)
        mode_row.addStretch()

        form = QFormLayout()
        goal_label = label("&Goal")
        goal_label.setBuddy(self.goal)
        minutes_label = label("&Duration")
        minutes_label.setBuddy(self.minutes)
        form.addRow(goal_label, self.goal)
        form.addRow(minutes_label, self.minutes)
        form.addRow(label("Mode"), mode_row)
        layout.addLayout(form)
        layout.addWidget(
            label("Reading mode allows looking down at a book without a nudge.", "muted")
        )

        self.start_button = button("S&tart", "primary")
        self.start_button.setDefault(True)
        self.start_button.clicked.connect(self._emit)
        self.goal.returnPressed.connect(self._emit)
        layout.addWidget(self.start_button)
        layout.addStretch()

    def plan(self) -> SessionPlan:
        return SessionPlan(
            goal=self.goal.text().strip(),
            duration_s=self.minutes.value() * 60.0,
            reading=self.reading_mode.isChecked(),
        )

    def _emit(self) -> None:
        self.start_requested.emit(self.plan())
