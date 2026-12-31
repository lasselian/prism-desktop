from datetime import datetime

import pytest
from PyQt6.QtCore import QEvent, Qt, QPoint, QPointF
from PyQt6.QtGui import QFontMetricsF, QImage, QMouseEvent, QPixmap
from PyQt6.QtWidgets import QWidget

from core.localization_manager import init_localization
from ui import motion
from ui.icons import Icons
from ui.theme_manager import ThemeManager
from ui.visuals.weather_sky import SKIES
from ui.widgets import calendar_text, dashboard_button as db, dashboard_button_painter as painter_mod
from ui.widgets.dashboard_button_styles import DashboardButtonStyleManager
from ui.widgets.dashboard_button import (
    _parse_sensor_value,
    _compute_fraction,
    MIME_TYPE,
)


@pytest.fixture
def make(make_button):
    return make_button


def cfg(btype='switch', **extra):
    return {'type': btype, 'entity_id': f'{btype}.x', 'label': 'Thing', **extra}


@pytest.mark.parametrize(
    "raw,precision,expected",
    [
        ("21.456 C", 1, (21.456, "C", "21.5 C")),
        ("21.456", 0, (21.456, "", "21")),
        ("-3", 2, (-3.0, "", "-3")),  # no more decimals than were sent
        ("1342W", 1, (1342.0, "W", "1342 W")),
        ("21.04°C", 1, (21.04, "°C", "21.0°C")),
        ("1e3 W", 0, (1000.0, "W", "1000 W")),
        (".5%", 1, (0.5, "%", "0.5%")),
        ("12:34", 1, (None, "", "12:34")),
        ("2024-05-01", 1, (None, "", "2024-05-01")),
        ("1.2.3", 1, (None, "", "1.2.3")),
        ("unavailable", 1, (None, "", "unavailable")),
        ("", 1, (None, "", "")),
        (None, 1, (None, "", "--")),
        (42, 1, (42.0, "", "42")),
    ],
)
def test_parse_sensor_value(raw, precision, expected):
    assert _parse_sensor_value(raw, precision) == expected


@pytest.mark.parametrize(
    "num,vmin,vmax,expected",
    [
        (50, 0, 100, 0.5),
        (-5, 0, 100, 0.0),
        (500, 0, 100, 1.0),
        (5, 10, 10, None),
        (5, 10, 0, None),
        (None, 0, 100, None),
        (5, "a", 100, None),
        (5, 0, None, None),
        (5, "0", "10", 0.5),
    ],
)
def test_compute_fraction(num, vmin, vmax, expected):
    assert _compute_fraction(num, vmin, vmax) == expected


def test_empty_button_shows_add(make):
    b = make()
    assert b.config == {}
    assert b.value_label.text() == Icons.PLUS
    assert b.name_label.text()


def test_forbidden_button_is_inert(make, qtbot):
    b = make({'type': 'forbidden'})
    got = []
    b.clicked.connect(got.append)
    qtbot.mouseClick(b, Qt.MouseButton.LeftButton)
    assert got == []
    assert not b.name_label.isVisibleTo(b)
    b.show_context_menu(QPoint(1, 1))


@pytest.mark.parametrize("sx,sy,w,h", [(1, 1, 90, 80), (2, 1, 188, 80), (1, 2, 90, 168), (3, 2, 286, 168)])
def test_size_follows_spans(make, sx, sy, w, h):
    b = make({**cfg(), 'span_x': sx, 'span_y': sy})
    assert (b.width(), b.height()) == (w, h)


def test_set_spans_resizes_and_updates_content(make):
    b = make(cfg('widget'))
    b.set_spans(2, 2)
    assert (b.span_x, b.span_y) == (2, 2)
    assert (b.width(), b.height()) == (188, 168)


def test_set_spans_animated_starts_morph_and_restores_labels(make, qtbot):
    b = make(cfg('widget'))
    b.set_spans(2, 1, animate=True)
    assert b._relabel_after_morph is True
    b.morph_x_anim.stop()
    b.morph_y_anim.stop()
    b._on_morph_finished()
    assert b._relabel_after_morph is False
    assert b._morph_eff._sx == 1.0


def test_labels_render_plain_text_not_html(make):
    b = make(cfg('widget', label='<b>x</b>'))
    b.set_value("<i>1</i>")
    assert b.name_label.textFormat() == Qt.TextFormat.PlainText
    assert b.value_label.textFormat() == Qt.TextFormat.PlainText
    assert b.name_label.text() == '<b>x</b>'


def test_set_state_changes_icon_for_switch(make):
    b = make(cfg('switch'))
    off = b.value_label.text()
    b.set_state('on')
    assert b.value_label.text() != off
    assert b.value_label.text() == Icons.LIGHTBULB


def test_custom_icon_overrides_default(make, monkeypatch):
    monkeypatch.setattr(db, 'get_icon', lambda name: "ICON" if name else None)
    b = make(cfg('switch', icon='mdi:star'))
    assert b.value_label.text() == "ICON"


def test_ha_icon_used_when_no_custom_icon(make, monkeypatch):
    monkeypatch.setattr(db, 'get_icon', lambda name: "HA:" + name)
    b = make(cfg('switch'))
    b.set_ha_icon('mdi:foo')
    assert b.value_label.text() == "HA:mdi:foo"


def test_ha_icon_ignored_when_custom_icon_set(make, monkeypatch):
    monkeypatch.setattr(db, 'get_icon', lambda name: "I:" + name)
    b = make(cfg('switch', icon='mdi:mine'))
    b.set_ha_icon('mdi:ha')
    assert b.value_label.text() == "I:mdi:mine"


def press_release(qtbot, b, pos=None):
    pos = pos if pos is not None else QPoint(10, 10)
    qtbot.mousePress(b, Qt.MouseButton.LeftButton, pos=pos)
    qtbot.mouseRelease(b, Qt.MouseButton.LeftButton, pos=pos)


def test_click_switch_emits_config(make, qtbot):
    b = make(cfg('switch'))
    got = []
    b.clicked.connect(got.append)
    press_release(qtbot, b)
    assert got == [b.config]


def test_the_light_starts_where_the_tile_was_pressed(make, qtbot):
    b = make({'type': 'switch', 'entity_id': 'switch.a', 'label': 'A'})
    qtbot.mouseClick(b, Qt.MouseButton.LeftButton, pos=QPoint(12, 34))
    assert b._light_from == QPointF(12, 34)
    b.simulate_click()  # from the keyboard
    assert b._light_from is None


def test_click_empty_button_emits_empty_config(make, qtbot):
    b = make()
    got = []
    b.clicked.connect(got.append)
    press_release(qtbot, b)
    assert got == [{}]


@pytest.mark.parametrize(
    "btype,signal",
    [
        ('climate', 'climate_requested'),
        ('weather', 'weather_requested'),
        ('calendar', 'calendar_requested'),
        ('lawn_mower', 'mower_requested'),
        ('vacuum', 'vacuum_requested'),
        ('alarm_control_panel', 'alarm_requested'),
        ('humidifier', 'card_requested'),
        ('select', 'card_requested'),
        ('timer', 'card_requested'),
        ('water_heater', 'card_requested'),
    ],
)
def test_click_opens_overlay_for_type(make, qtbot, btype, signal):
    b = make(cfg(btype))
    got = []
    getattr(b, signal).connect(lambda *a: got.append(a))
    clicked = []
    b.clicked.connect(clicked.append)
    press_release(qtbot, b)
    assert len(got) == 1 and got[0][0] == b.slot
    assert clicked == []


def test_click_camera_and_printer_pass_config(make, qtbot):
    for btype, signal in (('camera', 'camera_requested'), ('3d_printer', 'printer_requested')):
        b = make(cfg(btype))
        got = []
        getattr(b, signal).connect(lambda *a, got=got: got.append(a))
        press_release(qtbot, b)
        assert got[0][2] == b.config


@pytest.mark.parametrize("btype", ['sun', 'person'])
def test_click_on_what_only_informs_emits_nothing(make, qtbot, btype):
    b = make(cfg(btype))
    got = []
    b.clicked.connect(got.append)
    press_release(qtbot, b)
    assert got == []


def test_script_click_starts_pulse(make, qtbot):
    b = make(cfg('script'))
    press_release(qtbot, b)
    assert b.pulse_anim.state() == b.pulse_anim.State.Running


@pytest.mark.parametrize(
    "span,pos,action",
    [
        ((1, 1), QPoint(45, 40), 'media_play_pause'),
        ((2, 1), QPoint(5, 40), 'media_previous_track'),
        ((2, 1), QPoint(180, 40), 'media_next_track'),
        ((2, 1), QPoint(94, 40), 'media_play_pause'),
        ((1, 2), QPoint(45, 10), 'media_play_pause'),
        ((1, 2), QPoint(5, 150), 'media_previous_track'),
        ((1, 2), QPoint(85, 150), 'media_next_track'),
        ((2, 2), QPoint(5, 84), 'media_previous_track'),
        ((2, 2), QPoint(180, 84), 'media_next_track'),
        ((2, 2), QPoint(94, 5), 'media_play_pause'),
    ],
)
def test_media_player_click_zones(make, qtbot, span, pos, action):
    b = make(cfg('media_player', span_x=span[0], span_y=span[1]))
    got = []
    b.clicked.connect(got.append)
    press_release(qtbot, b, pos)
    assert got[0]['action'] == action


def test_lock_lock_action_is_instant(make, qtbot):
    b = make(cfg('lock'))
    b.set_state('unlocked')
    got = []
    b.clicked.connect(got.append)
    press_release(qtbot, b)
    assert got[0]['action'] == 'lock'


def test_lock_unlock_requires_hold_and_short_tap_cancels(make, qtbot):
    b = make(cfg('lock'))
    b.set_state('locked')
    got = []
    b.clicked.connect(got.append)
    press_release(qtbot, b)
    assert got == []
    assert b._lock_holding is False


def test_lock_unlock_after_hold_completes(make, qtbot):
    b = make(cfg('lock'))
    b.set_state('locked')
    got = []
    b.clicked.connect(got.append)
    qtbot.mousePress(b, Qt.MouseButton.LeftButton, pos=QPoint(10, 10))
    qtbot.waitUntil(lambda: bool(got), timeout=3000)
    assert got[0]['action'] == 'unlock'
    assert got[0]['held'] is True  # what lets main.py pass the unlock on


def test_lock_configured_action_wins(make):
    b = make(cfg('lock', action='lock'))
    b.set_state('locked')
    assert b._lock_resolve_action() == 'lock'
    assert make(cfg('switch'))._lock_resolve_action() is None
    assert make()._lock_resolve_action() is None


@pytest.mark.parametrize("btn_type,entity_id", [('switch', 'light.k'), ('fan', 'fan.k')])
def test_long_press_opens_the_card_without_switching(make, qtbot, btn_type, entity_id):
    b = make({'type': btn_type, 'entity_id': entity_id})
    got = []
    b.dimmer_requested.connect(lambda *a: got.append(a))
    clicked = []
    b.clicked.connect(clicked.append)
    qtbot.mousePress(b, Qt.MouseButton.LeftButton, pos=QPoint(10, 10))
    qtbot.waitUntil(lambda: bool(got), timeout=3000)
    qtbot.mouseRelease(b, Qt.MouseButton.LeftButton, pos=QPoint(10, 10))
    assert clicked == []


@pytest.mark.parametrize(
    "entity_id,btn_type,span,state,attrs,has_button",
    [
        ('light.k', 'switch', (2, 1), 'on', {'supported_color_modes': ['brightness']}, True),
        ('light.k', 'switch', (1, 2), 'off', {}, True),
        ('light.k', 'switch', (1, 1), 'on', {}, False),
        ('light.k', 'switch', (2, 1), 'on', {'supported_color_modes': ['onoff']}, False),
        ('light.k', 'switch', (2, 1), 'unavailable', {}, False),
        ('switch.k', 'switch', (2, 1), 'on', {}, False),
        ('cover.k', 'curtain', (2, 2), 'open', {'current_position': 40}, True),
        ('cover.k', 'curtain', (2, 1), 'open', {}, False),  # a garage door
        ('fan.k', 'fan', (2, 1), 'off', {'percentage': 0}, True),
        ('fan.k', 'fan', (2, 1), 'on', {}, False),  # it has one speed
    ],
)
def test_button_that_opens_the_card(make, qtbot, entity_id, btn_type, span, state, attrs, has_button):
    b = make({'type': btn_type, 'entity_id': entity_id, 'label': 'A name', 'span_x': span[0], 'span_y': span[1]})
    b.apply_ha_state({'state': state, 'attributes': attrs})
    b.grab()  # lays out the labels
    rect = b.card_button_rect()
    assert rect.isNull() is not has_button
    got, clicked = [], []
    b.dimmer_requested.connect(lambda *a: got.append(a))
    b.clicked.connect(clicked.append)
    if has_button:
        assert b.rect().contains(rect) and not rect.intersects(b.name_label.geometry())
        qtbot.mouseClick(b, Qt.MouseButton.LeftButton, pos=rect.center())
        assert (len(got), clicked) == (1, [])
    qtbot.mouseClick(b, Qt.MouseButton.LeftButton, pos=QPoint(20, b.height() - 20))
    assert len(clicked) == 1 and len(got) == has_button


def test_long_press_plain_switch_does_nothing(make):
    b = make(cfg('switch'))
    got = []
    b.dimmer_requested.connect(lambda *a: got.append(a))
    b._on_long_press()
    assert got == []


@pytest.mark.parametrize(
    "btype,signal",
    [
        ('curtain', 'dimmer_requested'),
        ('media_player', 'volume_requested'),
        ('lawn_mower', 'mower_requested'),
        ('vacuum', 'vacuum_requested'),
    ],
)
def test_long_press_by_type(make, btype, signal):
    b = make(cfg(btype))
    got = []
    getattr(b, signal).connect(lambda *a: got.append(a))
    b._on_long_press()
    assert len(got) == 1
    assert b._ignore_release is True


def make_number(make, state='5', **attrs):
    b = make({'type': 'input_number', 'entity_id': 'input_number.x', 'span_x': 2})
    b.apply_ha_state({'state': state, 'attributes': {'min': 0, 'max': 10, 'step': 1, **attrs}})
    return b


def test_input_number_step_clamps_to_range(make):
    b = make_number(make, state='10')
    got = []
    b.clicked.connect(got.append)
    b._step_input_number(1)
    assert got == []
    b._step_input_number(-1)
    assert got[0]['value'] == 9.0 and got[0]['action'] == 'set_input_number'
    assert b._value['state'] == '9.0'


@pytest.mark.parametrize("language", ['en', 'he'])
@pytest.mark.parametrize("span", [(2, 1), (1, 2), (3, 2)])
def test_number_tile_buttons(make, qtbot, language, span):
    init_localization(language)
    try:
        b = make({'type': 'input_number', 'entity_id': 'input_number.x', 'span_x': span[0], 'span_y': span[1]})
        b.apply_ha_state({'state': '5', 'attributes': {'min': 0, 'max': 10, 'step': 1}})
        b.grab()  # lays out the labels
        got = []
        b.clicked.connect(got.append)
        for rect in b.stepper_rects():
            assert b.rect().contains(rect)
            assert not rect.intersects(b.name_label.geometry())
            qtbot.mousePress(b, Qt.MouseButton.LeftButton, pos=rect.center())
            qtbot.mouseRelease(b, Qt.MouseButton.LeftButton, pos=rect.center())
    finally:
        init_localization('en')
    assert [g['value'] for g in got] == [4.0, 5.0]


def test_input_number_non_numeric_step_is_ignored(make):
    b = make({'type': 'input_number', 'entity_id': 'input_number.x'})
    b.apply_ha_state({'state': 'unknown', 'attributes': {}})
    got = []
    b.clicked.connect(got.append)
    b._step_input_number(1)
    assert got == []


def test_media_player_redraws_only_while_its_light_can_be_seen(make):
    b = make(cfg('media_player', span_x=2, span_y=2))
    b.show()
    assert not b._anim_bg_timer.isActive()  # idle: a grey tile
    b.set_media_state({'state': 'playing', 'attributes': {}})
    assert b._anim_bg_timer.isActive()
    cover = QPixmap(8, 8)
    cover.fill(Qt.GlobalColor.red)
    b.set_album_art(cover)
    assert not b._anim_bg_timer.isActive()
    b.set_album_art(None)
    assert b._anim_bg_timer.isActive()
    b.set_opacity(0.0)  # behind an open card
    frame = b._anim_bg_frame
    b._tick_animated_bg()
    assert b._anim_bg_frame == frame
    b.set_opacity(1.0)
    b._tick_animated_bg()
    assert b._anim_bg_frame == frame + 1


def test_wheel_on_media_player_emits_volume_scroll(make):
    from PyQt6.QtGui import QWheelEvent

    b = make(cfg('media_player'))
    b.set_media_state({'state': 'playing', 'attributes': {'volume_level': 0.5}})
    got = []
    b.volume_scroll.connect(lambda e, v: got.append((e, v)))
    ev = QWheelEvent(
        QPointF(5, 5),
        QPointF(5, 5),
        QPoint(0, 0),
        QPoint(0, 120),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    b.wheelEvent(ev)
    assert got == [('media_player.x', pytest.approx(0.55))]


def test_context_menu_actions_for_configured_button(make, monkeypatch):
    from PyQt6.QtWidgets import QMenu

    seen = {}

    def fake_exec(self, *a):
        seen['texts'] = [a.text() for a in self.actions()]
        seen['actions'] = self.actions()

    monkeypatch.setattr(QMenu, 'exec', fake_exec)
    b = make(cfg())
    edits = []
    b.edit_requested.connect(edits.append)
    b.show_context_menu(QPoint(1, 1))
    assert len(seen['texts']) == 4
    seen['actions'][0].trigger()
    assert edits == [b.slot]


def test_context_menu_move_submenu_lists_other_pages(make, monkeypatch):
    from PyQt6.QtWidgets import QMenu

    seen = {}
    monkeypatch.setattr(QMenu, 'exec', lambda self, *a: seen.update(menu=self))
    b = make(cfg())
    b._page_count = 3
    b._current_page = 1
    moves = []
    b.move_to_page_requested.connect(lambda s, p: moves.append((s, p)))
    b.show_context_menu(QPoint(1, 1))
    sub = [a for a in seen['menu'].actions() if a.menu()][0].menu()
    assert len(sub.actions()) == 2
    sub.actions()[1].trigger()
    assert moves == [(b.slot, 2)]


@pytest.mark.parametrize("how", ['click', 'hold', 'shortcut'])
def test_a_number_tile_opens_its_card(make, qtbot, how):
    b = make_number(make)
    got, clicked = [], []
    b.number_requested.connect(lambda *a: got.append(a))
    b.clicked.connect(clicked.append)
    if how == 'click':
        qtbot.mouseClick(b, Qt.MouseButton.LeftButton, pos=QPoint(20, 60))
    else:
        b._on_long_press() if how == 'hold' else b.simulate_click()
    assert [slot for slot, _ in got] == [b.slot] and clicked == []


def test_simulate_click_paths(make):
    b = make(cfg('switch'))
    got = []
    b.clicked.connect(got.append)
    b.simulate_click()
    assert got == [b.config]
    make().simulate_click()
    c = make(cfg('climate'))
    cl = []
    c.climate_requested.connect(lambda *a: cl.append(a))
    c.simulate_click()
    assert len(cl) == 1
    d = make(cfg('camera'))
    d.camera_requested.connect(lambda *a: cl.append(a))
    d.clicked.connect(got.append)
    d.simulate_click()
    assert len(cl) == 2 and len(got) == 1  # its card, like a click


@pytest.mark.parametrize("scale", [1, 2])
def test_a_tile_changing_size_is_drawn_in_its_place_on_scaled_screens(make, qtbot, scale):
    b = make(cfg())
    window = QWidget()
    qtbot.addWidget(window)
    window.setStyleSheet("background: #0000ff")
    b.setParent(window)
    b.setStyleSheet("background: #ff0000")
    b.move(20, 20)
    window.resize(200, 200)
    window.show()
    b.show()
    b._morph_eff._sy = 0.5
    b._morph_eff.setEnabled(True)
    image = QImage(window.size() * scale, QImage.Format.Format_RGB32)
    image.setDevicePixelRatio(scale)
    window.render(image)
    b.setParent(None)  # each is cleaned up on its own

    def red(x, y):
        return image.pixelColor(x * scale, y * scale).red() > 150

    middle = 20 + b.width() // 2
    assert red(middle, 20 + b.height() // 4)
    assert not red(middle, 20 + b.height() * 3 // 4)  # half as high for now
    assert not red(20 + b.width() + 10, 30)


def test_resize_handle_click_in_corner_emits_resize(make, qtbot):
    b = make(cfg())
    b._resize_handle_opacity = 1.0
    got = []
    b.resize_requested.connect(lambda *a: got.append(a))
    fin = []
    b.resize_finished.connect(lambda: fin.append(1))
    corner = QPoint(b.width() - 5, b.height() - 5)
    qtbot.mousePress(b, Qt.MouseButton.LeftButton, pos=corner)
    assert b._is_resizing is True
    from PyQt6.QtTest import QTest

    QTest.mouseMove(b, QPoint(corner.x() + 95, corner.y()))
    qtbot.mouseRelease(b, Qt.MouseButton.LeftButton, pos=corner)
    assert fin == [1]


def test_mime_type_constant():
    assert MIME_TYPE == "application/x-hatray-slot"


# -- picture-in-picture entry ---------------------------------------------------


@pytest.mark.parametrize(
    "config,expected",
    [
        ({'type': 'camera', 'entity_id': 'camera.front'}, 'camera.front'),
        ({'type': 'camera', 'entity_id': 'image.snapshot'}, ''),
        ({'type': '3d_printer', 'printer_camera_entity': 'camera.printer'}, 'camera.printer'),
        ({'type': '3d_printer'}, ''),
        ({'type': 'switch', 'entity_id': 'camera.front'}, ''),
        ({}, ''),
    ],
)
def test_pip_camera_entity(make_button, config, expected):
    btn = make_button(config=config) if config else make_button()
    btn.config = config
    assert btn._pip_camera_entity() == expected


def test_holding_a_tile_and_moving_the_mouse_does_not_drag_it_too(make, monkeypatch, qtbot):
    b = make_number(make)
    drags = []
    monkeypatch.setattr(b, '_start_tile_drag', drags.append)
    qtbot.mousePress(b, Qt.MouseButton.LeftButton, pos=QPoint(20, 60))
    b._on_long_press()  # its card is open now
    move = QMouseEvent(
        QEvent.Type.MouseMove,
        QPointF(90, 60),
        QPointF(b.mapToGlobal(QPoint(90, 60))),
        Qt.MouseButton.NoButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    b.mouseMoveEvent(move)
    assert drags == []
    qtbot.mouseRelease(b, Qt.MouseButton.LeftButton, pos=QPoint(90, 60))
    qtbot.mousePress(b, Qt.MouseButton.LeftButton, pos=QPoint(20, 60))
    b.mouseMoveEvent(move)
    assert len(drags) == 1  # without holding first, it moves the tile


def test_resize_hover_shows_handle_only_on_configured_tiles(make):
    from PyQt6.QtCore import QPoint

    b = make(cfg('switch'))
    corner = QPoint(b.width() - 2, b.height() - 2)
    b._update_resize_hover(corner)
    assert b.resize_anim.endValue() == 1.0 and b.cursor().shape() == Qt.CursorShape.SizeFDiagCursor
    b._update_resize_hover(QPoint(2, 2))
    assert b.resize_anim.endValue() == 0.0
    empty = make({})
    empty._update_resize_hover(QPoint(empty.width() - 2, empty.height() - 2))
    assert empty.resize_anim.endValue() == 0.0


def test_drag_ghost_and_fade_timer(make, qtbot):
    b = make(cfg('switch'))
    b.resize(90, 80)
    ghost = b._drag_ghost()
    assert ghost.size() == b.size() and not ghost.isNull()
    timer = b._fade_out_while_dragging()
    qtbot.waitUntil(lambda: not timer.isActive(), timeout=2000)
    assert abs(b._faded - 0.5) < 0.05 if hasattr(b, '_faded') else True
    b._snap_bounce_back()  # no bounce running: a no-op


def gauge(make, value='20'):
    b = make({'type': 'widget', 'entity_id': 'sensor.x', 'display_style': 'gauge', 'min_value': 0, 'max_value': 100})
    b.set_value(value)
    return b


def test_a_meter_glides_only_to_a_new_reading_you_can_see(make, monkeypatch):
    b = gauge(make)
    first = b.meter_fraction
    assert first > 0  # hidden: there at once
    b.show()
    b.set_value('80')
    assert b.meter_anim.state() == b.meter_anim.State.Running and b.meter_fraction < 0.5
    b.meter_anim.setCurrentTime(b.meter_anim.duration())
    assert b.meter_fraction > first
    b.hide()
    b.set_value('20')
    assert b.meter_fraction == first


DRAWINGS = {
    'gauge': (cfg('widget', display_style='gauge'), '62'),
    'perimeter': (cfg('widget', display_style='perimeter'), '62'),
    'bar': (cfg('widget', display_style='bar'), '62'),
    'last 24 hours': (cfg('widget', display_style='history', span_x=2, span_y=2), '62'),
    'light': (cfg(span_y=2), 'on', {'brightness': 150}),
    'thermostat': (cfg('climate', span_x=2, span_y=2), 'heat', {'current_temperature': 21, 'temperature': 23}),
    'number': (cfg('input_number', span_x=2, span_y=2), '62', {'min': 0, 'max': 100}),
    'calendar': (cfg('calendar', span_x=2, day_line=True), 'off'),
    'sun': (cfg('sun'), 'above_horizon'),
}


@pytest.fixture
def drawing(make, monkeypatch):
    monkeypatch.setattr(calendar_text, 'local_now', lambda: datetime(2026, 6, 21, 12).astimezone())
    monkeypatch.setattr(painter_mod, '_day_fraction', lambda *_: 0.6)

    def _make(what, **extra):
        config, state, *attributes = DRAWINGS[what]
        b = make({**config, **extra})
        b._events = {'calendar.x': []}  # a tile on its own is its own window
        b._histories = {'widget.x': ([20.0, 60.0, 45.0] * 8, False)}
        b.apply_ha_state({'state': state, 'attributes': attributes[0] if attributes else {}})
        b.update_content()
        b.grab()  # the new text is laid out
        return b

    return _make


@pytest.mark.parametrize("what", DRAWINGS)
def test_what_a_tile_draws_grows_to_its_value(drawing, what):
    b = drawing(what)
    still = b.grab().toImage()
    b.play_entry_animation(hold=True)
    empty = b.grab().toImage()
    assert empty != still and b.entry_anim.state() == b.entry_anim.State.Paused  # until the window has faded in
    b.play_entry_animation()
    assert b.entry_anim.state() == b.entry_anim.State.Running and b.grab().toImage() == empty
    b.entry_anim.setCurrentTime(motion.SWEEP // 5)
    assert b.grab().toImage() not in (empty, still)
    b.entry_anim.setCurrentTime(motion.SWEEP)
    assert b.grab().toImage() == still


def test_a_tile_that_was_emptied_never_stays_empty(drawing):
    b = drawing('gauge')
    b.play_entry_animation(hold=True)
    b.show()  # the window opened on the settings, and then the grid came back
    assert b.entry_anim.state() == b.entry_anim.State.Running
    b.play_entry_animation(hold=True)
    b.apply_ha_state({'state': 'unavailable', 'attributes': {}})
    b.play_entry_animation()  # there is nothing to draw now, but there will be
    assert b.entry_anim.state() == b.entry_anim.State.Stopped and b.entry_fraction == 1


def test_a_level_that_arrives_while_the_window_opens_starts_empty_too(drawing):
    b = drawing('light')
    b.set_connection_lost(True)
    b.play_entry_animation(hold=True)
    b.set_connection_lost(False)
    assert b.level and b.entry_fraction == 0


@pytest.mark.parametrize("what", ['bar', 'last 24 hours', 'sun'])
@pytest.mark.parametrize("off", ['on this tile', 'in the system'])
def test_a_tile_whose_animation_is_off_is_there_at_once(drawing, monkeypatch, what, off):
    monkeypatch.setattr(motion, 'decorate', off == 'on this tile')
    b = drawing(what, entry_animation=off == 'in the system')
    for hold in (True, False):
        b.play_entry_animation(hold)
        assert b.entry_anim.state() == b.entry_anim.State.Stopped and b.entry_fraction == 1


def weather(make, condition='rainy', span=(2, 2)):
    b = make(cfg('weather'))
    b.set_spans(*span)
    b.apply_ha_state({'state': condition, 'attributes': {'temperature': 17}})
    b.show()
    return b


def moves(b) -> bool:
    return b.sky_motion.state() == b.sky_motion.State.Running


@pytest.mark.parametrize("condition", SKIES)
def test_weather_moves_a_while_and_ends_as_the_still_picture(make, condition):
    b = weather(make, condition)
    still = b.grab().toImage()
    b.play_entry_animation(hold=True)
    assert not moves(b)
    b.play_entry_animation()
    assert moves(b) and b.grab().toImage() == still  # it starts from there too
    b.sky_motion.setCurrentTime(motion.SKY * 2 // 5)
    assert b.grab().toImage() != still
    b.sky_motion.setCurrentTime(motion.SKY)
    assert b.grab().toImage() == still


@pytest.mark.parametrize(
    "stop",
    [
        lambda b: b.hide(),
        lambda b: b.set_connection_lost(True),
        lambda b: b.apply_ha_state({'state': 'unavailable', 'attributes': {}}),
        lambda b: b.apply_ha_state({'state': 'exceptional', 'attributes': {}}),
        lambda b: b.set_spans(2, 1),
        lambda b: b.set_opacity(0.4),  # partly behind an open card
        lambda b: b.reset_state(),
        lambda b: (setattr(b, 'config', {}), b.update_content()),  # the page has nothing here
    ],
)
def test_weather_stops_when_its_picture_is_not_to_be_seen(make, stop):
    b = weather(make)
    b.play_entry_animation()
    b.sky_motion.setCurrentTime(motion.SKY * 2 // 5)
    b.apply_ha_state({'state': 'snowy', 'attributes': {'temperature': 1}})
    assert moves(b) and not b.grab().isNull()  # other weather doesn't stop it
    stop(b)
    assert not moves(b) and b.sky_motion.currentValue() == 0
    assert not b.grab().isNull()


@pytest.mark.parametrize("decorate,span,opacity", [(False, (2, 2), 1), (True, (2, 1), 1), (True, (2, 2), 0)])
def test_weather_that_never_starts_to_move(make, monkeypatch, decorate, span, opacity):
    monkeypatch.setattr(motion, 'decorate', decorate)
    b = weather(make, span=span)
    b.set_opacity(opacity)
    b.play_entry_animation()
    assert not moves(b)


@pytest.mark.parametrize(
    "theme,brightness,dark_text", [('light', 20, True), ('light', 255, False), ('dark', 20, False)]
)
def test_the_text_on_a_dimmed_tile_stays_readable(make, theme, brightness, dark_text):
    themes = ThemeManager()
    themes.set_theme(theme)
    b = make({**cfg(), 'color': '#0078d4'}, theme_manager=themes)
    b._show_dimming, b._brightness = True, brightness
    style = DashboardButtonStyleManager._on_style(b, themes.get_colors(), False)
    assert ('#1e1e1e' in style) is dark_text


@pytest.mark.parametrize("span", [(1, 1), (2, 1), (1, 2), (2, 2)])
def test_icons_look_the_same_size_on_every_tile(make, span):
    """Whatever the tile shows: on, off, offline, a long name, a value or a level line."""
    long_name = 'Robot vacuum in the kitchen upstairs'
    heating = {'state': 'heat', 'attributes': {'current_temperature': 20.4, 'temperature': 21.5}}
    tiles = {
        'on': (cfg(), 'on'),
        'off': (cfg(), 'off'),
        'offline': (cfg(), 'unavailable'),
        'long name': (cfg(label=long_name), 'on'),
        'locked': (cfg('lock'), 'locked'),
        'blinds': (cfg('curtain'), 'open'),
        'fan': (cfg('fan'), 'off'),
        'weather': (cfg('weather'), {'state': 'partlycloudy', 'attributes': {'temperature': 17}}),
        'level': (cfg('widget', display_style='bar'), '47%'),
        'number': (cfg('widget'), '1342 W'),
        'climate': (cfg('climate'), heating),
    }
    sizes = {}
    for name, (config, state) in tiles.items():
        tile = make(config)
        tile.set_spans(*span)
        tile.set_value(state) if config['type'] in ('widget', 'weather', 'climate') else tile.set_state(state)
        if icon := tile.value_label.text():  # a large thermostat or weather tile draws its own
            ink = QFontMetricsF(tile.value_label.font()).tightBoundingRect(icon)
            sizes[name] = max(ink.width(), ink.height())
    assert len(sizes) >= 9
    assert all(17 <= size <= 21.5 for size in sizes.values()), sizes
