"""What the old dashboard needed to work with the rest of today's app."""

import re
import time
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from PyQt6.QtCore import QPoint, QRect, QTimeLine
from PyQt6.QtGui import QColor, QPalette, QPixmap
from PyQt6.QtWidgets import QLabel, QPushButton

from core.localization_manager import init_localization
from ui import motion
from ui.button_edit_widget import ButtonEditWidget
from ui.dashboard import Dashboard
from ui.icons import get_icon
from ui.notifications import notify_new_design
from ui.settings_widget import SettingsWidget
from ui.theme_manager import ThemeManager
from ui.tray_manager import TraySignals
from ui.widgets.dashboard_button import DashboardButton, _weather_huge_text
from ui.widgets.notification_pill import Notice, PillStyle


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


def test_settings_keep_offering_the_new_design_until_one_is_chosen(qtbot, dash):
    settings = SettingsWidget({'appearance': {}}, dash.theme_manager)
    qtbot.addWidget(settings)
    settings.save_settings()  # something else was changed
    assert 'design' not in settings.config['appearance']
    settings.config['appearance']['design'] = 'new'  # chosen, and then back
    settings.design_combo.setCurrentIndex(1)
    settings.save_settings()
    assert settings.config['appearance']['design'] == 'classic'


@pytest.fixture
def offer(dash, qtbot):
    """The offer of the new design, on screen; answers has what the user said."""
    dash.config = {'appearance': {}}
    dash.answers = []

    def show(dash=dash, room=True):
        dash.notice_center.drawer.room_for = lambda h: room
        dash.notice_center.dashboard_shown()
        notify_new_design(dash, lambda: dash.answers.append('yes'), lambda: dash.answers.append('no'))
        pill = dash.notice_center.pill
        qtbot.waitUntil(lambda: pill.isVisible() and pill.get_reveal() == 1.0, timeout=5000)
        return pill

    return show


def test_the_offer_keeps_the_window_open_until_it_is_answered(dash, offer, monkeypatch):
    closed = []
    monkeypatch.setattr(dash, 'close_animated', lambda: closed.append(1))
    monkeypatch.setattr(dash, 'isActiveWindow', lambda: False)
    pill = offer()
    dash._ignore_focus_loss = False
    dash._check_hide()
    assert not closed and not dash.answers
    pill.cancel_button.click()
    dash._check_hide()
    assert closed and dash.answers == ['no']


def test_the_offer_is_not_pushed_out_by_other_notices(dash, offer):
    offer()
    center = dash.notice_center
    center.dashboard_hidden()
    for i in range(3 * center.MAX_QUEUE):
        dash.notify(Notice(f"now {i}", urgent=True))
        dash.notify(Notice(f"later {i}", confirm_text="Yes"))
    assert not dash.answers and [n.key for n in center.queued].count('design') == 1
    assert len(center.queued) == center.MAX_QUEUE


@pytest.mark.parametrize("rows", [1, 2, 4])
def test_the_buttons_of_the_offer_are_in_the_window_without_room_to_grow(offer, qtbot, rows):
    small = Dashboard({'appearance': {}}, ThemeManager(), None, "1.0", rows=rows, cols=4)
    qtbot.addWidget(small)
    small.show()
    pill = offer(small, room=False)
    for button in (pill.cancel_button, pill.confirm_button):
        assert small.rect().contains(QRect(button.mapTo(small, QPoint(0, 0)), button.size()))


def test_the_offer_moves_once_and_not_without_animations(dash, offer, monkeypatch, qtbot):
    dash.notice_center.pill._show_time.setDuration(200)
    pill = offer()
    qtbot.waitUntil(lambda: pill._show_time.currentValue() == 1.0, timeout=3000)
    assert pill._show_time.state() == QTimeLine.State.NotRunning
    monkeypatch.setattr(motion, 'decorate', False)
    pill.apply(pill.notice, PillStyle())
    pill.start_countdown()
    assert pill._show_time.currentValue() == 1.0 and pill._show_time.state() == QTimeLine.State.NotRunning


def test_a_calendar_is_an_icon_and_a_name(qtbot):
    b = DashboardButton(0, {'type': 'calendar', 'entity_id': 'calendar.x', 'label': 'Family'})
    qtbot.addWidget(b)
    b.apply_ha_state({'state': 'on', 'attributes': {}})  # as it also is during events of whole days
    assert b.value_label.text() == get_icon('calendar-blank') and b._state == 'off'
    assert b.name_label.text().lower() == 'family' and not b.grab().isNull()


@pytest.mark.parametrize(
    "kind,state",
    [('timer', 'active'), ('select', 'eco'), ('person', 'home'), ('humidifier', 'on'), ('water_heater', 'eco')],
)
def test_tiles_of_the_new_design_are_an_icon_and_a_name(qtbot, kind, state):
    b = DashboardButton(0, {'type': kind, 'entity_id': f'{kind}.x', 'label': 'Thing'})
    qtbot.addWidget(b)
    b.apply_ha_state({'state': state, 'attributes': {}})
    assert b.value_label.text() and b.name_label.text().lower() == 'thing' and not b.grab().isNull()


def test_everything_the_app_uses_is_there(dash):
    """main.py is shared, so something new in the dashboard, its settings or the tray must also be in Classic."""
    dash._init_settings_widget({'appearance': {}})
    only_new = {'set_history', 'calendar_events_requested', 'set_events'}  # for tiles that Classic doesn't have
    source = (Path(__file__).resolve().parents[2] / 'main.py').read_text(encoding='utf-8')
    for pattern, target in (
        (r'(?:self\.dashboard|\bdash)\.(\w+)', dash),
        (r'\bsw\.(\w+)', dash.settings_widget),
        (r'\.overlay_manager\.(\w+)', dash.overlay_manager),
        (r'\.assist_overlay\.(\w+)', dash.assist_overlay),
        (r'tray_manager\.signals\.(\w+)', TraySignals()),
    ):
        used = set(re.findall(pattern, source)) - only_new
        assert not [name for name in used if not hasattr(target, name)], pattern


@pytest.mark.parametrize(
    "attrs,wind",
    [
        ({'wind_speed': 36}, '10.0 m/s'),
        ({'wind_speed': 36, 'wind_speed_unit': 'km/h'}, '10.0 m/s'),
        ({'wind_speed': 4.2, 'wind_speed_unit': 'm/s'}, '4.2 m/s'),
        ({'wind_speed': 12, 'wind_speed_unit': 'mph'}, '12 mph'),
        ({}, '-- m/s'),
    ],
)
def test_wind_is_shown_in_the_unit_it_was_sent_in(qapp, attrs, wind):
    init_localization('en')
    assert f' {wind}<' in _weather_huge_text('', '17°C', attrs)[0]


@pytest.mark.skipif(not hasattr(time, 'tzset'), reason="the time zone can't be set on Windows")
def test_forecast_day_is_the_local_one(dash, monkeypatch):
    monkeypatch.setenv('TZ', 'Asia/Tokyo')
    time.tzset()
    try:
        painter = MagicMock()
        day = {'datetime': '2035-01-01T15:00:00+00:00', 'condition': 'sunny', 'temperature': 5}  # Tuesday 00:00 there
        dash.overlay_manager.weather_overlay._draw_forecast_day(painter, day, 0, 0, 60, 255, '°C')
        assert painter.drawText.call_args_list[0].args[-1] == 'TUE'
    finally:
        monkeypatch.undo()
        time.tzset()


def test_a_temperature_set_just_before_closing_is_sent(dash):
    manager, sent = dash.overlay_manager, []
    manager.service_request.connect(sent.append)
    manager._active_climate_entity = 'climate.c'
    manager.on_climate_value_changed(21.5)
    manager.on_climate_finished()
    assert [call['service_data'] for call in sent] == [{'temperature': 21.5}]


def test_a_notice_leaves_the_open_card_alone(dash, qtbot):
    b, rect = tile(dash, 'weather.home')
    dash.overlay_manager.start_weather(b.slot, rect, b.config, [])
    card = dash.overlay_manager.weather_overlay
    dash._is_top_anchored = lambda: True  # the other way round, a notice floats while a card is open
    drawer = dash.notice_center.drawer
    drawer.room_for = lambda h: True
    dash.notify(Notice("Saved", duration_ms=0))
    qtbot.waitUntil(lambda: drawer.height > 0 and not drawer.moving, timeout=3000)
    assert card.isVisible() and not card._is_closing


def test_thermostat_with_two_targets_shows_and_sends_both(dash):
    manager, sent = dash.overlay_manager, []
    manager.service_request.connect(sent.append)
    b, rect = tile(dash, 'weather.home')  # any tile will do as the place to open from
    attrs = {
        'temperature': None,
        'target_temp_low': 19,
        'target_temp_high': 23.5,
        'max_temp': 24,
        'temperature_unit': '°C',
    }
    manager._entity_states['climate.c'] = {'state': 'heat_cool', 'attributes': attrs}
    manager.start_climate(b.slot, rect, {'entity_id': 'climate.c'})
    card = manager.climate_overlay
    assert (card._value, card.spread) == (19, 4.5)
    for _ in range(3):  # the highest stops at the highest that can be set
        card.adjust_temp(0.5)
    manager.process_pending_climate()
    assert [call['service_data'] for call in sent] == [{'target_temp_low': 19.5, 'target_temp_high': 24}]

    manager.update_entity_state('climate.c', {'state': 'off', 'attributes': {}})
    assert (card._value, card.spread) == (19.5, 4.5)
    heat = {'temperature': 21, 'temperature_unit': '°C'}
    manager.update_entity_state('climate.c', {'state': 'heat', 'attributes': heat})
    card.adjust_temp(0.5)
    manager.process_pending_climate()
    assert sent[-1]['service_data'] == {'temperature': 21.5}


def test_a_new_tile_has_nothing_from_the_one_edited_last(qtbot):
    left = {
        'type': 'widget',
        'entity_id': 'sensor.power',
        'label': 'Power',
        'icon': 'flash',
        'color': '#EA4335',
        'display_style': 'gauge',
        'sensor_max': 3000,
        'precision': 3,
        'entry_animation': False,
        'custom_shortcut': {'enabled': True, 'value': '<ctrl>+p'},
    }
    entities = [{'entity_id': 'sensor.power', 'attributes': {}}]
    fresh, used = ButtonEditWidget(entities, {}), ButtonEditWidget(entities, left)
    qtbot.addWidget(fresh)
    qtbot.addWidget(used)
    used.config = {}
    used.load_config()
    assert used.get_content_height() == fresh.get_content_height()

    def filled_in(form):
        return (
            form.selected_color,
            form.shortcut_display.text(),
            [w.text() for w in (form.label_input, form.icon_input)],
            [
                w.currentText()
                for w in (form.type_combo, form.entity_combo, form.service_combo, form.display_style_combo)
            ],
            [w.value() for w in (form.precision_spin, form.sensor_min_spin, form.sensor_max_spin)],
            [w.isChecked() for w in (form.entry_animation_toggle, form.custom_shortcut_check)],
        )

    assert filled_in(used) == filled_in(fresh)


def test_a_slow_light_gets_the_latest_value_after_its_answer(dash):
    om, sent = dash.overlay_manager, []
    om.service_request.connect(sent.append)
    om._active_dimmer_entity, om._active_dimmer_type = 'light.a', 'switch'
    for value in (10, 20, 30):
        om.on_dimmer_value_changed(value)
        om.process_pending_dimmer()
    assert [c['service_data']['brightness_pct'] for c in sent] == [10]
    sent[0]['when_done']()
    om.process_pending_dimmer()
    om.on_dimmer_value_changed(40)
    om.process_pending_dimmer()
    om.on_dimmer_finished()  # let go while it waits
    assert [c['service_data']['brightness_pct'] for c in sent] == [10, 30, 40]


def test_speaker_with_a_cover_is_not_drawn_again_and_again(qtbot, monkeypatch):
    b = DashboardButton(0, {'type': 'media_player', 'entity_id': 'media_player.a', 'span_x': 2, 'span_y': 2})
    qtbot.addWidget(b)
    drawn = []
    monkeypatch.setattr(b, 'update', lambda *rect: drawn.append(rect))
    b._tick_animated_bg()
    assert drawn
    b.set_album_art(QPixmap(8, 8))
    drawn.clear()
    b._tick_animated_bg()
    assert not drawn
