"""What the old dashboard needed to work with the rest of today's app."""

import re
from pathlib import Path

import pytest
from PyQt6.QtCore import QPoint, QRect
from PyQt6.QtGui import QColor, QPalette
from PyQt6.QtWidgets import QLabel, QPushButton

from ui.dashboard import Dashboard
from ui.settings_widget import SettingsWidget
from ui.theme_manager import ThemeManager
from ui.tray_manager import TraySignals


@pytest.fixture
def dash(qtbot):
    d = Dashboard({'appearance': {}}, ThemeManager(), None, "1.0", rows=4, cols=4)
    qtbot.addWidget(d)
    d.set_buttons(
        [
            {'entity_id': 'sensor.p', 'type': '3d_printer', 'row': 0, 'col': 0, 'span_x': 2, 'span_y': 3},
            {'entity_id': 'weather.home', 'type': 'weather', 'row': 3, 'col': 0},
        ],
        {'pages': 1},
    )
    d.show()
    return d


def tile(dash, entity):
    b = next(b for b in dash.buttons if b.config and b.config.get('entity_id') == entity)
    return b, QRect(b.mapToGlobal(QPoint(0, 0)), b.size())


def test_the_old_files_are_used():
    assert Dashboard.__module__ == 'ui.classic.dashboard'
    assert SettingsWidget.__module__ == 'ui.classic.settings_widget'


def test_a_rebuild_only_restyles_new_tiles_and_only_once(dash, monkeypatch):
    from ui.widgets.dashboard_button import DashboardButton

    styled, real = [], DashboardButton.setStyleSheet
    monkeypatch.setattr(
        DashboardButton, 'setStyleSheet', lambda b, sheet: (styled.append(b.config.get('entity_id')), real(b, sheet))
    )
    dash.update_entity_state('light.new', {'state': 'on', 'attributes': {}})
    configs = [dict(b.config) for b in dash.buttons if b.config]
    dash.set_buttons([*configs, {'entity_id': 'light.new', 'type': 'switch', 'row': 0, 'col': 3}], {'pages': 1})
    assert styled == ['light.new']


def test_weather_card_waits_for_its_first_forecast(dash):
    asked = []
    dash.weather_forecast_requested.connect(asked.append)
    b, rect = tile(dash, 'weather.home')
    dash._on_weather_requested(b.slot, rect)
    assert asked == ['weather.home'] and not dash.overlay_manager.weather_overlay.isVisible()
    dash.set_forecast('weather.home', [])  # also when the forecast can't be had
    assert dash.overlay_manager.weather_overlay.isVisible()
    dash.overlay_manager.close_all_overlays()
    dash.set_forecast('weather.home', [])  # a later one opens nothing
    assert not dash.overlay_manager.weather_overlay.isVisible()


def test_weather_card_does_not_open_long_after_the_click(dash):
    b, rect = tile(dash, 'weather.home')
    dash._on_weather_requested(b.slot, rect)
    dash._waiting_weather = (*dash._waiting_weather[:4], dash._waiting_weather[4] - 60)
    dash.set_forecast('weather.home', [{'temperature': 1}])
    assert not dash.overlay_manager.weather_overlay.isVisible()


def test_card_covers_all_of_a_tall_tile(dash):
    b, rect = tile(dash, 'sensor.p')
    dash.overlay_manager.start_printer(b.slot, rect, b.config)
    assert dash.overlay_manager.printer_overlay._target_geom.contains(QRect(b.mapTo(dash, QPoint(0, 0)), b.size()))


def test_connect_screen_takes_the_place_of_the_grid(dash):
    dash.show_connect_screen(True)
    assert dash.connect_screen.isVisible() and not dash.grid_widget.isVisible()
    dash.show_connect_screen(False)
    assert dash.grid_widget.isVisible() and not dash.connect_screen.isVisible()


@pytest.mark.parametrize('theme', ['dark', 'light'])
def test_connect_screen_is_readable(dash, theme):
    dash.theme_manager.set_theme(theme)
    dash.show_connect_screen(True)
    page, colors = dash.connect_screen, dash.theme_manager.get_colors()
    hint = next(w for w in page.findChildren(QLabel) if w.isVisible() and w.text())
    assert hint.palette().color(QPalette.ColorRole.WindowText) == QColor(colors['text'])
    button = next(b for b in page.findChildren(QPushButton) if b.isVisible())
    assert button.grab().toImage().pixelColor(12, button.height() // 2).name() == colors['accent'].lower()


def test_settings_can_switch_to_the_new_design(qtbot, dash):
    settings = SettingsWidget({'appearance': {}}, dash.theme_manager)
    qtbot.addWidget(settings)
    assert settings.design_combo.currentIndex() == 1
    settings.design_combo.setCurrentIndex(0)
    settings.save_settings()
    assert settings.config['appearance']['design'] == 'new'


def test_everything_the_app_uses_is_there(dash):
    """main.py is shared, so something new in the dashboard, its settings or the tray must also be in Classic."""
    dash._init_settings_widget({'appearance': {}})
    source = (Path(__file__).resolve().parents[2] / 'main.py').read_text(encoding='utf-8')
    for pattern, target in (
        (r'(?:self\.dashboard|\bdash)\.(\w+)', dash),
        (r'\bsw\.(\w+)', dash.settings_widget),
        (r'\.overlay_manager\.(\w+)', dash.overlay_manager),
        (r'\.assist_overlay\.(\w+)', dash.assist_overlay),
        (r'tray_manager\.signals\.(\w+)', TraySignals()),
    ):
        used = set(re.findall(pattern, source))
        assert not [name for name in used if not hasattr(target, name)], pattern
