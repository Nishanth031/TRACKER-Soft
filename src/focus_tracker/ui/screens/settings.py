"""Settings: distracting apps, thresholds in plain words, tier override and data controls.

Destructive and file actions go through injected callables (``confirm``,
``choose_export_path``, ``export``, ``delete_all``) so the page holds no storage
logic and tests can drive it without modal dialogs.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QSpinBox,
    QWidget,
)

from focus_tracker.ui import text
from focus_tracker.ui.screens.layout import button, label, page_layout


class Tier(StrEnum):
    AUTO = "auto"
    LOW = "low"
    BALANCED = "balanced"
    HIGH = "high"


TIER_LABEL: Final[dict[Tier, str]] = {
    Tier.AUTO: "Automatic",
    Tier.LOW: "Light (older laptops)",
    Tier.BALANCED: "Balanced",
    Tier.HIGH: "Detailed (uses more power)",
}

THRESHOLD_LABEL: Final[dict[str, str]] = {
    "absent_s": "Away from the desk for",
    "looking_away_s": "Looking away from the screen for",
    "looking_down_s": "Looking down for",
    "app_s": "Using a distracting app for",
}


@dataclass(frozen=True, slots=True)
class SettingsValues:
    distracting_apps: tuple[str, ...]
    thresholds_s: Mapping[str, int]
    tier: Tier


def _confirm_dialog(title: str, body: str) -> bool:
    answer = QMessageBox.question(
        None,
        title,
        body,
        QMessageBox.StandardButton.Cancel | QMessageBox.StandardButton.Yes,
        QMessageBox.StandardButton.Cancel,
    )
    return answer == QMessageBox.StandardButton.Yes


def _choose_path() -> str | None:
    path, _ = QFileDialog.getSaveFileName(
        None, "Export data", "focus-tracker-export.json", "JSON (*.json);;CSV (*.csv)"
    )
    return path or None


class SettingsPage(QWidget):
    changed = Signal(object)

    def __init__(
        self,
        values: SettingsValues,
        export: Callable[[str], None],
        delete_all: Callable[[], None],
        confirm: Callable[[str, str], bool] = _confirm_dialog,
        choose_export_path: Callable[[], str | None] = _choose_path,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._export = export
        self._delete_all = delete_all
        self._confirm = confirm
        self._choose = choose_export_path
        layout = page_layout(self)
        layout.addWidget(label("Settings", "title"))

        layout.addWidget(label("Distracting apps"))
        self.apps = QListWidget()
        self.apps.setAccessibleName("Distracting apps")
        self.apps.addItems(list(values.distracting_apps))
        self.app_entry = QLineEdit()
        self.app_entry.setPlaceholderText("App name, for example discord")
        self.app_entry.setAccessibleName("App to add")
        self.add_app = button("&Add")
        self.remove_app = button("Re&move selected")
        self.add_app.clicked.connect(self._add_app)
        self.app_entry.returnPressed.connect(self._add_app)
        self.remove_app.clicked.connect(self._remove_app)
        row = QHBoxLayout()
        row.addWidget(self.app_entry)
        row.addWidget(self.add_app)
        row.addWidget(self.remove_app)
        layout.addWidget(self.apps)
        layout.addLayout(row)

        layout.addWidget(label("Nudge me after"))
        form = QFormLayout()
        self.thresholds: dict[str, QSpinBox] = {}
        for key, words in THRESHOLD_LABEL.items():
            spin = QSpinBox()
            spin.setRange(1, 600)
            spin.setSuffix(" s")
            spin.setValue(values.thresholds_s.get(key, 30))
            spin.setAccessibleName(words)
            spin.valueChanged.connect(self._emit)
            self.thresholds[key] = spin
            form.addRow(label(words), spin)
        self.tier = QComboBox()
        self.tier.setAccessibleName("Detection detail")
        for tier, words in TIER_LABEL.items():
            self.tier.addItem(words, tier)
        self.tier.setCurrentIndex(list(Tier).index(values.tier))
        self.tier.currentIndexChanged.connect(self._emit)
        form.addRow(label("Detection detail"), self.tier)
        layout.addLayout(form)

        layout.addWidget(label("Your data stays on this computer.", "muted"))
        data_row = QHBoxLayout()
        self.export_button = button("&Export data")
        self.delete_button = button("De&lete all data", "danger")
        self.export_button.clicked.connect(self._on_export)
        self.delete_button.clicked.connect(self._on_delete)
        data_row.addWidget(self.export_button)
        data_row.addWidget(self.delete_button)
        data_row.addStretch()
        layout.addLayout(data_row)
        self.message = label("", "muted")
        layout.addWidget(self.message)
        layout.addStretch()

    def values(self) -> SettingsValues:
        apps = tuple(self.apps.item(i).text() for i in range(self.apps.count()))
        return SettingsValues(
            distracting_apps=apps,
            thresholds_s={k: s.value() for k, s in self.thresholds.items()},
            tier=Tier(self.tier.currentData()),
        )

    def _emit(self) -> None:
        self.changed.emit(self.values())

    def _add_app(self) -> None:
        name = self.app_entry.text().strip()
        existing = {self.apps.item(i).text() for i in range(self.apps.count())}
        if name and name not in existing:
            self.apps.addItem(name)
            self._emit()
        self.app_entry.clear()

    def _remove_app(self) -> None:
        for item in self.apps.selectedItems():
            self.apps.takeItem(self.apps.row(item))
        self._emit()

    def _on_export(self) -> None:
        path = self._choose()
        if path is None:
            return
        try:
            self._export(path)
        except OSError:
            self.message.setText(text.EXPORT_FAILED)
            return
        self.message.setText(text.EXPORTED)

    def _on_delete(self) -> None:
        if self._confirm(text.DELETE_CONFIRM_TITLE, text.DELETE_CONFIRM_BODY):
            self._delete_all()
            self.message.setText(text.DELETED)
