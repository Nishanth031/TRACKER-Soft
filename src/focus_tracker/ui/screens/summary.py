"""Summary: focused minutes, drifts, top distractions and one neutral sentence."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QWidget

from focus_tracker.ui import text
from focus_tracker.ui.controller import SessionSummary
from focus_tracker.ui.screens.layout import button, label, page_layout


class SummaryPage(QWidget):
    done = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = page_layout(self)
        layout.addWidget(label("Session summary", "title"))
        self.goal = label("")
        self.focused = label("")
        self.drifts = label("")
        self.distractions = label("")
        self.feedback = label("", "muted")
        for widget in (self.goal, self.focused, self.drifts, self.distractions, self.feedback):
            layout.addWidget(widget)
        self.done_button = button("&Done", "primary")
        self.done_button.clicked.connect(self.done.emit)
        layout.addWidget(self.done_button)
        layout.addStretch()

    def show_summary(self, s: SessionSummary) -> None:
        self.goal.setText(s.goal or text.NO_GOAL)
        self.focused.setText(f"Focused for {text.clock(s.focused_s)} of {text.clock(s.elapsed_s)}.")
        self.drifts.setText(f"Drifts: {s.drifts}. Nudges: {s.nudges}.")
        if s.top_distractions:
            names = ", ".join(text.REASON_LABEL[r].lower() for r, _ in s.top_distractions)
            self.distractions.setText(f"Most common: {names}.")
        else:
            self.distractions.setText("No distractions were confirmed.")
        self.feedback.setText(text.feedback(s.focused_s, s.elapsed_s))
