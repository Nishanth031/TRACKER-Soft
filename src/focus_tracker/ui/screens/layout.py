"""Shared layout helpers so every screen uses the same spacing and label roles."""

from __future__ import annotations

from PySide6.QtWidgets import QLabel, QPushButton, QVBoxLayout, QWidget

from focus_tracker.ui.tokens import SPACE


def page_layout(page: QWidget) -> QVBoxLayout:
    layout = QVBoxLayout(page)
    layout.setContentsMargins(SPACE.lg, SPACE.lg, SPACE.lg, SPACE.lg)
    layout.setSpacing(SPACE.md)
    return layout


def label(text: str, role: str | None = None) -> QLabel:
    widget = QLabel(text)
    widget.setWordWrap(True)
    if role is not None:
        widget.setProperty("role", role)
    return widget


def button(text: str, role: str | None = None) -> QPushButton:
    widget = QPushButton(text)
    widget.setAccessibleName(text.replace("&", ""))
    if role is not None:
        widget.setProperty("role", role)
    return widget
