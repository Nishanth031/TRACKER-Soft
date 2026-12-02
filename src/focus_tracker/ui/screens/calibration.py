"""Calibration page: a stable slot that the calibration flow (M7) fills.

The window only knows this page, so the calibration widget can be built and
tested elsewhere and dropped in with ``set_content`` without touching navigation.
"""

from __future__ import annotations

from PySide6.QtWidgets import QWidget

from focus_tracker.ui import text
from focus_tracker.ui.screens.layout import label, page_layout


class CalibrationPage(QWidget):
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
