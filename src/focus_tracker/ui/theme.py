"""Turns tokens into a QPalette and a stylesheet.

Both are built from ``tokens`` alone, so no widget carries its own colour and the
contrast test on token pairs covers what the user actually sees.
"""

from __future__ import annotations

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

from focus_tracker.ui.tokens import RADII, SPACE, TYPE, Palette


def build_palette(p: Palette) -> QPalette:
    pal = QPalette()
    roles = {
        QPalette.ColorRole.Window: p.surface,
        QPalette.ColorRole.WindowText: p.text,
        QPalette.ColorRole.Base: p.surface_alt,
        QPalette.ColorRole.AlternateBase: p.surface,
        QPalette.ColorRole.Text: p.text,
        QPalette.ColorRole.PlaceholderText: p.text_muted,
        QPalette.ColorRole.Button: p.surface_alt,
        QPalette.ColorRole.ButtonText: p.text,
        QPalette.ColorRole.Highlight: p.accent,
        QPalette.ColorRole.HighlightedText: p.on_accent,
        QPalette.ColorRole.ToolTipBase: p.surface_alt,
        QPalette.ColorRole.ToolTipText: p.text,
        QPalette.ColorRole.Link: p.accent,
    }
    for role, colour in roles.items():
        pal.setColor(role, QColor(colour))
    return pal


def build_stylesheet(p: Palette) -> str:
    s, r, t = SPACE, RADII, TYPE
    return f"""
QWidget {{
    background: {p.surface}; color: {p.text};
    font-family: {t.family}; font-size: {t.body}px;
}}
QLabel[role="muted"] {{ color: {p.text_muted}; font-size: {t.caption}px; }}
QLabel[role="title"] {{ font-size: {t.title}px; font-weight: {t.weight_strong}; }}
QLabel[role="display"] {{ font-size: {t.display}px; font-weight: {t.weight_regular}; }}
QLabel[role="camera"] {{ color: {p.accent}; font-weight: {t.weight_strong}; }}
QLabel[role="banner"] {{
    background: {p.surface_alt}; border-radius: {r.md}px; padding: {s.sm}px {s.md}px;
}}
QLineEdit, QSpinBox, QComboBox, QListWidget, QTableWidget {{
    background: {p.surface_alt}; border: 1px solid {p.border};
    border-radius: {r.sm}px; padding: {s.xs}px {s.sm}px;
    selection-background-color: {p.accent}; selection-color: {p.on_accent};
}}
QHeaderView::section {{
    background: {p.surface_alt}; color: {p.text_muted}; border: none; padding: {s.xs}px;
}}
QPushButton {{
    background: {p.surface_alt}; color: {p.text}; border: 1px solid {p.border};
    border-radius: {r.sm}px; padding: {s.sm}px {s.md}px; min-height: {s.md}px;
}}
QPushButton[role="primary"] {{
    background: {p.accent}; color: {p.on_accent}; border: 1px solid {p.accent};
}}
QPushButton[role="danger"] {{ color: {p.danger}; border: 1px solid {p.danger}; }}
QPushButton[role="nav"] {{ border: none; background: {p.surface}; color: {p.text_muted}; }}
QPushButton[role="nav"]:checked {{ color: {p.text}; font-weight: {t.weight_strong}; }}
QPushButton:disabled {{ color: {p.text_muted}; }}
QPushButton:focus, QLineEdit:focus, QSpinBox:focus, QComboBox:focus,
QListWidget:focus, QTableWidget:focus {{ border: 2px solid {p.accent}; }}
"""


def apply_theme(app: QApplication, p: Palette) -> None:
    app.setPalette(build_palette(p))
    app.setStyleSheet(build_stylesheet(p))
