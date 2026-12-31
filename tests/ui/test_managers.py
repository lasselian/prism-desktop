import copy
from datetime import datetime, timedelta, timezone

import pytest
from PyQt6.QtCore import QEvent, QPoint, QRect, Qt
from PyQt6.QtGui import QColor, QKeyEvent, QPixmap

from ui.dashboard import Dashboard
from ui.managers.grid_manager import GridManager, VirtualButton
from ui.managers import overlay_manager as om_mod
from ui.theme_manager import ThemeManager
from ui import motion

CFGS = [
    {'type': 'switch', 'entity_id': 'light.a', 'label': 'A', 'row': 0, 'col': 0},
    {'type': 'climate', 'entity_id': 'climate.c', 'label': 'C', 'row': 0, 'col': 1},
    {'type': 'curtain', 'entity_id': 'cover.k', 'label': 'K', 'row': 0, 'col': 2},
    {'type': 'alarm_control_panel', 'entity_id': 'alarm_control_panel.h', 'label': 'H', 'row': 1, 'col': 0},
]


@pytest.fixture(autouse=True)
def fast_overlays(monkeypatch):
    for name in ('OPEN', 'CHANGE', 'TOUCH'):
        monkeypatch.setattr(motion, name, 20)


@pytest.fixture
def dash(qtbot):
    d = Dashboard({'appearance': {}}, ThemeManager(), None, "1.0", rows=2, cols=4)
    qtbot.addWidget(d)
    d.set_buttons(copy.deepcopy(CFGS), {'pages': 1})
    d.show()
    return d


@pytest.fixture
def om(dash):
    return dash.overlay_manager


@pytest.fixture
def emitted(om):
    calls = []
    om.service_request.connect(calls.append)
    return calls


def btn(dash, entity):
    return next(b for b in dash.buttons if b.config.get('entity_id') == entity)


def rect_of(dash, entity):
    b = btn(dash, entity)
    return QRect(b.mapToGlobal(QPoint(0, 0)), b.size())


def test_virtual_button_copies_spans():
    v = VirtualButton({'span_x': 3, 'span_y': 2, 'entity_id': 'x'})
    assert (v.span_x, v.span_y) == (3, 2) and v.config['entity_id'] == 'x'
    d = VirtualButton({})
    assert (d.span_x, d.span_y) == (1, 1)


def test_grid_manager_tracks_cols(dash):
    gm = dash.grid_manager
    assert isinstance(gm, GridManager) and gm.layout_engine.cols == 4
    gm.update_cols(6)
    assert gm.layout_engine.cols == 6


def test_set_buttons_filters_by_page_and_applies_appearance(dash):
    configs = copy.deepcopy(CFGS) + [{'type': 'switch', 'entity_id': 'light.p2', 'row': 0, 'col': 3, 'page': 1}]
    dash.grid_manager.set_buttons(
        configs,
        {
            'border_effect': 'Aurora Borealis',
            'show_dimming': True,
            'button_style': 'Flat',
            'temperature_unit': 'fahrenheit',
            'refresh_indicators': True,
        },
    )
    assert dash._border_effect == 'Aurora Borealis' and dash._show_dimming is True
    assert dash._temperature_unit == 'fahrenheit'
    assert len(dash._button_configs) == 4
    assert dash._all_button_configs is configs
    b = btn(dash, 'light.a')
    assert b.button_style == 'Flat' and b.refresh_indicators_enabled is True
    assert b.temperature_unit_preference == 'fahrenheit'


def test_set_buttons_reuses_state_when_entity_unchanged(dash):
    b = btn(dash, 'light.a')
    b.set_state('on')
    dash.grid_manager.set_buttons(copy.deepcopy(CFGS))
    assert btn(dash, 'light.a')._state == 'on'


def test_set_buttons_resets_button_when_entity_changes(dash):
    dash.update_entity_state('light.a', {'state': 'on', 'attributes': {}})
    changed = copy.deepcopy(CFGS)
    changed[0]['entity_id'] = 'light.z'
    dash.grid_manager.set_buttons(changed)
    assert btn(dash, 'light.z')._state == 'off'


@pytest.fixture
def restyled(monkeypatch):
    """The entity of every tile that gets a new stylesheet: the slow part of a rebuild."""
    from ui.widgets.dashboard_button import DashboardButton

    seen, real = [], DashboardButton.setStyleSheet

    def spy(button, sheet):
        seen.append(button.config.get('entity_id'))
        real(button, sheet)

    monkeypatch.setattr(DashboardButton, 'setStyleSheet', spy)
    return seen


def test_rebuilding_an_unchanged_grid_restyles_nothing(dash, restyled):
    dash.grid_manager.set_buttons(copy.deepcopy(CFGS))
    assert restyled == []


def test_a_new_tile_is_styled_once(dash, restyled):
    dash.update_entity_state('light.new', {'state': 'on', 'attributes': {'brightness': 90}})
    dash.grid_manager.set_buttons([*copy.deepcopy(CFGS), {**CFGS[0], 'entity_id': 'light.new', 'row': 1, 'col': 3}])
    assert restyled == ['light.new'] and btn(dash, 'light.new')._state == 'on'


def test_editing_a_tile_leaves_the_others_alone(dash):
    before = {b.config['entity_id']: b for b in dash.buttons if b.config}
    # As the editor saves it: taken out, and added again at the end.
    dash.grid_manager.set_buttons([*copy.deepcopy(CFGS[1:]), {**CFGS[0], 'label': 'New name'}])
    assert {b.config['entity_id']: b for b in dash.buttons if b.config} == before
    assert before['light.a'].name_label.text() == 'New name'
    # Empty tiles stay last: those are the ones a shrinking grid takes away.
    assert [bool(b.config) for b in dash.buttons] == [True] * 4 + [False] * 4


def test_tiles_of_the_same_entity_each_get_a_button(dash):
    twins = [{**CFGS[0], 'label': f'Twin {col}', 'col': col} for col in range(3)]
    dash.grid_manager.set_buttons(twins)
    assert [(b.slot, b.name_label.text()) for b in dash.buttons if b.config] == [
        (0, 'Twin 0'),
        (1, 'Twin 1'),
        (2, 'Twin 2'),
    ]


def test_another_type_for_the_same_entity_starts_afresh(dash):
    dash.update_entity_state('light.a', {'state': 'on', 'attributes': {}})
    dash.grid_manager.set_buttons([{**CFGS[0], 'type': 'widget'}])
    assert btn(dash, 'light.a')._value == 'on' and btn(dash, 'light.a')._state == 'off'


def test_an_automation_that_only_gets_triggered_loses_its_colour(dash):
    automation = {'type': 'automation', 'entity_id': 'automation.x', 'row': 0, 'col': 0, 'action': 'toggle'}
    dash.grid_manager.set_buttons([automation])
    dash.update_entity_state('automation.x', {'state': 'on', 'attributes': {}})
    coloured = btn(dash, 'automation.x').styleSheet()
    dash.grid_manager.set_buttons([{**automation, 'action': 'trigger'}])
    assert btn(dash, 'automation.x').styleSheet() != coloured


def test_a_rebuild_shows_whether_the_window_is_pinned(dash):
    pin = {'type': 'pin_window', 'row': 0, 'col': 0}
    dash.grid_manager.set_buttons([dict(pin)])
    dash.config['appearance']['pin_window'] = True
    dash.grid_manager.set_buttons([dict(pin)])
    assert next(b for b in dash.buttons if b.config)._state == 'on'


def test_icons_appear_when_their_list_arrives_late(dash, monkeypatch):
    from types import SimpleNamespace

    import main
    from ui.widgets import dashboard_button

    monkeypatch.setattr(dashboard_button, 'get_icon', lambda name: '?')
    dash.set_buttons([{**CFGS[0], 'icon': 'mdi:rocket'}], {'pages': 1})
    assert btn(dash, 'light.a').value_label.text() == '?'
    monkeypatch.setattr(dashboard_button, 'get_icon', lambda name: 'R')
    main.PrismDesktopApp._on_mdi_mapping_loaded(SimpleNamespace(dashboard=dash))
    assert btn(dash, 'light.a').value_label.text() == 'R'


def test_set_buttons_grows_button_pool_with_rows(dash):
    dash._rows = 3
    dash.grid_manager.set_buttons(copy.deepcopy(CFGS))
    assert len(dash.buttons) == 12


def test_oversized_config_becomes_virtual_and_forbidden(dash):
    cfg = [{'type': 'switch', 'entity_id': 'light.w', 'row': 0, 'col': 3, 'span_x': 3}]
    dash.grid_manager.set_buttons(cfg)
    assert len(dash._virtual_buttons) == 1
    assert [b.config.get('type') for b in dash.buttons if b.slot == 3] == ['forbidden']


def test_rebuild_assigns_slots_and_hides_unplaced(dash):
    dash.grid_manager.rebuild_grid(preview_mode=True, update_height=False)
    assert sorted(b.slot for b in dash.buttons if b.isVisibleTo(dash)) == list(range(8))
    assert btn(dash, 'climate.c').slot == 1


def test_rebuild_preview_does_not_write_positions(dash):
    b = btn(dash, 'light.a')
    b.config['row'] = 0
    b.config['col'] = 0
    dash.grid_manager.rebuild_grid(preview_mode=True, update_height=False)
    assert (b.config['row'], b.config['col']) == (0, 0)


def test_rebuild_height_animation_started_when_rows_change(dash):
    dash._rows = 3
    dash.grid_manager.rebuild_grid(update_height=True)
    assert dash.height_anim.endValue() > dash.height()


def test_overlay_manager_initial_state(om):
    assert om.any_overlay_open() is False


def test_emit_service_adds_skip_debounce_once(om, emitted):
    om._emit_service({"service": "x"})
    om._emit_service({"service": "y", "skip_debounce": False})
    assert emitted[0]["skip_debounce"] is True and emitted[1]["skip_debounce"] is False


def test_dimmer_open_shows_the_brightness_and_follows_it(dash, om, qtbot):
    dash.update_entity_state('light.a', {'state': 'on', 'attributes': {'brightness': 127}})
    om.start_dimmer(btn(dash, 'light.a').slot, rect_of(dash, 'light.a'), btn(dash, 'light.a').config)
    assert om.dimmer_overlay.isVisible() and om.any_overlay_open()
    assert om.dimmer_overlay._parts == {'level': 0.5}
    assert om._active_dimmer_entity == 'light.a'
    dash.update_entity_state('light.a', {'state': 'on', 'attributes': {'brightness': 255}})
    assert om.dimmer_overlay._parts == {'level': 1.0}


def test_speaker_card_follows_its_player_and_sends_what_is_pressed(qtbot, emitted, dash, om):
    entity = 'media_player.a'
    dash.set_buttons([{'type': 'media_player', 'entity_id': entity, 'row': 0, 'col': 0, 'span_x': 2, 'span_y': 2}])
    dash.update_entity_state(entity, {'state': 'playing', 'attributes': {'entity_picture': '/a', 'media_title': 'One'}})
    first, second = QPixmap(8, 8), QPixmap(8, 8)
    dash.update_media_art(entity, first)
    btn(dash, entity)._on_long_press()
    o = om.speaker_overlay
    assert o.isVisible() and o._cover is first and o._states() == ('One',)
    dash.update_media_art(entity, second)
    dash.update_media_art('media_player.b', first)
    assert o._cover is second
    dash.update_entity_state(entity, {'state': 'paused', 'attributes': {'media_title': 'Two'}})
    assert o._states() == ('Two',)
    o.command_requested.emit('volume_set', {'volume_level': 0.2})
    assert emitted[0]['service'] == 'media_player.volume_set' and emitted[0]['entity_id'] == entity
    assert emitted[0]['service_data'] == {'volume_level': 0.2}
    with qtbot.waitSignal(o.finished):
        o.close_morph()
    assert om._active_speaker_entity is None and btn(dash, entity)._morph_eff.get_opacity() == 1.0
    o.command_requested.emit('media_play', {})
    assert len(emitted) == 1  # no card is open


def test_dimmer_ignores_missing_config_or_entity(dash, om):
    om.start_dimmer(0, QRect(0, 0, 10, 10), {})
    om.start_dimmer(0, QRect(0, 0, 10, 10), {'type': 'switch'})
    assert not om.dimmer_overlay.isVisible()


@pytest.mark.parametrize(
    "kind,name,value,service,data",
    [
        ('switch', 'level', 40, 'light.turn_on', {'brightness_pct': 40}),
        ('switch', 'warmth', 2700, 'light.turn_on', {'color_temp_kelvin': 2700}),
        ('switch', 'hue', [120, 100], 'light.turn_on', {'hs_color': [120, 100]}),
        ('curtain', 'level', 30, 'cover.set_cover_position', {'position': 30}),
        ('fan', 'level', 66, 'fan.set_percentage', {'percentage': 66}),
    ],
)
def test_only_lights_follow_the_slider_while_it_moves(om, emitted, kind, name, value, service, data):
    om._active_dimmer_entity, om._active_dimmer_type = 'any.thing', kind
    om.dimmer_overlay.sliding = name
    om.on_dimmer_value_changed(name, value)
    om.process_pending_dimmer()
    assert len(emitted) == (kind == 'switch')
    om.dimmer_overlay.sliding = ''  # let go
    om.process_pending_dimmer()
    om.process_pending_dimmer()
    assert [(c['service'], c['entity_id'], c['service_data']) for c in emitted] == [(service, 'any.thing', data)]


@pytest.mark.parametrize("kind", ['switch', 'curtain'])
def test_slider_closed_before_the_timer_ran_still_sends(om, emitted, kind):
    om._active_dimmer_entity, om._active_dimmer_type = 'any.thing', kind
    om.dimmer_overlay.sliding = 'level'
    om.on_dimmer_value_changed('level', 44)
    om.on_dimmer_finished()
    assert [list(c["service_data"].values()) for c in emitted] == [[44]]
    assert om._active_dimmer_entity is None
    om.on_dimmer_value_changed('level', 10)
    om.process_pending_dimmer()
    om.on_dimmer_power_changed(True)
    assert len(emitted) == 1  # no card is open


def test_a_slow_light_gets_the_latest_value_after_its_answer(om, emitted):
    om._active_dimmer_entity, om._active_dimmer_type = 'light.a', 'switch'
    om.dimmer_overlay.sliding = 'level'
    for value in (10, 20, 30, 40):
        om.on_dimmer_value_changed('level', value)
        om.process_pending_dimmer()
    assert [c['service_data'] for c in emitted] == [{'brightness_pct': 10}]
    emitted[0]['when_done']()
    om.process_pending_dimmer()
    assert emitted[-1]['service_data'] == {'brightness_pct': 40}
    om._sent_at -= 2  # it never answers
    om.on_dimmer_value_changed('level', 50)
    om.process_pending_dimmer()
    om.on_dimmer_value_changed('level', 60)
    om.on_dimmer_finished()  # closed while it waits
    assert [c['service_data']['brightness_pct'] for c in emitted] == [10, 40, 50, 60]


@pytest.mark.parametrize(
    "changes,data",
    [
        ([('level', 40), ('hue', [9, 100])], {'brightness_pct': 40, 'hs_color': [9, 100]}),
        ([('warmth', 3000), ('hue', [9, 100]), ('warmth', 4000)], {'color_temp_kelvin': 4000}),
        ([('level', 0), ('warmth', 3000)], {'color_temp_kelvin': 3000}),
        ([('warmth', 3000), ('level', 0)], {'color_temp_kelvin': 3000, 'brightness_pct': 0}),
    ],
)
def test_what_waited_is_sent_as_one_command(om, emitted, changes, data):
    om._active_dimmer_entity, om._active_dimmer_type = 'light.a', 'switch'
    for change in changes:
        om.on_dimmer_value_changed(*change)
    om.process_pending_dimmer()
    assert [c['service_data'] for c in emitted] == [data]


def test_power_button_switches_the_light_and_drops_what_was_waiting(om, emitted):
    om._active_dimmer_entity, om._active_dimmer_type = 'light.a', 'switch'
    om.on_dimmer_value_changed('level', 44)
    om.on_dimmer_power_changed(False)
    om.process_pending_dimmer()
    om.on_dimmer_power_changed(True)
    om._active_dimmer_entity = 'fan.a'
    om.on_dimmer_power_changed(True)
    assert [(c['service'], c['entity_id']) for c in emitted] == [
        ('light.turn_off', 'light.a'),
        ('light.turn_on', 'light.a'),
        ('fan.turn_on', 'fan.a'),
    ]


def test_climate_actions_require_active_entity(om, emitted):
    om.on_climate_mode_changed('heat')
    om.on_climate_fan_changed('low')
    om.on_climate_value_changed((21,))
    om.process_pending_climate()
    assert emitted == []


def test_climate_actions_emit_services(om, emitted):
    om._active_climate_entity = 'climate.c'
    om.on_climate_mode_changed('cool')
    om.on_climate_fan_changed('high')
    om.on_climate_value_changed((22.5,))
    om.process_pending_climate()
    services = {c["service"]: c["service_data"] for c in emitted}
    assert services["climate.set_hvac_mode"] == {"hvac_mode": "cool"}
    assert services["climate.set_fan_mode"] == {"fan_mode": "high"}
    assert services["climate.set_temperature"] == {"temperature": 22.5}


def test_climate_temperature_converted_to_source_unit(dash, om, emitted):
    dash.update_entity_state('climate.c', {'state': 'heat', 'attributes': {'temperature_unit': '°F'}})
    om.set_temperature_unit_preference('celsius')
    om._active_climate_entity = 'climate.c'
    om.on_climate_value_changed((20,))
    om.process_pending_climate()
    assert emitted[0]["service_data"] == {"temperature": pytest.approx(68)}
    om.on_climate_value_changed((20, 25))
    om.process_pending_climate()
    assert emitted[1]["service_data"] == {"target_temp_low": pytest.approx(68), "target_temp_high": pytest.approx(77)}


@pytest.mark.parametrize(
    "attrs,targets",
    [
        ({'temperature': 68}, (20,)),
        ({'temperature': None, 'target_temp_low': 68, 'target_temp_high': 77}, (20, 25)),
        ({'temperature': None}, ()),
        ({}, ()),
    ],
)
def test_climate_card_never_invents_a_target(dash, om, attrs, targets):
    om.set_temperature_unit_preference('celsius')
    state = {'state': 'heat', 'attributes': {'temperature_unit': '°F', **attrs}}
    dash.update_entity_state('climate.c', state)
    b = btn(dash, 'climate.c')
    om.start_climate(b.slot, rect_of(dash, 'climate.c'), b.config)
    assert om.climate_overlay._targets == pytest.approx(targets)


def test_climate_press_just_before_closing_is_sent(om, emitted):
    om._active_climate_entity = 'climate.c'
    om.on_climate_value_changed((21.5,))
    om.on_climate_finished()
    assert [c["service_data"] for c in emitted] == [{"temperature": 21.5}]
    om.process_pending_climate()
    assert len(emitted) == 1


def test_weather_card_opens_at_once_and_gets_the_forecast_later(dash, om):
    b = btn(dash, 'climate.c')
    om.start_weather(b.slot, rect_of(dash, 'climate.c'), {'entity_id': 'weather.home'}, None)
    assert om.weather_overlay.isVisible() and om.weather_overlay._forecasts is None
    dash.set_forecast('weather.other', [{'condition': 'rainy'}])
    assert om.weather_overlay._forecasts is None
    days = [{'condition': 'sunny'}]
    dash.set_forecast('weather.home', days)
    dash.set_forecast('weather.home', [])  # a failed request
    assert om.weather_overlay._forecasts == days and dash._forecasts['weather.home'] == days


def test_calendar_card_follows_its_calendar_only(dash, om, qtbot):
    b = btn(dash, 'climate.c')
    om.start_calendar(b.slot, rect_of(dash, 'climate.c'), {'entity_id': 'calendar.home'}, None)
    card = om.calendar_overlay
    assert card.isVisible() and card._events is None and card._text == 'Calendar'
    dash.set_events('calendar.other', [{'summary': 'x', 'start': '2026-12-28', 'end': '2026-12-29'}])
    assert card._events is None
    dash.set_events('calendar.home', [])
    dash.set_events('calendar.home', None)  # a failed request
    assert card._events == []
    with qtbot.waitSignal(card.finished, timeout=5000):
        card.close_morph()
    assert om._active_calendar_entity is None


@pytest.mark.parametrize("rows,row,top,tall", [(1, 0, 0, 1), (2, 0, 0, 2), (2, 1, 0, 2), (4, 0, 0, 3), (4, 3, 1, 3)])
def test_calendar_card_is_three_rows_tall_where_there_is_room(qtbot, rows, row, top, tall):
    d = Dashboard({'appearance': {}}, ThemeManager(), None, "1.0", rows=rows, cols=4)
    qtbot.addWidget(d)
    tiles = [{'entity_id': f'light.{r}', 'type': 'light', 'row': r, 'col': 3} for r in range(rows)]
    d.set_buttons([{'entity_id': 'calendar.x', 'type': 'calendar', 'row': row, 'col': 0}, *tiles], {'pages': 1})
    d.show()
    om = d.overlay_manager
    d._on_calendar_requested(btn(d, 'calendar.x').slot, rect_of(d, 'calendar.x'))
    first, last = (btn(d, f'light.{r}') for r in (top, top + tall - 1))
    card = om.calendar_overlay._target_geom
    assert card.top() == first.mapTo(d, QPoint(0, 0)).y()
    assert card.bottom() == last.mapTo(d, QPoint(0, last.height() - 1)).y()
    faded = {b.config['entity_id'] for b in om._overlay_state[om.calendar_overlay]['siblings'] if b.config}
    assert faded >= {f'light.{r}' for r in range(top, top + tall)}
    om.close_all_overlays()


def test_climate_open_and_close_cycle(dash, om, qtbot):
    b = btn(dash, 'climate.c')
    om.start_climate(b.slot, rect_of(dash, 'climate.c'), b.config)
    assert om.climate_overlay.isVisible() and om._active_climate_entity == 'climate.c'
    with qtbot.waitSignal(om.climate_overlay.finished, timeout=5000):
        om.close_all_overlays_animated()
    assert om._active_climate_entity is None
    assert om.any_overlay_open() is False


def test_second_open_while_open_is_queued_then_run(dash, om, qtbot):
    a, c = btn(dash, 'light.a'), btn(dash, 'climate.c')
    om.start_dimmer(a.slot, rect_of(dash, 'light.a'), a.config)
    qtbot.waitUntil(lambda: om.dimmer_overlay.get_content_opacity() >= 1.0, timeout=5000)
    om.start_climate(c.slot, rect_of(dash, 'climate.c'), c.config)
    assert om._pending_open_action is not None
    qtbot.waitUntil(lambda: om.climate_overlay.isVisible(), timeout=5000)
    assert om._pending_open_action is None


def test_same_button_tap_toggles_overlay_off(dash, om, qtbot):
    a = btn(dash, 'light.a')
    om.start_dimmer(a.slot, rect_of(dash, 'light.a'), a.config)
    qtbot.waitUntil(lambda: om.dimmer_overlay.get_content_opacity() >= 1.0, timeout=5000)
    with qtbot.waitSignal(om.dimmer_overlay.finished, timeout=5000):
        om.start_dimmer(a.slot, rect_of(dash, 'light.a'), a.config)
    assert om._pending_open_action is None


@pytest.mark.parametrize("row,rows_tall", [(0, 3), (0, 4), (2, 3), (3, 2)])
@pytest.mark.parametrize("kind,overlay", [('3d_printer', 'printer_overlay'), ('light', 'dimmer_overlay')])
def test_card_covers_all_of_a_tall_tile(qtbot, kind, overlay, row, rows_tall):
    """The tile is hidden while its card is open, so what the card doesn't cover is a hole."""
    tall = {'entity_id': 'x.tall', 'type': kind, 'row': row, 'col': 0, 'span_x': 2, 'span_y': rows_tall}
    small = [{'entity_id': f'light.{r}', 'type': 'light', 'row': r, 'col': 3} for r in range(5)]
    d = Dashboard({'appearance': {}}, ThemeManager(), None, "1.0", rows=5, cols=4)
    qtbot.addWidget(d)
    d.set_buttons([tall, *small], {'pages': 1})
    d.show()
    tile, om = btn(d, 'x.tall'), d.overlay_manager
    start = om.start_printer if kind == '3d_printer' else om.start_dimmer
    start(tile.slot, rect_of(d, 'x.tall'), tile.config)
    card = getattr(om, overlay)
    hidden = QRect(tile.mapTo(d, QPoint(0, 0)), tile.size())
    assert card._target_geom.contains(hidden)
    beside = {f'light.{r}' for r in range(row, row + rows_tall)}
    assert {b.config['entity_id'] for b in om._overlay_state[card]['siblings'] if b.config} >= beside
    om.close_all_overlays()
    assert not om._overlay_state[card]["siblings"] and tile._morph_eff.get_opacity() == 1.0


def test_close_all_overlays_is_instant(dash, om):
    a = btn(dash, 'light.a')
    om.start_dimmer(a.slot, rect_of(dash, 'light.a'), a.config)
    om.close_all_overlays()
    assert not om.any_overlay_open() and om._active_dimmer_entity is None


def test_parent_resize_closes_overlays(dash, om):
    from PyQt6.QtCore import QEvent
    from PyQt6.QtGui import QResizeEvent

    a = btn(dash, 'light.a')
    om.start_dimmer(a.slot, rect_of(dash, 'light.a'), a.config)
    assert om.eventFilter(dash, QResizeEvent(dash.size(), dash.size())) is False
    assert not om.any_overlay_open()
    assert om.eventFilter(om, QEvent(QEvent.Type.Resize)) is False


def test_printer_actions_use_configured_entities(om, emitted):
    om.on_printer_action('pause')
    om._active_printer_config = {'printer_pause_entity': 'button.pause', 'printer_stop_entity': 'button.stop'}
    for action in ('pause', 'resume', 'stop', 'other'):
        om.on_printer_action(action)
    assert [(c["service"], c["entity_id"]) for c in emitted] == [
        ("button.press", "button.pause"),
        ("button.press", "button.pause"),
        ("button.press", "button.stop"),
    ]
    om._active_printer_config = {}
    om.on_printer_action('stop')
    assert len(emitted) == 3


def test_alarm_action_builds_service_name_and_code(om, emitted):
    om.on_alarm_action('arm_home', '')
    assert emitted == []
    om._active_alarm_entity = 'alarm_control_panel.h'
    om.on_alarm_action('disarm', '1234')
    om.on_alarm_action('arm_away', '')
    assert emitted[0]["service"] == "alarm_control_panel.alarm_disarm"
    assert emitted[0]["service_data"] == {"code": "1234"}
    assert emitted[1]["service_data"] == {}


def test_alarm_overlay_opens_and_keypad_resizes(dash, om, qtbot):
    b = btn(dash, 'alarm_control_panel.h')
    om.start_alarm(b.slot, rect_of(dash, 'alarm_control_panel.h'), b.config)
    assert om.alarm_overlay.isVisible()
    qtbot.waitUntil(lambda: om.alarm_overlay.get_content_opacity() >= 1.0, timeout=5000)
    before = om._size_alarm_rect(b, QRect(0, 0, 300, 100), rows=2).height()
    after = om._size_alarm_rect(b, QRect(0, 0, 300, 100), rows=3).height()
    assert after >= before
    om.on_alarm_keypad_toggled(True)
    om.on_alarm_keypad_toggled(False)


def test_entity_updates_reach_visible_overlays_only(dash, om):
    state = {'state': 'cool', 'attributes': {'fan_mode': 'low'}}
    om.update_entity_state('climate.c', state)
    assert om.climate_overlay._current_hvac_mode == 'off'
    b = btn(dash, 'climate.c')
    om.start_climate(b.slot, rect_of(dash, 'climate.c'), b.config)
    om.update_entity_state('climate.c', state)
    assert om.climate_overlay._current_hvac_mode == 'cool'
    om.update_entity_state('climate.other', {'state': 'heat', 'attributes': {}})
    assert om.climate_overlay._current_hvac_mode == 'cool'


def test_border_effect_propagates_to_overlays(om):
    om.set_border_effect('Prism Shard')
    assert om._border_effect == 'Prism Shard'
    assert om.dimmer_overlay._border_effect == 'Prism Shard'


def test_fade_opacity_for_coverage_bounds():
    f = om_mod.OverlayManager._fade_opacity_for_coverage
    full = f(QRect(0, 0, 100, 100), QRect(10, 10, 20, 20))
    none = f(QRect(0, 0, 100, 100), QRect(500, 500, 20, 20))
    assert 0.0 <= full <= 1.0 and none == 1.0
    assert full < none


def press(widget, key, text=''):
    widget.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier, text))


@pytest.fixture
def alarm_keypad(dash, om, qtbot):
    b = btn(dash, 'alarm_control_panel.h')
    b.config['label'] = 'H'
    om.start_alarm(b.slot, rect_of(dash, 'alarm_control_panel.h'), b.config)
    card = om.alarm_overlay
    qtbot.waitUntil(lambda: card.get_content_opacity() >= 1.0, timeout=5000)
    card.configure_code(True, True)
    card._request_action('disarm')
    return card


def test_the_alarm_code_can_be_typed(dash, om, alarm_keypad):
    sent = []
    alarm_keypad.action_requested.connect(lambda action, code: sent.append((action, code)))
    # A tile with the same key as its shortcut must not fire while a code is typed
    clicked = []
    for b in dash.buttons:
        b.clicked.connect(clicked.append)
    dash.buttons[0].config['custom_shortcut'] = {'enabled': True, 'value': '1'}
    for digit in '129':
        press(dash, getattr(Qt.Key, f'Key_{digit}'), digit)
    press(dash, Qt.Key.Key_Backspace)
    press(dash, Qt.Key.Key_3, '3')
    press(dash, Qt.Key.Key_Return)
    assert sent == [('disarm', '123')] and clicked == []


def test_escape_goes_back_one_layer_at_a_time(dash, om, alarm_keypad, qtbot):
    closed = []
    dash.close_animated = lambda: closed.append(True)
    press(dash, Qt.Key.Key_1, '1')
    press(dash, Qt.Key.Key_Escape)
    assert alarm_keypad.isVisible() and not alarm_keypad._pending_action and alarm_keypad._entered_code == ''
    press(dash, Qt.Key.Key_Escape)
    qtbot.waitUntil(lambda: not alarm_keypad.isVisible(), timeout=5000)
    assert closed == []
    press(dash, Qt.Key.Key_Escape)
    assert closed == [True]


@pytest.fixture
def card(qtbot):
    """Opens the card of the only tile, and returns it with what it sent."""

    def _open(kind, state, attributes=None, rows=3):
        d = Dashboard({'appearance': {}}, ThemeManager(), None, "1.0", rows=rows, cols=4)
        qtbot.addWidget(d)
        lights = [{'entity_id': f'light.{r}', 'type': 'switch', 'row': r, 'col': 3} for r in range(rows)]
        d.set_buttons([{'entity_id': f'{kind}.x', 'type': kind, 'row': 0, 'col': 0}, *lights], {'pages': 1})
        d.show()
        d.update_entity_state(f'{kind}.x', {'state': state, 'attributes': attributes or {}})
        sent = []
        d.overlay_manager.service_request.connect(sent.append)
        tile = btn(d, f'{kind}.x')
        tile.card_requested.emit(tile.slot, rect_of(d, f'{kind}.x'))
        o = d.overlay_manager._active_card
        qtbot.waitUntil(lambda: o.get_content_opacity() >= 1.0, timeout=5000)
        o.grab()
        return d, o, sent

    return _open


def press_card(qtbot, o, rect):
    qtbot.mouseClick(o, Qt.MouseButton.LeftButton, pos=rect.center())
    o.grab()


def asked(sent):
    return [(call['service'], call['service_data']) for call in sent]


def test_timer_card_offers_what_the_timer_can_do_now(card, qtbot):
    d, o, sent = card('timer', 'idle', {'duration': '0:05:00'})
    assert [service for _, service in o._buttons] == ['start'] and not o._timer.isActive()
    press_card(qtbot, o, o._buttons[0][0])
    ends = (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat()
    d.update_entity_state('timer.x', {'state': 'active', 'attributes': {'duration': '0:05:00', 'finishes_at': ends}})
    o.grab()
    assert [service for _, service in o._buttons] == ['pause', 'cancel']
    assert o._timer.isActive() and btn(d, 'timer.x')._countdown_timer.isActive()
    press_card(qtbot, o, o._buttons[1][0])
    assert asked(sent) == [('timer.start', {}), ('timer.cancel', {})]
    d.overlay_manager.close_all_overlays()
    assert d.overlay_manager._active_card is None and not o._timer.isActive()
    d.hide()
    assert not btn(d, 'timer.x')._countdown_timer.isActive()


def test_dropdown_card_sends_the_option_as_it_is_called(card, qtbot):
    options = ['home', 'Movie night', 'guest_mode', 'd', 'e', 'f', 'g', 'h', 'i', 'j']
    d, o, sent = card('select', 'j', {'options': options})
    assert o._scroll == o._scroll_end > 0  # it opens at the one that is chosen
    rect, option = o._option_btns[-2]
    press_card(qtbot, o, rect)
    assert asked(sent) == [('select.select_option', {'option': option})] and o._chosen == option == 'i'
    d.update_entity_state('select.x', {'state': 'home', 'attributes': {'options': options}})
    assert o._chosen == 'home'


@pytest.mark.parametrize("rows,tall", [(1, 2), (2, 2), (4, 3)])
def test_dropdown_card_has_room_for_its_options(card, rows, tall):
    _, o, _ = card('select', 'a', {'options': list('abcdefgh')}, rows=rows)
    assert o._option_btns and o.height() == tall * 88 - 8


def test_humidifier_card_turns_it_on_before_it_sets_a_mode(card, qtbot):
    attributes = {'humidity': 50, 'current_humidity': 41, 'available_modes': ['auto', 'eco'], 'mode': None}
    d, o, sent = card('humidifier', 'off', attributes)
    press_card(qtbot, o, o._btn_plus_click)
    press_card(qtbot, o, o._btn_plus_click)
    assert sent == []  # a few quick presses are one change
    press_card(qtbot, o, next(rect for rect, mode in o._mode_btns if mode == 'eco'))
    assert asked(sent) == [('humidifier.set_humidity', {'humidity': 52}), ('humidifier.turn_on', {})]
    sent[-1]['when_done']()
    assert asked(sent)[2:] == [('humidifier.set_mode', {'mode': 'eco'})]


def test_water_heater_press_just_before_closing_is_sent(card, qtbot):
    attributes = {'temperature': 55, 'min_temp': 30, 'max_temp': 65, 'temperature_unit': '°C', 'supported_features': 1}
    d, o, sent = card('water_heater', 'unknown', attributes)
    assert o._mode_btns == []
    press_card(qtbot, o, o._btn_minus_click)
    d.overlay_manager.close_all_overlays()
    assert asked(sent) == [('water_heater.set_temperature', {'temperature': 54.5})]


def test_a_person_has_their_picture_where_the_icon_was(qtbot):
    d = Dashboard({'appearance': {}}, ThemeManager(), None, "1.0", rows=2, cols=4)
    qtbot.addWidget(d)
    d.set_buttons([{'entity_id': 'person.x', 'type': 'person', 'label': 'A', 'row': 0, 'col': 0}], {'pages': 1})
    tile, picture = btn(d, 'person.x'), QPixmap(40, 60)
    picture.fill(QColor('#ff0000'))
    d.update_entity_state('person.x', {'state': 'not_home', 'attributes': {'entity_picture': '/p'}})
    assert tile.state_label.text() == 'Away' and tile.value_label.text()
    d.update_media_art('person.x', picture)
    assert not tile.value_label.text()
    assert tile.grab().toImage().pixelColor(23, 22) == QColor('#ff0000')
    d.update_entity_state('person.x', {'state': 'home', 'attributes': {}})  # the picture was removed
    assert tile.state_label.text() == 'Home' and tile.value_label.text()
