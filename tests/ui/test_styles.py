import re

import pytest
from PyQt6.QtGui import QColor

from ui import motion, styles
from ui.styles import Typography, Dimensions
from ui.theme_manager import ThemeManager


def contrast(a, b):
    def luminance(color):
        parts = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in QColor(color).getRgbF()[:3]]
        return 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2]

    lighter, darker = sorted((luminance(a), luminance(b)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


def public_attrs(cls):
    return {k: v for k, v in vars(cls).items() if not k.startswith('_')}


def test_font_sizes_are_pixel_values():
    for name, value in public_attrs(Typography).items():
        if name.startswith('SIZE_'):
            assert re.fullmatch(r'\d+px', value), name


def test_font_weights_are_valid_css_weights():
    for name, value in public_attrs(Typography).items():
        if name.startswith('WEIGHT_'):
            assert 100 <= int(value) <= 900 and int(value) % 100 == 0


def test_font_weights_are_ordered():
    t = Typography
    assert int(t.WEIGHT_REGULAR) < int(t.WEIGHT_SEMIBOLD)


def test_font_families_are_non_empty_strings():
    assert Typography.FONT_FAMILY_MAIN
    assert "sans-serif" in Typography.FONT_FAMILY_UI


def test_dimensions_are_pixel_values_and_ordered():
    d = Dimensions
    for name, value in public_attrs(d).items():
        assert re.fullmatch(r'\d+px', value), name
    assert int(d.RADIUS_SMALL[:-2]) < int(d.RADIUS_MEDIUM[:-2]) < int(d.RADIUS_XLARGE[:-2])
    assert int(d.PADDING_SMALL[:-2]) < int(d.PADDING_MEDIUM[:-2]) < int(d.PADDING_LARGE[:-2])


def test_font_sizes_can_be_embedded_in_stylesheet(qtbot):
    from PyQt6.QtWidgets import QLabel

    label = QLabel("x")
    qtbot.addWidget(label)
    label.setStyleSheet(f"font-size: {Typography.SIZE_BODY}; border-radius: {Dimensions.RADIUS_MEDIUM};")
    assert label.grab().width() > 0


@pytest.mark.parametrize("theme", [ThemeManager.DARK_COLORS, ThemeManager.LIGHT_COLORS])
def test_quiet_text_stays_readable(theme):
    """4.5:1 against the window, the panels and the fields it is written on."""
    for background in ('window', 'base', 'alternate_base'):
        assert contrast(styles.secondary(theme), theme[background]) >= 4.5, background


@pytest.mark.parametrize("theme", [ThemeManager.DARK_COLORS, ThemeManager.LIGHT_COLORS])
def test_shared_stylesheets_have_no_leftovers(theme):
    for sheet in (
        styles.button_stylesheet(theme),
        styles.field_stylesheet(theme),
        styles.page_stylesheet(theme),
        styles.menu_stylesheet(theme),
        styles.scroll_bar_stylesheet(theme),
    ):
        assert sheet.count('{') == sheet.count('}') > 0
        assert 'None' not in sheet and 'uppercase' not in sheet


def test_reduced_motion_reaches_everything(monkeypatch):
    names = ('TOUCH', 'CHANGE', 'OPEN', 'SWEEP', 'GLOW', 'decorate')
    for name in names:  # monkeypatch puts them back afterwards
        monkeypatch.setattr(motion, name, getattr(motion, name))
    motion.reduce()
    assert [getattr(motion, name) for name in names] == [1, 1, 1, 1, 1, False]
