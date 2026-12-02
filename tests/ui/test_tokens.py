"""The design tokens meet WCAG AA in both themes and stay inside the design rules."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from focus_tracker.ui.theme import build_stylesheet, style_pairs
from focus_tracker.ui.tokens import (
    PALETTES,
    RADII,
    REQUIRED_RATIO,
    SPACE,
    ThemeName,
    colour_pairs,
    contrast_ratio,
)

UI_DIR = Path(__file__).resolve().parents[2] / "src" / "focus_tracker" / "ui"


@pytest.mark.parametrize("theme", list(ThemeName))
def test_every_foreground_background_pair_meets_wcag_aa(theme: ThemeName) -> None:
    failures = [
        f"{name}: {contrast_ratio(fg, bg):.2f} < {REQUIRED_RATIO[use]}"
        for name, fg, bg, use in [*colour_pairs(PALETTES[theme]), *style_pairs(PALETTES[theme])]
        if contrast_ratio(fg, bg) < REQUIRED_RATIO[use]
    ]
    assert failures == []


@pytest.mark.parametrize("theme", list(ThemeName))
def test_checked_pairs_come_from_the_rules_that_are_rendered(theme: ThemeName) -> None:
    palette = PALETTES[theme]
    qss = build_stylesheet(palette)
    selectors = {name.removesuffix(" border") for name, *_ in style_pairs(palette)}
    assert selectors
    assert all(selector in qss for selector in selectors)


def test_contrast_ratio_matches_the_wcag_reference_values() -> None:
    assert contrast_ratio("#000000", "#FFFFFF") == pytest.approx(21.0)
    assert contrast_ratio("#777777", "#777777") == pytest.approx(1.0)


def test_spacing_and_radii_sit_on_a_four_pixel_grid() -> None:
    sizes = [SPACE.xs, SPACE.sm, SPACE.md, SPACE.lg, SPACE.xl, RADII.sm, RADII.md]
    assert all(size % 4 == 0 for size in sizes)


@pytest.mark.parametrize("theme", list(ThemeName))
def test_the_stylesheet_uses_only_token_colours_and_no_gradients(theme: ThemeName) -> None:
    palette = PALETTES[theme]
    qss = build_stylesheet(palette)
    allowed = {str(getattr(palette, f)).upper() for f in palette.__slots__}
    used = {c.upper() for c in re.findall(r"#[0-9A-Fa-f]{6}", qss)}
    assert used <= allowed
    assert "gradient" not in qss.lower()


def test_no_ui_module_hardcodes_a_colour_outside_tokens() -> None:
    offenders = [
        p.name
        for p in UI_DIR.rglob("*.py")
        if p.name != "tokens.py" and re.search(r"#[0-9A-Fa-f]{6}\b", p.read_text("utf-8"))
    ]
    assert offenders == []
