import copy
from datetime import datetime, timedelta

import pytest
from PyQt6.QtCore import Qt, QPoint, QPointF, QRect
from PyQt6.QtGui import QKeyEvent, QMouseEvent, QPixmap, QWheelEvent
from PyQt6.QtCore import QEvent
from PyQt6.QtWidgets import QApplication

from core.localization_manager import current_language, t
from ui.constants import calculate_width
from ui.dashboard import Dashboard
from ui.theme_manager import ThemeManager
from ui.utils.wayland_stage import WaylandStageWindow
from ui.widgets import calendar_text, tile_text

BUTTONS = [
    {'type': 'switch', 'entity_id': 'light.kitchen', 'label': 'Kitchen', 'row': 0, 'col': 0},
    {'type': 'widget', 'entity_id': 'sensor.temp', 'label': 'Temp', 'row': 1, 'col': 2, 'span_x': 2},
    {'type': 'script', 'entity_id': 'script.go', 'label': 'Go', 'row': 0, 'col': 1, 'page': 1},
]
APPEARANCE = {'pages': 2}


@pytest.fixture
def make_dashboard(qtbot):
    def _make(buttons=None, rows=2, cols=4, appearance=None, theme=True):
        cfg = {'appearance': dict(appearance or {})}
        d = Dashboard(cfg, ThemeManager() if theme else None, None, "1.0", rows=rows, cols=cols)
        qtbot.addWidget(d)
        d.set_buttons(copy.deepcopy(buttons if buttons is not None else BUTTONS), APPEARANCE)
        return d

    return _make


@pytest.fixture
def dash(make_dashboard):
    return make_dashboard()


def by_slot(d, slot):
    return next(b for b in d.buttons if b.slot == slot)


def by_entity(d, entity):
    return next(b for b in d.buttons if b.config.get('entity_id') == entity)


def test_grid_builds_one_button_per_cell(dash):
    assert len(dash.buttons) == dash.rows * dash.cols == 8
    assert sorted(b.slot for b in dash.buttons) == list(range(8))


def test_configured_buttons_land_on_their_cells(dash):
    assert by_entity(dash, 'light.kitchen').slot == 0
    wide = by_entity(dash, 'sensor.temp')
    assert wide.slot == 6 and (wide.span_x, wide.span_y) == (2, 1)
    assert dash.grid.itemAtPosition(1, 2).widget() is wide


def test_other_page_buttons_are_not_shown(dash):
    assert all(b.config.get('entity_id') != 'script.go' for b in dash.buttons)
    assert len(dash.all_button_configs) == 3


def test_empty_cells_are_add_buttons_and_hidden_cell_under_span(dash):
    empties = [b for b in dash.buttons if not b.config]
    assert len(empties) == 6
    assert [b.isVisibleTo(dash) for b in dash.buttons if b.slot == 7] == [False]


def test_button_config_row_col_written_back(dash):
    wide = by_entity(dash, 'sensor.temp')
    assert (wide.config['row'], wide.config['col']) == (1, 2)


def test_oversized_button_becomes_forbidden_placeholder(make_dashboard):
    d = make_dashboard([{'type': 'switch', 'entity_id': 'light.a', 'row': 0, 'col': 3, 'span_x': 2}])
    forbidden = [b for b in d.buttons if b.config.get('type') == 'forbidden']
    assert len(forbidden) == 1 and forbidden[0].slot == 3
    assert not any(b.config.get('entity_id') == 'light.a' for b in d.buttons)


def test_colliding_buttons_second_hidden(make_dashboard):
    d = make_dashboard(
        [
            {'type': 'switch', 'entity_id': 'light.a', 'row': 0, 'col': 0},
            {'type': 'switch', 'entity_id': 'light.b', 'row': 0, 'col': 0},
        ]
    )
    ents = [b.config.get('entity_id') for b in d.buttons if b.isVisibleTo(d) and b.config.get('entity_id')]
    assert ents == ['light.a']


def test_out_of_grid_config_skipped(make_dashboard):
    d = make_dashboard([{'type': 'switch', 'entity_id': 'light.a', 'row': 9, 'col': 9}])
    assert all(not b.config for b in d.buttons)


def test_pin_window_config_counts_as_configured(make_dashboard):
    d = make_dashboard([{'type': 'pin_window', 'row': 0, 'col': 0}])
    assert d.buttons[0].config['type'] == 'pin_window'
    d.refresh_pin_buttons()
    assert d.buttons[0]._app_config is d.config


def test_entity_state_update_reaches_matching_button_and_cache(dash):
    dash.update_entity_state('light.kitchen', {'state': 'on', 'attributes': {}})
    assert by_entity(dash, 'light.kitchen')._state == 'on'
    assert dash.entity_states['light.kitchen']['state'] == 'on'


def test_entity_state_for_unknown_entity_is_cached_only(dash):
    dash.update_entity_state('sensor.other', {'state': '1', 'attributes': {}})
    assert 'sensor.other' in dash.entity_states
    assert all(b._state == 'off' for b in dash.buttons)


def test_cached_state_applied_when_button_assigned_later(make_dashboard):
    d = make_dashboard([])
    d.update_entity_state('light.new', {'state': 'on', 'attributes': {}})
    d.set_buttons([{'type': 'switch', 'entity_id': 'light.new', 'row': 0, 'col': 0}], APPEARANCE)
    assert by_entity(d, 'light.new')._state == 'on'


def test_widget_state_formats_value_with_unit(dash):
    dash.update_entity_state('sensor.temp', {'state': '21.5', 'attributes': {'unit_of_measurement': 'W'}})
    assert by_entity(dash, 'sensor.temp').state_label.text() == '21.5 W'


def test_live_update_flashes_indicator_only_when_live(make_dashboard):
    d = make_dashboard([{'type': 'switch', 'entity_id': 'light.a', 'row': 0, 'col': 0}], appearance={})
    btn = by_entity(d, 'light.a')
    btn.refresh_indicators_enabled = True
    d.update_entity_state('light.a', {'state': 'on', 'attributes': {}})
    assert btn.refresh_flash_anim.state() != btn.refresh_flash_anim.State.Running
    d.update_entity_state('light.a', {'state': 'off', 'attributes': {}}, live=True)
    assert btn.refresh_flash_anim.state() == btn.refresh_flash_anim.State.Running


def test_printer_secondary_entities_trigger_redraw_not_state(make_dashboard):
    d = make_dashboard(
        [
            {
                'type': '3d_printer',
                'entity_id': 'sensor.printer',
                'row': 0,
                'col': 0,
                'printer_state_entity': 'sensor.pstate',
                'printer_camera_entity': 'camera.p',
                'printer_nozzle_entity': 'sensor.nozzle',
                'printer_bed_entity': 'sensor.bed',
                'printer_progress_entity': 'sensor.progress',
            }
        ]
    )
    btn = d.buttons[0]
    d.update_entity_state('sensor.pstate', {'state': 'printing', 'attributes': {}})
    assert btn._state == 'printing'
    d.update_entity_state('sensor.nozzle', {'state': '200', 'attributes': {}})
    assert btn._state == 'printing'
    d.update_entity_state('sensor.progress', {'state': '42', 'attributes': {}})
    assert btn._state == 'printing' and btn.level == 0.42
    assert '42%' in btn.state_label.text()


def test_camera_image_updates_camera_and_printer_buttons(make_dashboard):
    d = make_dashboard(
        [
            {'type': 'camera', 'entity_id': 'camera.door', 'row': 0, 'col': 0},
            {'type': '3d_printer', 'entity_id': 'sensor.p', 'row': 0, 'col': 1, 'printer_camera_entity': 'camera.p'},
        ]
    )
    pm = QPixmap(64, 48)
    pm.fill(Qt.GlobalColor.red)
    d.update_camera_image('camera.door', pm)
    d.update_camera_image('camera.p', pm)
    assert by_entity(d, 'camera.door')._last_camera_pixmap is pm
    assert by_entity(d, 'sensor.p')._last_camera_pixmap is pm


def test_apply_camera_cache_ignores_malformed_entries(make_dashboard):
    d = make_dashboard([{'type': 'camera', 'entity_id': 'camera.door', 'row': 0, 'col': 0}])
    pm = QPixmap(10, 10)
    pm.fill(Qt.GlobalColor.blue)
    d.apply_camera_cache({'camera.door': (123.0, pm), 'camera.x': 'bad', 'camera.y': (1,)})
    assert d.buttons[0]._last_camera_pixmap is pm


def test_media_art_goes_to_media_player_only(make_dashboard):
    d = make_dashboard(
        [
            {'type': 'media_player', 'entity_id': 'media_player.tv', 'row': 0, 'col': 0},
            {'type': 'switch', 'entity_id': 'light.a', 'row': 0, 'col': 1},
        ]
    )
    pm = QPixmap(8, 8)
    d.update_media_art('media_player.tv', pm)
    d.update_media_art('light.a', pm)
    assert by_entity(d, 'media_player.tv')._album_art is pm
    assert by_entity(d, 'light.a')._album_art is None


def test_click_on_configured_button_emits_config(dash, qtbot):
    btn = by_entity(dash, 'light.kitchen')
    with qtbot.waitSignal(dash.button_clicked) as sig:
        btn.clicked.emit(btn.config)
    assert sig.args == [btn.config]


def test_click_on_empty_button_requests_add_for_its_slot(dash, qtbot):
    empty = by_slot(dash, 2)
    with qtbot.waitSignal(dash.add_button_clicked) as sig:
        empty.clicked.emit({})
    assert sig.args == [2]


def test_click_on_forbidden_slot_is_ignored(dash, qtbot):
    with qtbot.assertNotEmitted(dash.button_clicked), qtbot.assertNotEmitted(dash.add_button_clicked):
        dash._on_button_clicked(1, {'type': 'forbidden'})


def test_overlay_service_request_is_forwarded(dash, qtbot):
    with qtbot.waitSignal(dash.button_clicked) as sig:
        dash.overlay_manager.service_request.emit({'a': 1})
    assert sig.args == [{'a': 1}]


def test_button_signals_forwarded(dash, qtbot):
    btn = by_entity(dash, 'light.kitchen')
    with qtbot.waitSignal(dash.edit_button_requested) as s1:
        btn.edit_requested.emit(0)
    with qtbot.waitSignal(dash.clear_button_requested) as s2:
        btn.clear_requested.emit(0)
    with qtbot.waitSignal(dash.move_to_page_requested) as s3:
        btn.move_to_page_requested.emit(0, 1)
    with qtbot.waitSignal(dash.volume_scroll_requested) as s4:
        btn.volume_scroll.emit('media_player.x', 0.4)
    assert (s1.args, s2.args, s3.args, s4.args) == ([0], [0], [0, 1], ['media_player.x', 0.4])


def test_buttons_dropped_emits_reordered(dash, qtbot):
    with qtbot.waitSignal(dash.buttons_reordered) as sig:
        dash.on_button_dropped(0, 3)
    assert sig.args == [0, 3]


def test_drop_allowed_rules(dash):
    kitchen = by_entity(dash, 'light.kitchen')
    assert dash._drop_allowed(kitchen, 2) is True
    assert dash._drop_allowed(kitchen, 6) is True
    assert dash._drop_allowed(kitchen, 7) is False
    assert dash._drop_allowed(by_slot(dash, 2), 3) is False
    assert dash._drop_allowed(None, 3) is False


def test_page_navigation_clamps_and_emits(dash, qtbot):
    with qtbot.waitSignal(dash.page_change_requested) as sig:
        dash.switch_to_page(1)
    assert sig.args == [1] and dash.current_page == 1
    assert by_entity(dash, 'script.go').slot == 1
    with qtbot.assertNotEmitted(dash.page_change_requested):
        dash.switch_to_page(5)
        dash.jump_to_page(1)
    dash.jump_to_page(-3)
    assert dash.current_page == 0
    assert all(b.config.get('entity_id') != 'script.go' for b in dash.buttons)


def test_page_count_shrink_resets_current_page(dash):
    dash.jump_to_page(1)
    dash.set_buttons(BUTTONS, {'pages': 1})
    assert dash.current_page == 0
    assert not dash.btn_page_indicator.isVisibleTo(dash)


def test_empty_slot_search_current_and_other_page(dash):
    dash.show()
    assert dash.get_first_empty_slot() == (0, 1)
    assert dash.get_first_empty_slot(span_x=3, span_y=2) == (-1, -1)
    assert dash.find_first_empty_slot_on_page(1) == (0, 0)
    assert dash.find_first_empty_slot_on_page(0, span_x=2) == (0, 1)


def test_find_empty_slot_none_when_page_full(make_dashboard):
    full = [{'type': 'switch', 'entity_id': f'light.{i}', 'row': i // 2, 'col': i % 2} for i in range(4)]
    d = make_dashboard(full, rows=2, cols=2)
    assert d.find_first_empty_slot_on_page(0) == (-1, -1)


def test_resize_expands_and_relocates_neighbour(dash):
    kitchen = by_entity(dash, 'light.kitchen')
    neighbour_cfg = {'type': 'switch', 'entity_id': 'light.b', 'row': 0, 'col': 1}
    dash.set_buttons(BUTTONS + [neighbour_cfg], APPEARANCE)
    kitchen = by_entity(dash, 'light.kitchen')
    dash.handle_button_resize(kitchen.slot, 2, 1)
    assert kitchen.config['span_x'] == 2
    moved = by_entity(dash, 'light.b')
    assert (moved.config['row'], moved.config['col']) != (0, 1)


def test_resize_blocked_when_nowhere_to_relocate(make_dashboard):
    cfgs = [{'type': 'switch', 'entity_id': f'light.{i}', 'row': i // 2, 'col': i % 2} for i in range(4)]
    d = make_dashboard(cfgs, rows=2, cols=2)
    a = by_entity(d, 'light.0')
    d.handle_button_resize(a.slot, 2, 1)
    assert a.config.get('span_x', 1) == 1


def test_resize_clamped_to_grid_edge(dash):
    wide = by_entity(dash, 'sensor.temp')
    dash.handle_button_resize(wide.slot, 4, 5)
    assert wide.config['span_x'] == 2 and wide.config['span_y'] == 1


def test_resize_ignores_unknown_slot_and_empty_button(dash):
    dash.handle_button_resize(99, 2, 2)
    dash.handle_button_resize(2, 2, 2)


def test_a_tile_can_be_resized_twice_in_a_row(dash, qtbot):
    dash.show()
    tile = next(b for b in dash.buttons if b.config and b.config.get('entity_id'))
    left, none = Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton
    clicks = []
    dash.button_clicked.connect(clicks.append)
    for _ in range(2):
        corner = QPoint(tile.width() - 5, tile.height() - 5)
        at = QPointF(corner)
        tile.mouseMoveEvent(QMouseEvent(QEvent.Type.MouseMove, at, at, none, none, Qt.KeyboardModifier(0)))
        qtbot.waitUntil(lambda: tile._resize_handle_opacity == 1.0, timeout=1000)
        qtbot.mousePress(tile, left, pos=corner)
        assert tile._is_resizing
        qtbot.mouseRelease(tile, left, pos=corner)
    assert clicks == []


def test_resize_finished_saves(dash, qtbot):
    with qtbot.waitSignal(dash.save_config_requested):
        dash.handle_button_resize_finished()


def test_printer_resize_grows_rows(make_dashboard):
    d = make_dashboard([{'type': '3d_printer', 'entity_id': 'sensor.p', 'row': 0, 'col': 0}], rows=1)
    d.handle_button_resize(0, 1, 2)
    assert d.rows == 2 and len(d.buttons) == 8
    assert d.config['appearance']['rows'] == 2


def test_target_height_formula(dash):
    h1, h2 = dash._calculate_target_height(1), dash._calculate_target_height(2)
    assert h2 - h1 == 80 + 8


def _opened(d, qtbot):
    d.show()
    nc = d.notice_center
    qtbot.waitUntil(lambda: not nc._pump_timer.isActive(), timeout=2000)
    return nc


def test_toasts_queue_and_same_key_replaces(dash, qtbot):
    nc = _opened(dash, qtbot)
    dash.show_toast("hello", duration_ms=0)
    assert nc.current.message == "hello" and nc.pill.label.text() == "hello"
    dash.update_toast("step 1")
    dash.update_toast("step 2")
    assert [n.message for n in nc.queued] == ["step 2"], "same key must replace, not stack"
    dash.show_toast("hello")
    assert len(nc.queued) == 1, "an identical message restarts instead of queueing"
    nc.pill.close_button.click()
    qtbot.waitUntil(lambda: nc.current is not None and nc.current.message == "step 2", timeout=2000)


def test_update_progress_replaces_in_place(dash, qtbot):
    nc = _opened(dash, qtbot)
    dash.update_toast("Downloading 10%")
    shown = nc.current
    dash.update_toast("Downloading 90%")
    assert nc.current is not shown and nc.current.message == "Downloading 90%"
    assert nc.pill.label.text() == "Downloading 90%" and not nc.queued


def test_toast_no_longer_dropped_behind_a_confirm(dash, qtbot):
    nc = _opened(dash, qtbot)
    dash.show_confirm("sure?")
    dash.show_toast("later")
    assert nc.current.is_confirm and [n.message for n in nc.queued] == ["later"]


def test_urgent_notice_preempts_and_requeues_the_question(dash, qtbot):
    nc = _opened(dash, qtbot)
    dash.show_confirm("install?")
    dash.show_toast("page full", urgent=True)
    assert nc.current.message == "page full"
    assert [n.message for n in nc.queued] == ["install?"]


def test_confirm_buttons_fire_callbacks(dash, qtbot):
    nc = _opened(dash, qtbot)
    got = []
    dash.show_confirm("x", on_confirm=lambda: got.append("yes"), on_reject=lambda: got.append("no"))
    nc.pill.cancel_button.click()
    assert got == ["no"] and nc.current is None
    nc.pill.confirm_button.click()  # already leaving: a second click must not fire anything
    assert got == ["no"]


def test_unanswered_confirm_counts_as_no(dash, qtbot):
    _opened(dash, qtbot)
    got = []
    dash.show_confirm("x", on_reject=lambda: got.append("no"), duration_ms=50)
    qtbot.waitUntil(lambda: got == ["no"], timeout=2000)


def test_toast_action_runs_and_closes(dash, qtbot):
    nc = _opened(dash, qtbot)
    got = []
    dash.show_toast("updated", action_text="What's new", on_action=lambda: got.append(1))
    nc.pill.action_button.click()
    assert got == [1] and nc.current is None


def test_closed_dashboard_holds_notices_until_opened(dash, qtbot):
    nc = dash.notice_center
    dash.hide()
    dash.show_toast("updated")
    assert nc.current is None and [n.message for n in nc.queued] == ["updated"]
    _opened(dash, qtbot)
    assert nc.current is not None and nc.current.message == "updated"


def test_closed_dashboard_sends_system_notification_when_asked(dash, qtbot):
    nc = dash.notice_center
    sent = []
    nc.system_notify = sent.append
    dash.hide()
    dash.show_toast("Kitchen is unavailable", system_when_hidden=True)
    assert sent == ["Kitchen is unavailable"] and not nc.queued


def test_closing_keeps_an_unanswered_question_for_next_time(dash, qtbot):
    nc = _opened(dash, qtbot)
    dash.show_confirm("install?")
    dash.hide()
    assert nc.current is None and [n.message for n in nc.queued] == ["install?"]
    assert not nc.pill.isVisible()


def test_closing_drops_a_toast_that_was_read(dash, qtbot, monkeypatch):
    nc = _opened(dash, qtbot)
    dash.show_toast("hi")
    monkeypatch.setattr(type(nc.current), "seen_for", lambda self: 5.0)
    dash.hide()
    assert not nc.queued


def test_pill_sits_inside_the_dashboard(dash, qtbot):
    nc = _opened(dash, qtbot)
    nc.drawer.room_for = lambda h: True
    dash.show_toast("A message that is long enough to need a fair amount of room " * 3)
    qtbot.waitUntil(lambda: not nc.drawer.moving and nc._ride is None, timeout=3000)
    pill_rect = QRect(nc.pill.mapTo(dash, nc.pill.rect().topLeft()), nc.pill.size())
    assert nc.pill.window() is dash
    assert dash.container.geometry().contains(pill_rect)
    assert nc.pill.label.wordWrap() and nc.pill.height() > 50


def test_pill_label_is_plain_text(dash, qtbot):
    nc = _opened(dash, qtbot)
    dash.show_toast("<b>Kitchen</b> is unavailable")
    assert nc.pill.label.textFormat() == Qt.TextFormat.PlainText


def test_theme_change_invalidates_button_styles(make_dashboard):
    d = make_dashboard()
    btn = d.buttons[0]
    btn.update_style()
    assert btn._style_fp is not None
    d.theme_manager.set_theme('light')
    assert btn._style_fp is None or btn._style_fp[-1] == 'light'


def test_set_cols_updates_engine_and_width(dash):
    dash.set_cols(5)
    assert dash.cols == 5
    assert dash._fixed_width == calculate_width(5)
    assert dash.grid_manager.layout_engine.cols == 5


def test_set_rows_same_value_noop_and_animates_otherwise(dash):
    dash.set_rows(2)
    assert dash._pending_rows_update is None
    dash.set_rows(3)
    assert dash._pending_rows_update == 3


def make_key(key, text="", mods=Qt.KeyboardModifier.NoModifier):
    return QKeyEvent(QEvent.Type.KeyPress, key, mods, text)


@pytest.mark.parametrize(
    "shortcut,key,text,mods,expected",
    [
        ("a", Qt.Key.Key_A, "a", Qt.KeyboardModifier.NoModifier, True),
        ("a", Qt.Key.Key_B, "b", Qt.KeyboardModifier.NoModifier, False),
        ("<ctrl>+a", Qt.Key.Key_A, "\x01", Qt.KeyboardModifier.ControlModifier, True),
        ("<ctrl>+a", Qt.Key.Key_A, "a", Qt.KeyboardModifier.NoModifier, False),
        (
            "<ctrl>+<shift>+1",
            Qt.Key.Key_1,
            "1",
            Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier,
            True,
        ),
        ("<alt>+<f5>", Qt.Key.Key_F5, "", Qt.KeyboardModifier.AltModifier, True),
        ("<esc>", Qt.Key.Key_Escape, "", Qt.KeyboardModifier.NoModifier, True),
        ("<space>", Qt.Key.Key_Space, " ", Qt.KeyboardModifier.NoModifier, True),
        ("<esc>", Qt.Key.Key_Tab, "", Qt.KeyboardModifier.NoModifier, False),
        ("<ctrl>", Qt.Key.Key_Control, "", Qt.KeyboardModifier.ControlModifier, False),
        ("", Qt.Key.Key_A, "a", Qt.KeyboardModifier.NoModifier, False),
        ("<page_down>", Qt.Key.Key_PageDown, "", Qt.KeyboardModifier.NoModifier, True),
        ("<unknown>", Qt.Key.Key_A, "a", Qt.KeyboardModifier.NoModifier, False),
    ],
)
def test_matches_pynput_shortcut(dash, shortcut, key, text, mods, expected):
    assert dash.matches_pynput_shortcut(make_key(key, text, mods), shortcut) is expected


def test_custom_shortcut_triggers_button_click(make_dashboard, qtbot):
    d = make_dashboard(
        [
            {
                'type': 'switch',
                'entity_id': 'light.a',
                'row': 0,
                'col': 0,
                'custom_shortcut': {'enabled': True, 'value': '<ctrl>+k'},
            },
            {
                'type': 'switch',
                'entity_id': 'light.b',
                'row': 0,
                'col': 1,
                'custom_shortcut': {'enabled': False, 'value': 'x'},
            },
        ]
    )
    with qtbot.waitSignal(d.button_clicked) as sig:
        d.keyPressEvent(make_key(Qt.Key.Key_K, "\x0b", Qt.KeyboardModifier.ControlModifier))
    assert sig.args[0]['entity_id'] == 'light.a'
    with qtbot.assertNotEmitted(d.button_clicked):
        d.keyPressEvent(make_key(Qt.Key.Key_X, "x"))


def test_dashboard_renders_after_show(dash):
    dash.show()
    assert not dash.grab().isNull()


OWN_BUTTONS = [
    {'type': 'switch', 'entity_id': 'light.a', 'label': 'A', 'row': 0, 'col': 0},
    {'type': 'widget', 'entity_id': 'sensor.b', 'label': 'B', 'row': 1, 'col': 2, 'span_x': 2},
]


def test_drop_rejected_off_grid_forbidden_and_overlap(make_dashboard):
    dash = make_dashboard(buttons=OWN_BUTTONS)
    widget = by_slot(dash, 6)  # the 2-wide widget at row 1, col 2
    assert dash._drop_rejected(6, widget, 7) is True  # would run off the right edge
    assert dash._drop_rejected(6, widget, 6) is False  # dropping on itself
    kitchen = by_slot(dash, 0)
    assert dash._drop_rejected(0, kitchen, 3) is False  # an empty slot
    by_slot(dash, 3).config = {'type': 'forbidden'}
    assert dash._drop_rejected(0, kitchen, 3) is True


def test_slot_at_finds_the_visible_button_under_a_point(make_dashboard):
    dash = make_dashboard(buttons=OWN_BUTTONS)
    dash.show()
    target = by_slot(dash, 1)
    assert dash._slot_at(target.geometry().center()) == 1
    assert dash._slot_at(target.geometry().topLeft() - target.geometry().bottomRight()) == -1


@pytest.mark.parametrize(
    "mode, dx, dy, expect_rows_change, expect_cols_change",
    [
        ('bottom', 0, 200, True, False),
        ('top', 0, 200, True, False),
        ('left', 200, 0, False, True),
        ('', 0, 0, False, False),
    ],
)
def test_resize_drag_target_follows_the_dragged_edge(
    dash, monkeypatch, mode, dx, dy, expect_rows_change, expect_cols_change
):
    from PyQt6.QtCore import QPoint

    dash._resize_mode = mode
    dash._resize_start_rows, dash._resize_start_cols = 2, 4
    dash._resize_start_geo = (0, 0, 400, 300)
    monkeypatch.setattr(dash, '_get_rows_at_height', lambda h: ('rows', h))
    monkeypatch.setattr(dash, '_get_cols_at_width', lambda w: ('cols', w))
    rows, cols = dash._resize_drag_target(QPoint(dx, dy))
    assert (rows != 2) is expect_rows_change and (cols != 4) is expect_cols_change
    if mode == 'bottom':
        assert rows == ('rows', 500)
    if mode == 'top':
        assert rows == ('rows', 100)
    if mode == 'left':
        assert cols == ('cols', 200)


@pytest.mark.parametrize(
    "top_anchored, x, y, cursor",
    [
        (True, 200, 9999, Qt.CursorShape.SizeVerCursor),
        (True, 1, 50, Qt.CursorShape.SizeHorCursor),
        (False, 200, 1, Qt.CursorShape.SizeVerCursor),
        (False, 200, 50, None),
    ],
)
def test_resize_cursor_on_the_draggable_edges(dash, monkeypatch, top_anchored, x, y, cursor):
    monkeypatch.setattr(dash, '_is_top_anchored', lambda: top_anchored)
    dash.unsetCursor()
    dash._update_resize_cursor(x, min(y, dash.height() - 1))
    if cursor is None:
        assert not dash.testAttribute(Qt.WidgetAttribute.WA_SetCursor)
    else:
        assert dash.cursor().shape() == cursor


def test_drag_move_reads_the_source_slot_from_the_drag_data(make_dashboard, qtbot):
    """Regression: the drag data was read through a freed temporary QByteArray (segfault)."""
    import gc
    from PyQt6.QtCore import QByteArray, QDataStream, QIODevice, QMimeData, QPointF
    from PyQt6.QtGui import QDragMoveEvent
    from ui.widgets.dashboard_button import MIME_TYPE

    dash = make_dashboard(buttons=OWN_BUTTONS)
    dash.show()
    data = QByteArray()
    QDataStream(data, QIODevice.OpenModeFlag.WriteOnly).writeInt32(0)
    mime = QMimeData()
    mime.setData(MIME_TYPE, data)
    target = by_slot(dash, 3)
    for _ in range(50):
        event = QDragMoveEvent(
            QPointF(target.geometry().center()).toPoint(),
            Qt.DropAction.MoveAction,
            mime,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        dash.dragMoveEvent(event)
        gc.collect()
        assert event.isAccepted()


# -- Glass UI ----------------------------------------------------------------


class FakeBlur:
    def __init__(self, region_fn, enabled):
        self.region_fn, self.states = region_fn, [enabled]

    def set_enabled(self, enabled):
        self.states.append(enabled)


@pytest.fixture
def captures(monkeypatch):
    from ui import dashboard as dash_mod

    calls = []

    def capture(target):
        calls.append(target)
        return None, None

    monkeypatch.setattr(dash_mod, 'capture_glass_background', capture)
    return calls


@pytest.fixture
def native_blur(monkeypatch):
    from ui import dashboard as dash_mod

    monkeypatch.setattr(dash_mod, 'is_native_wayland_blur_active', lambda: True)
    monkeypatch.setattr(dash_mod, 'is_compositor_blur_active', lambda: True)
    monkeypatch.setattr(
        dash_mod, 'attach_wayland_blur', lambda widget, region_fn, enabled=True: FakeBlur(region_fn, enabled)
    )


def exercise_glass(d):
    from PyQt6.QtCore import QPointF
    from PyQt6.QtGui import QMouseEvent

    d.show_near_tray()
    d.set_anim_progress(1.0)
    d._on_anim_finished()
    d._on_overlay_morph(1.0)
    d._refresh_glass_background()
    d._is_resizing_window = True
    d.mouseReleaseEvent(
        QMouseEvent(
            QEvent.Type.MouseButtonRelease,
            QPointF(1, 1),
            QPointF(1, 1),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
    )
    d._init_settings_widget(d.config)
    d._on_settings_saved({'appearance': {'glass_ui': True}})


@pytest.mark.parametrize('platform', ['linux', 'win32'])
def test_glass_without_native_blur(make_dashboard, captures, monkeypatch, platform):
    from ui import dashboard as dash_mod

    monkeypatch.setattr(dash_mod.sys, 'platform', platform)
    d = make_dashboard(appearance={'glass_ui': True})
    d.set_glass_ui(True)
    capturing = platform == 'win32'
    assert d._glass_ui is capturing and d._uses_glass_capture() is capturing
    exercise_glass(d)
    assert bool(captures) is capturing
    assert d._glass_refresh_timer.isActive() is capturing
    d.hide_instant()


def test_native_blur_never_captures_the_screen(make_dashboard, captures, native_blur):
    d = make_dashboard(appearance={'glass_ui': True})
    d.set_glass_ui(True)
    assert d._glass_ui is True and d._uses_glass_capture() is False
    exercise_glass(d)
    assert captures == [] and not d._glass_refresh_timer.isActive()
    assert 'rgba(20, 20, 20, 100)' in d.container.styleSheet()
    d.hide_instant()


def test_native_blur_region_and_state_follow_the_window(make_dashboard, native_blur):
    from PyQt6.QtGui import QResizeEvent, QShowEvent

    d = make_dashboard(appearance={'glass_ui': True})
    blur = d._wayland_blur
    assert blur.states[0] is True
    d.show()
    d.layout().activate()
    # Native blur means a staged dashboard, so the region is offset by its place on the stage.
    assert blur.region_fn() == (d.x() + 10, d.y() + 10, d.width() - 20, d.height() - 20, 12)
    resized = QResizeEvent(d.size(), d.size())
    for change in (
        lambda: d.set_anim_height(340),
        lambda: d.set_anim_width(520),
        lambda: d.resizeEvent(resized),
        lambda: d.showEvent(QShowEvent()),
    ):
        before = len(blur.states)
        change()
        assert len(blur.states) > before
    d.set_buttons(copy.deepcopy(BUTTONS), {'pages': 2, 'glass_ui': False})
    assert d._glass_ui is False and blur.states[-1] is False
    d.set_buttons(copy.deepcopy(BUTTONS), {'pages': 2, 'glass_ui': True})
    assert d._glass_ui is True and blur.states[-1] is True


@pytest.mark.parametrize('native, margin_alpha', [(False, 1), (True, 0)])
def test_margin_is_only_filled_where_clicks_would_fall_through(make_dashboard, monkeypatch, native, margin_alpha):
    from PyQt6.QtGui import QImage
    from PyQt6.QtCore import QPoint
    from PyQt6.QtWidgets import QWidget
    from ui import dashboard as dash_mod

    monkeypatch.setattr(dash_mod, 'is_native_wayland_blur_active', lambda: native)
    monkeypatch.setattr(dash_mod, 'attach_wayland_blur', lambda *a, **k: None)
    d = make_dashboard()
    d.resize(428, 246)
    image = QImage(d.size(), QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(0)
    d.render(image, QPoint(), flags=QWidget.RenderFlag(0))
    assert image.pixelColor(2, 2).alpha() == margin_alpha


@pytest.mark.parametrize('qt_platform, expected', [('xcb', (700, 500)), ('wayland', (7, 5))])
def test_resize_drag_measures_in_stable_coordinates(dash, monkeypatch, qt_platform, expected):
    from PyQt6.QtCore import QPointF
    from PyQt6.QtGui import QMouseEvent
    from PyQt6.QtWidgets import QApplication

    monkeypatch.setattr(QApplication, 'platformName', staticmethod(lambda: qt_platform))
    event = QMouseEvent(
        QEvent.Type.MouseMove,
        QPointF(7, 5),
        QPointF(700, 500),
        Qt.MouseButton.NoButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    point = dash._drag_position(event)
    assert (point.x(), point.y()) == expected


@pytest.mark.parametrize(
    'qt_platform, gnome, calls', [('xcb', False, [0.5]), ('xcb', True, []), ('wayland', False, [])]
)
def test_window_opacity_is_left_alone_on_wayland_and_gnome(dash, monkeypatch, qt_platform, gnome, calls):
    from PyQt6.QtWidgets import QApplication

    import ui.dashboard as dashboard_mod

    seen = []
    monkeypatch.setattr(dashboard_mod, 'is_gnome_wayland_session', lambda: gnome)
    monkeypatch.setattr(QApplication, 'platformName', staticmethod(lambda: qt_platform))
    monkeypatch.setattr(dash, 'setWindowOpacity', seen.append)
    dash.set_anim_progress(0.5)
    assert seen == calls


def test_a_level_grows_when_the_window_opens_and_when_the_page_changes(make_dashboard):
    lamp = {'type': 'switch', 'label': 'Lamp', 'row': 0, 'col': 0, 'span_y': 2}
    d = make_dashboard([{**lamp, 'entity_id': 'light.a'}, {**lamp, 'entity_id': 'light.b', 'page': 1}])
    for entity, go in (('light.a', d.show_near_tray), ('light.b', lambda: d.jump_to_page(1))):
        d.update_entity_state(entity, {'state': 'on', 'attributes': {'brightness': 150}})
        go()
        tile = by_entity(d, entity)
        assert tile.level and tile.entry_anim.state() == tile.entry_anim.State.Running


# -- Wayland stage -------------------------------------------------------------


class RecordedBlur:
    def __init__(self, window, region_fn, enabled):
        self.window, self.region_fn, self.enabled = window, region_fn, enabled

    def set_enabled(self, enabled):
        self.enabled = enabled


@pytest.fixture
def staged(make_dashboard, monkeypatch):
    """A dashboard as built on native Wayland with compositor blur."""
    import ui.dashboard as module

    monkeypatch.setattr(module, 'is_native_wayland_blur_active', lambda: True)
    monkeypatch.setattr(module, 'is_compositor_blur_active', lambda: True)
    monkeypatch.setattr(
        module, 'attach_wayland_blur', lambda window, fn, enabled=True: RecordedBlur(window, fn, enabled)
    )

    def _make(position='top', **appearance):
        d = make_dashboard(appearance={'tray_position': position, **appearance})
        return d, d._wayland_stage

    yield _make


def corner(d, stage, position):
    x = stage.width() - d.width() - 10
    return x, 10 if position == 'top' else stage.height() - d.height() - 10


def open_staged(d, qtbot):
    d.show_near_tray()
    qtbot.waitUntil(lambda: d.anim.state() == d.anim.State.Stopped and d.get_anim_progress() == 1.0)


def test_there_is_no_stage_without_native_wayland(dash):
    assert dash._wayland_stage is None and dash.isWindow()
    assert dash.windowFlags() & Qt.WindowType.FramelessWindowHint


def test_staged_dashboard_is_a_child_of_the_stage(staged):
    d, stage = staged(glass_ui=True)
    assert d.parentWidget() is stage and not d.isWindow()
    assert d.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    assert d._wayland_blur.window is stage
    d.setup_ui()
    assert d._wayland_stage is stage and d.parentWidget() is stage and not d.isWindow()


@pytest.mark.parametrize('position', ['top', 'bottom'])
def test_staged_dashboard_opens_in_the_tray_corner(staged, qtbot, position):
    d, stage = staged(position)
    open_staged(d, qtbot)
    assert stage.isVisible() and d.isVisible()
    assert (d.x(), d.y()) == corner(d, stage, position)
    assert stage.mask().boundingRect() == d.geometry()


@pytest.mark.parametrize('position, direction', [('top', -1), ('bottom', 1)])
def test_staged_dashboard_slides_from_the_tray_edge(staged, qtbot, position, direction):
    d, stage = staged(position)
    open_staged(d, qtbot)
    x, y = corner(d, stage, position)
    d.set_anim_progress(0.5)
    assert (d.x(), d.y()) == (x, y + 10 * direction)


def test_staged_blur_region_is_in_stage_coordinates(staged, qtbot):
    d, _ = staged()
    open_staged(d, qtbot)
    geo = d.container.geometry()
    assert d._wayland_blur.region_fn() == (d.x() + geo.x(), d.y() + geo.y(), geo.width(), geo.height(), 12)


def test_closing_a_staged_dashboard_hides_the_stage(staged, qtbot):
    d, stage = staged()
    open_staged(d, qtbot)
    d.close_animated()
    qtbot.waitUntil(lambda: not stage.isVisible())
    assert d.isHidden()
    open_staged(d, qtbot)
    d.hide_instant()
    assert d.isHidden() and not stage.isVisible()


@pytest.mark.parametrize('opener', ['show', 'show_for_assist'])
def test_every_way_of_showing_opens_the_stage(staged, opener):
    d, stage = staged('bottom')
    getattr(d, opener)()
    assert stage.isVisible() and d.isVisible()
    assert (d.x(), d.y()) == corner(d, stage, 'bottom')
    d.hide()
    assert not stage.isVisible()


@pytest.mark.parametrize('position', ['top', 'bottom'])
def test_stage_resize_snaps_the_dashboard_to_the_new_corner(staged, qtbot, position):
    d, stage = staged(position)
    open_staged(d, qtbot)
    stage.resize(700, 480)
    qtbot.waitUntil(lambda: (d.x(), d.y()) == corner(d, stage, position))


def test_stage_resize_leaves_a_resize_drag_alone(staged, qtbot):
    d, stage = staged()
    open_staged(d, qtbot)
    before = d.pos()
    d._is_resizing_window = True
    stage.resize(700, 480)
    d.on_stage_resized()
    assert d.pos() == before


def test_staged_dashboard_is_re_anchored_after_a_view_change(staged, qtbot):
    d, stage = staged('bottom')
    open_staged(d, qtbot)
    d.move(0, 0)
    d._reposition_after_morph()
    assert (d.x(), d.y()) == corner(d, stage, 'bottom')


def test_staged_resize_drag_measures_in_stage_coordinates(staged):
    from PyQt6.QtCore import QPointF
    from PyQt6.QtGui import QMouseEvent

    d, _ = staged()
    d.move(100, 40)
    event = QMouseEvent(
        QEvent.Type.MouseMove,
        QPointF(7, 5),
        QPointF(700, 500),
        Qt.MouseButton.NoButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    point = d._drag_position(event)
    assert (point.x(), point.y()) == (d.x() + 7, d.y() + 5)


@pytest.mark.parametrize('position', ['top', 'bottom'])
def test_notice_drawer_measures_room_inside_the_stage(staged, qtbot, position):
    d, stage = staged(position)
    open_staged(d, qtbot)
    drawer = d.notice_center.drawer
    spare = stage.height() - d.height() - 10
    # The 10px margin lies on the anchored side, so the spare room is all on the other.
    assert drawer.room_for(spare)
    assert not drawer.room_for(spare + 11)


@pytest.mark.parametrize('pinned, closes', [(False, 1), (True, 0)])
def test_staged_dashboard_hides_when_the_stage_loses_focus(staged, qtbot, monkeypatch, pinned, closes):
    from PyQt6.QtCore import QCoreApplication

    d, stage = staged(pin_window=pinned)
    open_staged(d, qtbot)
    calls = []
    monkeypatch.setattr(d, 'close_animated', lambda: calls.append(1))
    monkeypatch.setattr(d, 'isActiveWindow', lambda: False)
    QCoreApplication.sendEvent(stage, QEvent(QEvent.Type.ActivationChange))
    qtbot.wait(150)
    assert len(calls) == closes


def test_window_lookups_from_inside_the_stage_reach_the_dashboard(staged):
    d, stage = staged()
    window = d.buttons[0].window()
    assert window is stage
    assert window._entity_states is d._entity_states
    assert window.show_toast == d.show_toast


def test_staged_view_heights_are_capped_by_the_stage(staged, qtbot, monkeypatch):
    d, stage = staged('bottom')
    d._init_settings_widget(d.config)
    open_staged(d, qtbot)
    stage.resize(800, 500)
    monkeypatch.setattr(d.settings_widget, 'get_content_height', lambda: 2000)
    monkeypatch.setattr(d.settings_widget, 'get_max_content_height', lambda: 2000)
    monkeypatch.setattr(d.edit_widget, 'get_content_height', lambda: 2000)
    assert d._settings_view_height() == 450
    assert d._edit_view_height() == 475
    d.show_settings()
    assert d._settings_locked_height == 450


def test_dashboard_on_kwin_uses_compositor_blur(make_dashboard, monkeypatch):
    from ui import dashboard as dash_mod

    attached = []

    class Recorded:
        def __init__(self, w, fn, enabled=True):
            self.enabled = enabled
            attached.append((w, fn, enabled))

        def set_enabled(self, enabled):
            self.enabled = enabled

    monkeypatch.setattr(dash_mod, "is_compositor_blur_active", lambda: True)
    monkeypatch.setattr(dash_mod, "attach_kwin_blur", Recorded)
    d = make_dashboard(appearance={"glass_ui": True})
    d.set_glass_ui(True)
    assert d._wayland_stage is None
    assert d._glass_ui is True and d._uses_glass_capture() is False
    assert attached and attached[-1][0] is d
    assert d._wayland_blur.enabled is True
    x, y, w, h, r = attached[-1][1]()
    geo = d.container.geometry()
    assert (x, y, w, h, r) == (geo.x(), geo.y(), geo.width(), geo.height(), 12)


# --- offline tiles ---


def shown_on(tile):
    labels = (tile.value_label, tile.name_label, tile.state_label)
    return tile.styleSheet(), [None if w.isHidden() else w.text() for w in labels]


@pytest.mark.parametrize(
    "extra",
    [
        {'type': 'switch'},
        {'type': 'widget', 'display_style': 'gauge'},
        {'type': 'media_player'},
        {'type': 'climate'},
        {'type': 'weather'},
        {'type': 'calendar'},
        {'type': 'camera'},
        {'type': 'sun'},
        {'type': 'lock'},
        {'type': 'timer'},
        {'type': 'person'},
        {'type': 'humidifier'},
    ],
    ids=lambda extra: extra['type'],
)
def test_unavailable_entity_shows_the_offline_look_until_it_is_back(make_dashboard, extra):
    d = make_dashboard([{'entity_id': 'x.y', 'label': 'Thing', 'row': 0, 'col': 0, **extra}])
    tile = by_entity(d, 'x.y')
    d.update_entity_state('x.y', {'state': 'off', 'attributes': {}})
    before = shown_on(tile)

    d.update_entity_state('x.y', {'state': 'unavailable', 'attributes': {}})
    assert shown_on(tile) != before
    assert shown_on(tile)[1][1:] == ['Thing', 'Offline'] and 'background: transparent' in tile.styleSheet()
    tile.grab()

    d.update_entity_state('x.y', {'state': 'off', 'attributes': {}})
    assert shown_on(tile) == before


def test_lost_connection_marks_every_home_assistant_tile(make_dashboard):
    pin = {'type': 'pin_window', 'row': 0, 'col': 3}
    d = make_dashboard([*BUTTONS, pin])
    d.set_connection_lost(True)
    assert {b.config['type']: b.offline for b in d.buttons if b.config} == {
        'switch': True,
        'widget': True,
        'pin_window': False,
    }
    d.set_buttons(copy.deepcopy([BUTTONS[2] | {'page': 0}]), APPEARANCE)  # tiles built while offline
    assert by_entity(d, 'script.go').offline
    d.set_connection_lost(False)
    assert not any(b.offline for b in d.buttons)


# --- settings and editor on a small screen ---


@pytest.fixture
def forms(make_dashboard, qtbot, monkeypatch):
    """A dashboard with Settings and the editor; call it to open one and wait for the animation."""
    d = make_dashboard()
    d._init_settings_widget(d.config)
    d.show()

    def _open(show, room):
        monkeypatch.setattr(d, '_room_height', lambda: room)
        show()
        qtbot.waitUntil(lambda: not d._animation_timer.isActive(), timeout=3000)
        QApplication.processEvents()
        return d.stack_widget.currentWidget()

    _open.dash = d
    return _open


def wheel_down(widget) -> bool:
    """Turn the wheel over a widget; False if it left the event for its parent."""
    pos = QPointF(widget.rect().center())
    down = QPoint(0, -120)
    event = QWheelEvent(
        pos,
        QPointF(widget.mapToGlobal(pos.toPoint())),
        QPoint(),
        down,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    QApplication.sendEvent(widget, event)
    return event.isAccepted()


@pytest.mark.parametrize("view", ['settings', 'editor'])
def test_forms_scroll_only_when_the_screen_is_too_short(forms, view):
    d = forms.dash
    show = d.show_settings if view == 'settings' else lambda: d.show_edit_button(0, dict(BUTTONS[0]))
    combo = d.settings_widget.theme_combo if view == 'settings' else d.edit_widget.type_combo

    area = forms(show, 3000)
    assert not area.can_scroll()
    forms(lambda: d.transition_to('grid'), 3000)

    area = forms(show, 340)
    assert area.can_scroll() and area.verticalScrollBar().isVisible()
    chosen = combo.currentIndex()
    assert not wheel_down(combo) and combo.currentIndex() == chosen  # scrolling past a list must not change it
    wheel_down(area.viewport())
    assert area.verticalScrollBar().value() > 0


def test_switching_type_on_a_short_screen_gives_the_new_fields_room(forms, qtbot):
    d = forms.dash
    forms(lambda: d.show_edit_button(0, dict(BUTTONS[1])), 340)
    e = d.edit_widget
    before = e.height()
    e.type_combo.setCurrentIndex([kind[1] for kind in e.TYPE_DEFINITIONS].index('3d_printer'))
    qtbot.waitUntil(lambda: e.height() > before, timeout=2000)
    assert e.height() >= e.sizeHint().height()


def test_editor_has_room_for_a_tile_with_more_fields_than_the_last_one(forms):
    d = forms.dash
    e = d.edit_widget
    forms(lambda: d.show_edit_button(0, {'type': 'switch', 'entity_id': 'light.a'}), 3000)
    before = e.height()
    forms(lambda: d.transition_to('grid'), 3000)
    gauge = {'type': 'widget', 'entity_id': 'sensor.a', 'display_style': 'gauge'}
    forms(lambda: d.show_edit_button(0, gauge), 3000)
    assert e.height() > before
    assert e.height() >= e.sizeHint().height()


def test_back_drops_unsaved_settings(forms):
    d = forms.dash
    w = d.settings_widget
    saved = w.theme_combo.currentIndex()
    forms(d.show_settings, 3000)
    w.theme_combo.setCurrentIndex((saved + 1) % w.theme_combo.count())
    w.language_combo.setCurrentIndex(w._language_codes.index('de'))
    assert current_language() == 'de'

    w.back_btn.click()
    assert w.theme_combo.currentIndex() == saved
    assert current_language() == 'en'
    assert w._language_restart_note.isHidden()


def test_saved_settings_survive_leaving(forms):
    d = forms.dash
    w = d.settings_widget
    forms(d.show_settings, 3000)
    w.theme_combo.setCurrentIndex(1)
    w.save_settings()
    assert d.config['appearance']['theme'] == 'light'
    assert w.theme_combo.currentIndex() == 1


def test_editor_title_says_what_it_does(forms):
    d = forms.dash
    forms(lambda: d.show_edit_button(1, {}), 3000)
    assert d.edit_widget.title_label.text() == t('button_editor.title_add')
    forms(lambda: d.transition_to('grid'), 3000)
    forms(lambda: d.show_edit_button(0, dict(BUTTONS[0])), 3000)
    assert d.edit_widget.title_label.text() == t('button_editor.title_edit')


def test_connect_screen_takes_the_place_of_the_grid(dash, qtbot):
    dash.show()
    dash.show_connect_screen(True, 'http://10.0.0.5:8123')
    screen = dash.connect_screen
    assert screen.isVisible() and not dash.grid_widget.isVisible()
    assert screen.address.text() == 'http://10.0.0.5:8123'
    assert not dash._only_grid_shown()
    screen.show_waiting()
    dash.show_connect_screen(True)  # another setting was saved meanwhile
    assert 'browser window' in screen.message.text()
    dash.show_connect_screen(False)
    assert not screen.isVisible() and dash.grid_widget.isVisible() and dash._only_grid_shown()


def test_page_keys_and_escape(dash, monkeypatch):
    dash.show()

    def press(key):
        dash.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier))

    press(Qt.Key.Key_PageDown)
    assert dash._current_page == 1
    press(Qt.Key.Key_PageDown)  # there is no third page
    assert dash._current_page == 1
    press(Qt.Key.Key_PageUp)
    assert dash._current_page == 0

    closed = []
    monkeypatch.setattr(dash, 'close_animated', lambda: closed.append(True))
    dash._init_settings_widget(dash.config)
    dash.show_settings()
    press(Qt.Key.Key_PageDown)  # scrolls there, and must not change the page behind it
    assert dash._current_page == 0
    press(Qt.Key.Key_Escape)
    assert dash._current_view != 'settings' and closed == []


# --- calendar tiles ---


@pytest.fixture
def clock(monkeypatch):
    """The clock that the calendar tiles read, at noon."""
    now = [datetime(2026, 12, 28, 12).astimezone()]
    monkeypatch.setattr(calendar_text, 'local_now', lambda: now[0])
    for module in (tile_text, calendar_text):
        monkeypatch.setattr(module, 'clock', lambda local: local.strftime('%H:%M'))
    return now


def event(title, start, hours, day=28):
    start = datetime(2026, 12, day, start).astimezone()
    return {'summary': title, 'start': start.isoformat(), 'end': (start + timedelta(hours=hours)).isoformat()}


def calendar(make_dashboard, *events, **extra):
    config = {'type': 'calendar', 'entity_id': 'calendar.x', 'label': 'Family', 'row': 0, 'col': 0, **extra}
    d = make_dashboard([config])
    d.update_entity_state('calendar.x', {'state': 'on', 'attributes': {}})  # as it also is on a day off
    if events:
        d.set_events('calendar.x', events)
    return d, by_entity(d, 'calendar.x')


def says(tile):
    assert not tile.grab().isNull()
    return tile.headline[0], tile.name_label.text(), '' if tile.state_label.isHidden() else tile.state_label.text()


@pytest.mark.parametrize(
    "span,before,during",
    [
        ((1, 1), ('', 'Family', '14:00'), ('', 'Family', 'Until 15:00')),
        ((2, 1), ('', 'Family', '14:00 Dentist'), ('', 'Family', 'Dentist until 15:00')),
        ((1, 2), ('14:00', 'Family', 'Dentist'), ('Now', 'Family', 'Until 15:00')),
        ((2, 2), ('14:00', 'Dentist', 'Then 18:00 Dinner'), ('Now', 'Dentist', 'Until 15:00')),
    ],
)
def test_calendar_tile_at_every_size(make_dashboard, clock, span, before, during):
    d, tile = calendar(make_dashboard, event('Dentist', 14, 1), event('Dinner', 18, 2), span_x=span[0], span_y=span[1])
    assert says(tile) == before and tile._state == 'off' and tile.date == '28'
    clock[0] += timedelta(hours=2)
    d._on_minute()
    assert says(tile) == during and tile._state == 'on'
    clock[0] += timedelta(hours=12)  # a new day
    d._on_minute()
    assert tile._state == 'off' and tile.date == '29'


def test_calendar_tile_keeps_its_events_when_new_ones_cannot_be_had(make_dashboard, clock):
    d, tile = calendar(make_dashboard)
    d.set_events('calendar.x', None)
    assert says(tile)[2] == '--'
    d.set_events('calendar.x', [event('Dentist', 14, 1)])
    d.set_events('calendar.x', None)
    assert says(tile)[2] == '14:00'
    d.set_events('calendar.x', [])
    assert says(tile)[2] == 'Free'


@pytest.mark.parametrize("lost", [True, False])
def test_calendar_tile_stays_offline_as_time_passes(make_dashboard, clock, lost):
    d, tile = calendar(make_dashboard, event('Dentist', 14, 1))
    if lost:
        d.set_connection_lost(True)
    else:
        d.update_entity_state('calendar.x', {'state': 'unavailable', 'attributes': {}})
    clock[0] += timedelta(hours=2)
    d._on_minute()
    d.set_events('calendar.x', [event('Dentist', 14, 1)])
    assert says(tile)[2] == 'Offline' and tile.date == '' and 'background: transparent' in tile.styleSheet()


def test_calendar_tile_finds_its_events_in_the_window_that_hosts_the_dashboard(make_dashboard, clock, qtbot):
    d, tile = calendar(make_dashboard, event('Dentist', 14, 1))
    stage = WaylandStageWindow(d)  # as with frosted glass on Wayland
    qtbot.addWidget(stage)
    d._on_minute()
    assert tile.window() is stage and says(tile)[2] == '14:00'


def test_day_line_is_for_wide_tiles_that_ask_for_it(make_dashboard, clock):
    for extra, shown in (({}, False), ({'day_line': True}, False), ({'day_line': True, 'span_x': 2}, True)):
        _, tile = calendar(make_dashboard, event('Dentist', 18, 3), **extra)
        assert (tile.day_line == (0.5, ((0.75, 0.875),))) is shown and (tile.day_line is None) is not shown
        assert not tile.grab().isNull()


def test_an_icon_of_your_own_has_no_date_on_it(make_dashboard, clock):
    _, tile = calendar(make_dashboard, event('Dentist', 14, 1), icon='trash-can')
    assert tile.date == '' and not tile.grab().isNull()
    d, tile = calendar(make_dashboard, event('Dentist', 14, 1))
    d.set_connection_lost(True)
    assert tile.date == '' and says(tile)[2] == 'Offline'


def test_calendars_are_looked_at_every_minute_while_the_dashboard_is_shown(make_dashboard, clock):
    d, _ = calendar(make_dashboard)
    asked = []
    d.calendar_events_requested.connect(asked.append)
    assert not d._minute_timer.isActive()
    d.show()
    assert asked == ['calendar.x'] and 0 < d._minute_timer.interval() <= 60_000 and d._minute_timer.isActive()
    d._minute_timer.timeout.emit()
    assert len(asked) == 2 and d._minute_timer.isActive()
    d.set_connection_lost(True)
    d._on_minute()
    assert len(asked) == 2
    d.hide()
    assert not d._minute_timer.isActive()
