"""History: past sessions from storage, newest first. Aggregates only."""

from __future__ import annotations

import datetime
from collections.abc import Callable, Sequence

from PySide6.QtWidgets import QAbstractItemView, QTableWidget, QTableWidgetItem, QWidget

from focus_tracker.storage.repository import SessionRecord
from focus_tracker.ui import text
from focus_tracker.ui.screens.layout import label, page_layout


class HistoryPage(QWidget):
    def __init__(
        self, load: Callable[[], Sequence[SessionRecord]], parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self._load = load
        layout = page_layout(self)
        layout.addWidget(label("History", "title"))
        self.empty = label(text.NO_HISTORY, "muted")
        layout.addWidget(self.empty)
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(["Started", "Length"])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setAccessibleName("Past sessions")
        layout.addWidget(self.table)

    def refresh(self) -> None:
        records = sorted(self._load(), key=lambda r: r.started_wall, reverse=True)
        self.table.setRowCount(len(records))
        for row, record in enumerate(records):
            started = datetime.datetime.fromtimestamp(record.started_wall)
            length = text.clock(record.duration_s) if record.duration_s is not None else "-"
            self.table.setItem(row, 0, QTableWidgetItem(started.strftime("%Y-%m-%d %H:%M")))
            self.table.setItem(row, 1, QTableWidgetItem(length))
        self.empty.setVisible(not records)
        self.table.setVisible(bool(records))
