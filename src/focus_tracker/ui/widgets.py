"""Small painted widgets and icons.

Shapes are drawn with QPainter instead of shipping an icon set, so there is no
third-party artwork to licence and everything renders crisply at any DPI.
"""

from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPaintEvent, QPixmap
from PySide6.QtWidgets import QWidget

from focus_tracker.core.model import State
from focus_tracker.ui.tokens import STATUS_DOT_PX, Palette


def state_colour(p: Palette, state: State) -> str:
    return {
        State.FOCUSED: p.focused,
        State.DRIFTING: p.drifting,
        State.DISTRACTED: p.distracted,
        State.AWAY: p.distracted,
    }.get(state, p.away)


class StatusDot(QWidget):
    """A quiet filled circle; colour carries state, a label next to it carries meaning."""

    def __init__(self, palette: Palette, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._palette = palette
        self._state = State.IDLE
        self.setFixedSize(QSize(STATUS_DOT_PX, STATUS_DOT_PX))

    @property
    def state(self) -> State:
        return self._state

    def set_state(self, state: State) -> None:
        if state is not self._state:
            self._state = state
            self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt override
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(state_colour(self._palette, self._state)))
        painter.drawEllipse(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5))
        painter.end()


def dot_icon(colour: str, size: int = 32) -> QIcon:
    """A round icon for the tray and window, drawn at 1x and 2x for high-DPI."""
    icon = QIcon()
    for scale in (1, 2):
        pixmap = QPixmap(size * scale, size * scale)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(colour))
        inset = size * scale * 0.15
        side = size * scale - 2 * inset
        painter.drawEllipse(QRectF(inset, inset, side, side))
        painter.end()
        icon.addPixmap(pixmap)
    return icon
