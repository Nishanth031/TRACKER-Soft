"""Turns tokens into a QPalette and a stylesheet.

Both are built from ``tokens`` alone, so no widget carries its own colour and the
contrast test on token pairs covers what the user actually sees.
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

from focus_tracker.ui.tokens import RADII, SPACE, TYPE, Palette, Use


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


@dataclass(frozen=True, slots=True)
class Rule:
    """One stylesheet rule as data, so the contrast check reads what is rendered.

    ``fg`` and ``bg`` are the colours the rule sets; a rule that sets only one
    inherits the other from ``on`` (the surface it sits on, default the window
    surface). ``extra`` holds declarations that carry no colour.
    """

    selector: str
    fg: str | None = None
    bg: str | None = None
    border: str | None = None
    border_px: int = 1
    extra: str = ""
    on: str | None = None
    use: Use = Use.TEXT

    def css(self) -> str:
        parts = []
        if self.fg:
            parts.append(f"color: {self.fg};")
        if self.bg:
            parts.append(f"background: {self.bg};")
        if self.border:
            parts.append(f"border: {self.border_px}px solid {self.border};")
        if self.extra:
            parts.append(self.extra)
        return f"{self.selector} {{ {' '.join(parts)} }}"


def style_rules(p: Palette) -> list[Rule]:
    s, r, t = SPACE, RADII, TYPE
    field = f"border-radius: {r.sm}px; padding: {s.xs}px {s.sm}px;"
    fields = "QLineEdit, QSpinBox, QComboBox, QListWidget, QTableWidget"
    return [
        Rule(
            "QWidget", p.text, p.surface, extra=f"font-family: {t.family}; font-size: {t.body}px;"
        ),
        Rule(
            'QLabel[role="muted"]', p.text_muted, extra=f"font-size: {t.caption}px;", on=p.surface
        ),
        Rule(
            'QLabel[role="title"]',
            extra=f"font-size: {t.title}px; font-weight: {t.weight_strong};",
        ),
        Rule(
            'QLabel[role="display"]',
            extra=f"font-size: {t.display}px; font-weight: {t.weight_regular};",
            use=Use.LARGE_TEXT,
        ),
        Rule('QLabel[role="camera"]', p.accent, extra=f"font-weight: {t.weight_strong};"),
        Rule(
            'QLabel[role="banner"]',
            bg=p.surface_alt,
            extra=f"border-radius: {r.md}px; padding: {s.sm}px {s.md}px;",
        ),
        Rule(
            fields,
            bg=p.surface_alt,
            border=p.border,
            extra=f"{field} selection-background-color: {p.accent}; "
            f"selection-color: {p.on_accent};",
            use=Use.TEXT,
        ),
        Rule(
            "QHeaderView::section",
            p.text_muted,
            p.surface_alt,
            extra=f"border: none; padding: {s.xs}px;",
        ),
        Rule(
            "QPushButton",
            p.text,
            p.surface_alt,
            p.border,
            extra=f"border-radius: {r.sm}px; padding: {s.sm}px {s.md}px; min-height: {s.md}px;",
        ),
        Rule(
            'QPushButton[role="primary"]',
            p.on_accent,
            p.accent,
            extra=f"border: 1px solid {p.accent};",
        ),
        Rule('QPushButton[role="danger"]', p.danger, border=p.danger, on=p.surface_alt),
        Rule(
            'QPushButton[role="nav"]',
            p.text_muted,
            p.surface,
            extra="border: none;",
        ),
        Rule(
            'QPushButton[role="nav"]:checked',
            p.text,
            extra=f"font-weight: {t.weight_strong};",
            on=p.surface,
        ),
        Rule("QPushButton:disabled", p.text_muted, on=p.surface_alt),
        Rule(
            f"QPushButton:focus, {fields.replace(', ', ':focus, ')}:focus",
            border=p.accent,
            border_px=2,
            on=p.surface_alt,
            use=Use.UI,
        ),
    ]


def style_pairs(p: Palette) -> list[tuple[str, str, str, Use]]:
    """Every foreground and background pair the stylesheet draws, from its own rules.

    The first rule is the window default every other rule falls back to.
    """
    base = style_rules(p)[0]
    default_fg, default_bg = base.fg or p.text, base.bg or p.surface
    pairs: list[tuple[str, str, str, Use]] = []
    for rule in style_rules(p):
        background = rule.bg or rule.on or default_bg
        if rule.fg or rule.bg:
            pairs.append((rule.selector, rule.fg or default_fg, background, rule.use))
        if rule.border:
            pairs.append((f"{rule.selector} border", rule.border, background, Use.UI))
    return pairs


def build_stylesheet(p: Palette) -> str:
    return "\n".join(rule.css() for rule in style_rules(p)) + "\n"


def apply_theme(app: QApplication, p: Palette) -> None:
    app.setPalette(build_palette(p))
    app.setStyleSheet(build_stylesheet(p))
