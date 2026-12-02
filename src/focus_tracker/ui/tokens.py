"""The design system: every colour, size and duration the UI may use.

Widgets and the stylesheet read only from here, so a theme change or a contrast
fix happens in one place and the contrast test covers everything shown on screen.
The palette is deliberately small: one accent, two neutral surfaces, and status
colours that are only ever used for the status dot and short labels.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Final


class ThemeName(StrEnum):
    LIGHT = "light"
    DARK = "dark"


@dataclass(frozen=True, slots=True)
class Palette:
    surface: str
    surface_alt: str
    text: str
    text_muted: str
    border: str
    accent: str
    on_accent: str
    danger: str
    focused: str
    drifting: str
    distracted: str
    away: str


LIGHT: Final = Palette(
    surface="#FFFFFF",
    surface_alt="#F3F4F6",
    text="#1A1C1E",
    text_muted="#50565E",
    border="#80868F",
    accent="#1F6F5C",
    on_accent="#FFFFFF",
    danger="#B3261E",
    focused="#2E7D4F",
    drifting="#8A5D00",
    distracted="#B3261E",
    away="#5F6670",
)

DARK: Final = Palette(
    surface="#121416",
    surface_alt="#1E2124",
    text="#E8EAED",
    text_muted="#A6ACB3",
    border="#6B7178",
    accent="#5FC2A8",
    on_accent="#0B2B23",
    danger="#F2867D",
    focused="#5CC98A",
    drifting="#E0B44C",
    distracted="#F2867D",
    away="#9AA1A9",
)

PALETTES: Final[dict[ThemeName, Palette]] = {ThemeName.LIGHT: LIGHT, ThemeName.DARK: DARK}


@dataclass(frozen=True, slots=True)
class TypeScale:
    """Pixel sizes in logical pixels; Qt scales them for the display's DPI."""

    caption: int = 12
    body: int = 14
    title: int = 18
    display: int = 32
    weight_regular: int = 400
    weight_strong: int = 600
    family: str = "Segoe UI, Ubuntu, Cantarell, Helvetica Neue, Arial, sans-serif"


@dataclass(frozen=True, slots=True)
class Spacing:
    """A 4 px base with 8 px steps for layout, so everything aligns on one grid."""

    xs: int = 4
    sm: int = 8
    md: int = 16
    lg: int = 24
    xl: int = 32


@dataclass(frozen=True, slots=True)
class Radii:
    sm: int = 4
    md: int = 8


@dataclass(frozen=True, slots=True)
class Durations:
    """Milliseconds. Motion is short so the app never feels busy."""

    fast: int = 120
    normal: int = 200
    tick: int = 100


TYPE: Final = TypeScale()
SPACE: Final = Spacing()
RADII: Final = Radii()
DURATIONS: Final = Durations()
STATUS_DOT_PX: Final = 12
LARGE_TEXT_PX: Final = 24


class Use(StrEnum):
    """How a foreground colour is used, which decides the WCAG AA ratio it needs."""

    TEXT = "text"
    LARGE_TEXT = "large_text"
    UI = "ui"


REQUIRED_RATIO: Final[dict[Use, float]] = {Use.TEXT: 4.5, Use.LARGE_TEXT: 3.0, Use.UI: 3.0}


def colour_pairs(p: Palette) -> list[tuple[str, str, str, Use]]:
    """Token pairs checked directly, chiefly the status colours the stylesheet never draws.

    The stylesheet's own pairs come from ``theme.style_pairs``.

    Returned as (name, foreground, background, use) so a contrast failure names the pair.
    """
    pairs: list[tuple[str, str, str, Use]] = []
    for bg_name, bg in (("surface", p.surface), ("surface_alt", p.surface_alt)):
        pairs += [
            (f"text/{bg_name}", p.text, bg, Use.TEXT),
            (f"text_muted/{bg_name}", p.text_muted, bg, Use.TEXT),
            (f"accent/{bg_name}", p.accent, bg, Use.TEXT),
            (f"danger/{bg_name}", p.danger, bg, Use.TEXT),
            (f"border/{bg_name}", p.border, bg, Use.UI),
            (f"focused/{bg_name}", p.focused, bg, Use.UI),
            (f"drifting/{bg_name}", p.drifting, bg, Use.UI),
            (f"distracted/{bg_name}", p.distracted, bg, Use.UI),
            (f"away/{bg_name}", p.away, bg, Use.UI),
        ]
    pairs.append(("on_accent/accent", p.on_accent, p.accent, Use.TEXT))
    pairs.append(("text/surface@display", p.text, p.surface, Use.LARGE_TEXT))
    return pairs


def _channel(c: int) -> float:
    s = c / 255
    return s / 12.92 if s <= 0.04045 else ((s + 0.055) / 1.055) ** 2.4


def relative_luminance(hex_colour: str) -> float:
    """WCAG 2.x relative luminance of a ``#RRGGBB`` colour."""
    h = hex_colour.lstrip("#")
    if len(h) != 6:
        raise ValueError(f"expected #RRGGBB, got {hex_colour!r}")
    r, g, b = (int(h[i : i + 2], 16) for i in (0, 2, 4))
    return 0.2126 * _channel(r) + 0.7152 * _channel(g) + 0.0722 * _channel(b)


def contrast_ratio(fg: str, bg: str) -> float:
    a, b = relative_luminance(fg), relative_luminance(bg)
    hi, lo = max(a, b), min(a, b)
    return (hi + 0.05) / (lo + 0.05)
