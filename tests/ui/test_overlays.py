from datetime import datetime, timedelta, timezone

import pytest
from PyQt6.QtCore import QEvent, Qt, QRect, QPoint, QPointF
from PyQt6.QtGui import QColor, QMouseEvent, QPixmap, QWheelEvent

from core.localization_manager import init_localization
from ui import motion
from ui.visuals.dashboard_effects import BORDER_EFFECTS
from ui.widgets import calendar_text
from ui.widgets import overlays as ov
from ui.widgets.overlays import (
    BaseOverlay,
    CalendarOverlay,
    DimmerOverlay,
    NumberOverlay,
    ClimateOverlay,
    PrinterOverlay,
    SpeakerOverlay,
    WeatherOverlay,
    CameraOverlay,
    MowerOverlay,
    VacuumOverlay,
    AlarmOverlay,
)

START = QRect(10, 10, 90, 80)
TARGET = QRect(10, 10, 320, 220)
WIDE = QRect(10, 10, 520, 200)


@pytest.fixture(autouse=True)
def fast_animations(monkeypatch):
    for name in ('OPEN', 'CHANGE', 'TOUCH'):
        monkeypatch.setattr(motion, name, 20)
    monkeypatch.setattr(motion, 'GLOW', 40)


def add(qtbot, widget):
    qtbot.addWidget(widget)
    return widget


def settle(qtbot, o):
    qtbot.waitUntil(lambda: o.get_content_opacity() >= 1.0, timeout=5000)
    assert not o.grab().isNull()


def click(qtbot, o, rect):
    qtbot.mouseClick(o, Qt.MouseButton.LeftButton, pos=rect.center())


@pytest.mark.parametrize("color,light", [("#2d2d2d", False), ("#f0f0f0", True), ("#8c8c8c", False), ("#909090", True)])
def test_light_background_threshold_and_fg_color(qtbot, color, light):
    o = add(qtbot, BaseOverlay())
    o._base_color = QColor(color)
    assert o._is_light_bg() is light
    assert o._fg_color(100).red() == (0 if light else 255)
    assert o._fg_color(100).alpha() == 100


def test_morph_progress_interpolates_geometry_and_emits(qtbot):
    o = add(qtbot, BaseOverlay())
    o._start_geom = QRect(0, 0, 100, 100)
    o._target_geom = QRect(100, 200, 300, 400)
    seen = []
    o.morph_changed.connect(seen.append)
    o.set_morph_progress(0.5)
    assert o.geometry() == QRect(50, 100, 200, 250)
    assert seen == [0.5]


def test_open_then_close_cycle_emits_finished_and_hides(qtbot):
    o = add(qtbot, DimmerOverlay())
    o.start_morph(START, TARGET, {'state': 'on'}, "Lamp")
    assert o.isVisible()
    settle(qtbot, o)
    assert o.geometry() == TARGET
    with qtbot.waitSignal(o.finished, timeout=5000):
        o.close_morph()
    assert o.isHidden()
    assert o._is_closing is True


def test_close_fade_applies_only_while_closing_near_start(qtbot):
    class P:
        opacity = None

        def setOpacity(self, v):
            self.opacity = v

    o = add(qtbot, BaseOverlay())
    p = P()
    o._draw_close_fade(p)
    assert p.opacity is None
    o._is_closing = True
    o._morph_progress = ov.CLOSE_FADE_START / 4
    o._draw_close_fade(p)
    assert p.opacity == pytest.approx(0.5)


@pytest.mark.parametrize("effect", [*BORDER_EFFECTS, "None"])
def test_border_effects_render_while_opening(qtbot, effect):
    o = add(qtbot, DimmerOverlay())
    o.set_border_effect(effect)
    o.start_morph(START, TARGET, {'state': 'on'}, "x")
    o.set_border_progress(0.9)
    assert not o.grab().isNull()
    assert o.get_border_progress() == 0.9


FULL_LIGHT = {
    'supported_color_modes': ['color_temp', 'hs'],
    'min_color_temp_kelvin': 2000,
    'max_color_temp_kelvin': 6000,
}


def open_light(qtbot, state='on', tile_type='switch', **attrs):
    o = add(qtbot, DimmerOverlay())
    o.start_morph(START, TARGET, {'state': state, 'attributes': attrs}, "Lamp", tile_type=tile_type)
    settle(qtbot, o)
    got = []
    o.value_changed.connect(lambda name, value: got.append((name, value)))
    return o, got


def slide(qtbot, o, name, part):
    """Press on a slider at 0 to 1 and let go."""
    track = o._tracks[name]
    x = round(track.x() + ov.KNOB + part * (track.width() - 2 * ov.KNOB))
    qtbot.mousePress(o, Qt.MouseButton.LeftButton, pos=QPoint(x, track.center().y()))
    qtbot.mouseRelease(o, Qt.MouseButton.LeftButton, pos=QPoint(x, track.center().y()))
    assert not o.grab().isNull()


@pytest.mark.parametrize(
    "state,attrs,parts",
    [
        ('on', {'supported_color_modes': ['onoff'], 'color_mode': 'onoff'}, {}),
        ('on', {'brightness': 51, 'supported_color_modes': ['brightness']}, {'level': 0.2}),
        ('off', FULL_LIGHT, {'level': 0.0, 'warmth': None, 'hue': None}),
        (
            'on',  # Home Assistant gives the nearest colour of a white too
            {
                **FULL_LIGHT,
                'brightness': 255,
                'color_mode': 'color_temp',
                'color_temp_kelvin': 3000,
                'hs_color': [28, 60],
            },
            {'level': 1.0, 'warmth': 0.25, 'hue': None},
        ),
        (
            'on',
            {**FULL_LIGHT, 'brightness': 255, 'color_mode': 'hs', 'color_temp_kelvin': None, 'hs_color': [180, 100]},
            {'level': 1.0, 'warmth': None, 'hue': 0.5},
        ),
        ('on', {'supported_color_modes': ['rgb'], 'color_mode': 'rgb', 'hs_color': [0, 0]}, {'level': 1.0, 'hue': 0.0}),
        ('on', {'supported_color_modes': None}, {'level': 1.0}),
        ('unavailable', {}, {}),
    ],
)
def test_a_light_shows_only_what_it_can_do(qtbot, state, attrs, parts):
    o, _ = open_light(qtbot, state, **attrs)
    assert o._parts == parts and list(o._tracks) == list(parts)
    assert o._btn_power.isNull() is (state == 'unavailable')


@pytest.mark.parametrize("language", ['en', 'he'])
def test_light_sliders_give_home_assistant_its_own_units(qtbot, language):
    init_localization(language)
    try:
        o, got = open_light(qtbot, **FULL_LIGHT, brightness=255, color_mode='color_temp', color_temp_kelvin=2000)
        near, far = (1.0, 0.0) if language == 'he' else (0.0, 1.0)
        slide(qtbot, o, 'level', near)
        assert got.pop() == ('level', 0) and not o._on
        slide(qtbot, o, 'level', far)
        assert got.pop() == ('level', 100) and o._on
        slide(qtbot, o, 'warmth', far)
        assert got.pop() == ('warmth', 6000)
        slide(qtbot, o, 'hue', near)
        assert got.pop() == ('hue', [0, 100])
        assert (o._parts['warmth'], o._parts['hue']) == (None, 0.0)  # white or a colour, not both
        assert o.isVisible() and not o._is_closing  # it can be set once more
    finally:
        init_localization('en')


def test_a_light_without_warmth_can_go_back_to_white(qtbot):
    o, got = open_light(qtbot, supported_color_modes=['rgb'], color_mode='rgb', hs_color=[120, 100])
    slide(qtbot, o, 'hue', 0.02)
    slide(qtbot, o, 'hue', 1.0)
    assert got == [('hue', [0, 0]), ('hue', [360, 100])]


def test_light_keeps_what_was_just_set_until_home_assistant_has_it(qtbot):
    o, _ = open_light(qtbot, brightness=255)
    slide(qtbot, o, 'level', 0.5)
    level = o._parts['level']
    o._own_timer.timeout.emit()
    assert o._parts['level'] == level  # nothing came in: a slow one is not set back
    slide(qtbot, o, 'level', 0.5)
    o.update_state({'state': 'on', 'attributes': {'brightness': 230}})
    assert o._parts['level'] == level  # on the way
    o._own_timer.timeout.emit()
    assert o._parts['level'] == 0.9


@pytest.mark.parametrize("tile_type,state", [('switch', 'on'), ('curtain', 'open')])
def test_device_that_goes_offline_under_the_mouse(qtbot, tile_type, state):
    o, got = open_light(qtbot, state, tile_type, **FULL_LIGHT, brightness=255)
    pos = o._tracks['level'].center()
    qtbot.mousePress(o, Qt.MouseButton.LeftButton, pos=pos)
    o.update_state({'state': 'unavailable', 'attributes': {}})
    assert not o.grab().isNull() and o._parts == {}
    got.clear()
    o.mouseMoveEvent(
        QMouseEvent(
            QEvent.Type.MouseMove,
            QPointF(pos),
            Qt.MouseButton.NoButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
    )
    qtbot.mouseRelease(o, Qt.MouseButton.LeftButton, pos=pos)
    o._own_timer.timeout.emit()
    assert got == []
    o.update_state({'state': state, 'attributes': {'brightness': 51, 'current_position': 20}})
    assert o._parts == {'level': 0.2}


def still(qtbot, o):
    anims = (o._glide_anim, o._grip_anim)
    qtbot.waitUntil(lambda: all(a.state() == a.State.Stopped for a in anims), timeout=5000)


def move(o, x, y):
    left, none = Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton
    pos = QPointF(x, y)
    o.mouseMoveEvent(QMouseEvent(QEvent.Type.MouseMove, pos, none, left, Qt.KeyboardModifier.NoModifier))


@pytest.mark.parametrize("language", ['en', 'he'])
def test_knob_glides_to_a_click_and_then_keeps_up_with_the_mouse(qtbot, language):
    init_localization(language)
    try:
        o, _ = open_light(qtbot, brightness=0)
        track = QRect(o._tracks['level'])
        assert o._shown_part('level') == 0.0
        far = track.x() if language == 'he' else track.right()
        qtbot.mousePress(o, Qt.MouseButton.LeftButton, pos=QPoint(far, track.center().y()))
        assert o._parts['level'] == 1.0 and o._shown_part('level') < 0.5  # on its way
        still(qtbot, o)
        assert o._grip_of('level') == 1.0
        for x in range(track.x(), track.right(), 25):
            move(o, x, track.center().y())
            assert o._shown_part('level') == o._parts['level'] == o._part_at(track, x)
        assert not o.grab().isNull() and o._tracks['level'] == track  # what reacts to the mouse doesn't grow
        qtbot.mouseRelease(o, Qt.MouseButton.LeftButton, pos=track.center())
        still(qtbot, o)
        assert o._grip_of('level') == 0.0
    finally:
        init_localization('en')


def test_closing_a_card_lets_go_of_its_slider(qtbot):
    left = Qt.MouseButton.LeftButton
    for o, got, track in (
        (light := open_light(qtbot, brightness=128)) + (light[0]._tracks['level'],),
        (number := open_number(qtbot)) + (number[0]._slider,),
    ):
        pos = track.center()
        qtbot.mousePress(o, left, pos=pos)
        targets = getattr(o, '_targets', None)
        got.clear()
        o.close_morph()  # Escape
        for painted in (False, True):
            if painted:
                o.grab()
            move(o, pos.x() + 40, pos.y())
            qtbot.mouseRelease(o, left, pos=pos)
            qtbot.mousePress(o, left, pos=pos)
        assert got == [] and not o.sliding and getattr(o, '_targets', None) == targets


def test_second_drag_starts_where_the_knob_is(qtbot):
    o, _ = open_light(qtbot, brightness=0)
    slide(qtbot, o, 'level', 0.1)
    o._own_timer.timeout.emit()
    o.update_state({'state': 'on', 'attributes': {'brightness': 255}})
    o._own_timer.timeout.emit()
    still(qtbot, o)
    qtbot.mousePress(o, Qt.MouseButton.LeftButton, pos=o._tracks['level'].center())
    assert o._parts['level'] < 0.6 and o._shown_part('level') > 0.9


def test_fan_goes_to_the_nearest_of_its_speeds(qtbot):
    o, got = open_light(qtbot, 'on', 'fan', percentage=33, percentage_step=100 / 3)
    track = o._tracks['level']
    for part, percent in ((0.6, 66), (0.98, 100), (0.4, 33), (0.1, 0)):  # not 67: that would be the third speed
        got.clear()
        slide(qtbot, o, 'level', part)
        assert got == [('level', percent)] and o._parts['level'] == percent / 100
        assert o._on is (percent > 0)
    qtbot.mousePress(o, Qt.MouseButton.LeftButton, pos=track.center())
    still(qtbot, o)
    assert o._shown_part('level') == o._part_at(track, track.center().x())  # the knob is under the mouse


def test_fan_without_speeds_has_only_its_power_button(qtbot):
    o, _ = open_light(qtbot, 'on', 'fan')
    assert not o._tracks and not o._btn_power.isNull() and o._states()[0] == 'On'


def test_next_light_opens_at_rest(qtbot):
    o, _ = open_light(qtbot, brightness=255)
    pos = o._tracks['level'].center() - QPoint(100, 0)
    qtbot.mousePress(o, Qt.MouseButton.LeftButton, pos=pos)
    o.start_morph(START, TARGET, {'state': 'on', 'attributes': {'brightness': 51}}, "Other")
    assert o._shown_part('level') == 0.2 and o._grip_of('level') == 0.0 and not o.sliding


def test_slider_glides_to_what_home_assistant_reports(qtbot):
    o, _ = open_light(qtbot, brightness=255)
    o.update_state({'state': 'on', 'attributes': {'brightness': 51}})
    assert o._parts['level'] == 0.2 and o._shown_part('level') > 0.5
    still(qtbot, o)
    assert o._shown_part('level') == 0.2


def test_number_knob_is_under_the_mouse_and_settles_on_a_step(qtbot):
    o, got = open_number(qtbot, max=4)
    track = o._slider
    qtbot.mousePress(o, Qt.MouseButton.LeftButton, pos=track.center() + QPoint(20, 0))
    still(qtbot, o)
    held = o._shown_part('value')
    assert held > 0.5 and o._targets == (2.0,)
    qtbot.mouseRelease(o, Qt.MouseButton.LeftButton, pos=track.center() + QPoint(20, 0))
    still(qtbot, o)
    assert o._shown_part('value') == 0.5 and got == [(2.0,)]


def pixel_at_knob(o, name):
    track = o._tracks[name]
    x = track.x() + ov.KNOB + o._shown_part(name) * (track.width() - 2 * ov.KNOB)
    return o.grab().toImage().pixelColor(round(x), track.center().y())


def test_held_knob_has_the_colour_that_is_sent(qtbot):
    o, got = open_light(qtbot, supported_color_modes=['hs'], color_mode='hs', hs_color=[0, 100])
    track = o._tracks['hue']
    qtbot.mousePress(o, Qt.MouseButton.LeftButton, pos=track.center())
    still(qtbot, o)
    hue, saturation = got[-1][1]
    shown = pixel_at_knob(o, 'hue')
    assert saturation == 100 and abs(shown.hue() - hue) <= 1 and shown.saturation() == 255 and shown.value() == 255
    image = o.grab().toImage()
    quiet = image.pixelColor(track.right() - 30, track.center().y())
    assert quiet.saturation() < 130  # far from the knob nothing changes
    move(o, track.x(), track.center().y())
    assert got[-1] == ('hue', [0, 0]) and pixel_at_knob(o, 'hue').name() == '#ffffff'


def test_colour_of_white_light():
    whites = [ov.white_of(kelvin) for kelvin in range(1500, 10001, 250)]
    assert all(a.blue() <= b.blue() for a, b in zip(whites, whites[1:], strict=False))
    candle, day = ov.white_of(2000), ov.white_of(6500)
    assert candle.red() == 255 and candle.red() > candle.green() > candle.blue()
    assert min(day.getRgb()) >= 245


def test_a_number_that_goes_offline_under_the_mouse(qtbot):
    o, got = open_number(qtbot)
    pos = o._slider.center()
    qtbot.mousePress(o, Qt.MouseButton.LeftButton, pos=pos)
    o.update_state({'state': 'unavailable', 'attributes': {}})
    assert not o.grab().isNull()
    qtbot.mouseRelease(o, Qt.MouseButton.LeftButton, pos=pos)
    o._own_target_timer.timeout.emit()
    assert not o.grab().isNull() and all(len(value) == 1 for value in got)


def test_power_button(qtbot):
    o, _ = open_light(qtbot, brightness=255)
    got = []
    o.power_changed.connect(got.append)
    slide(qtbot, o, 'level', 0.5)
    click(qtbot, o, o._btn_power)
    o.update_state({'state': 'off', 'attributes': {}})
    assert not o._on and o._states() == ('Off',)
    click(qtbot, o, o._btn_power)
    o.update_state({'state': 'on', 'attributes': {'brightness': 128}})
    assert got == [False, True] and o._states()[0] == 'On · 50%'


@pytest.mark.parametrize(
    "tile_type,state,attrs,text,value",
    [
        ('curtain', 'open', {'current_position': 70}, 'Open · 70%', 100),
        ('curtain', 'closed', {}, 'Closed', 100),
        ('fan', 'on', {'percentage': 40, 'percentage_step': 1.0}, 'On · 40%', 100),
        ('fan', 'off', {'percentage': 0, 'percentage_step': 100 / 3}, 'Off', 100),
        ('fan', 'on', {'percentage': None}, 'On', 100),  # it runs a preset
    ],
)
def test_cover_and_fan_have_one_slider(qtbot, tile_type, state, attrs, text, value):
    o, got = open_light(qtbot, state, tile_type, **attrs)
    assert o._states()[0] == text and list(o._tracks) == ['level'] and o._btn_power.isNull() is (tile_type != 'fan')
    slide(qtbot, o, 'level', 1.0)
    assert got == [('level', value)]


EVERYTHING = 1 | 4 | 16 | 32 | 128 | 2048 | 4096 | 16384
SONG = {'media_title': 'Evening Light', 'media_artist': 'Nova'}
PREVIOUS, PLAY, PAUSE, STOP, NEXT = (
    f'media_{name}' for name in ('previous_track', 'play', 'pause', 'stop', 'next_track')
)


def open_speaker(qtbot, state='playing', cover=None, config=None, target=WIDE, **attrs):
    o = add(qtbot, SpeakerOverlay())
    attrs = {'supported_features': EVERYTHING, 'volume_level': 0.4, **attrs}
    o.start_morph(START, target, {'state': state, 'attributes': attrs}, "Kitchen", config=config, cover=cover)
    settle(qtbot, o)
    got = []
    o.command_requested.connect(lambda service, data: got.append((service, data)))
    return o, got


def picture():
    pixmap = QPixmap(60, 60)
    pixmap.fill(QColor('red'))
    return pixmap


@pytest.mark.parametrize("language", ['en', 'he'])
@pytest.mark.parametrize(
    "state,features,services",
    [
        ('playing', EVERYTHING, [PREVIOUS, PAUSE, NEXT]),
        ('playing', 4096, [STOP]),  # a radio stream
        ('paused', EVERYTHING, [PREVIOUS, PLAY, NEXT]),
        ('idle', EVERYTHING, [PLAY]),
        ('off', EVERYTHING, ['turn_on']),
        ('off', 16384, [PLAY]),
        ('playing', 0, []),
        ('unavailable', EVERYTHING, []),
    ],
)
def test_speaker_has_the_buttons_it_can_use_from_left_to_right(qtbot, language, state, features, services):
    init_localization(language)
    try:
        o, got = open_speaker(qtbot, state, supported_features=features)
        for rect, _ in sorted(o._buttons, key=lambda button: button[0].x()):
            click(qtbot, o, rect)
        assert got == [(service, {}) for service in services]
        assert ('level' in o._tracks) is (state not in ('off', 'unavailable') and features == EVERYTHING)
    finally:
        init_localization('en')


def test_speaker_volume_counts_when_it_is_let_go(qtbot):
    o, got = open_speaker(qtbot)
    track = o._tracks['level']
    qtbot.mousePress(o, Qt.MouseButton.LeftButton, pos=track.center())
    assert got == [] and o._parts['level'] == pytest.approx(0.5, abs=0.02)
    qtbot.mouseRelease(o, Qt.MouseButton.LeftButton, pos=track.center())
    assert got == [('volume_set', {'volume_level': 0.5})]
    o.update_state({'state': 'playing', 'attributes': {'supported_features': EVERYTHING, 'volume_level': 0.4}})
    assert o._parts['level'] == pytest.approx(0.5, abs=0.02)  # Home Assistant is a moment behind
    qtbot.mousePress(o, Qt.MouseButton.LeftButton, pos=QPoint(track.right() - 2, track.center().y()))
    o.close_morph()  # Escape, with the mouse still down
    assert got[1:] == [('volume_set', {'volume_level': 1.0})]


@pytest.mark.parametrize(
    "state,cover,config,moves",
    [
        ('idle', False, {}, True),
        ('off', False, {}, True),
        ('playing', False, {}, True),
        ('playing', True, {}, False),
        ('playing', True, {'show_album_art': False}, True),
        ('idle', True, {}, True),  # some still report the last cover
        ('idle', False, {'animated_bg': False}, False),
        ('unavailable', False, {}, False),
    ],
)
def test_speaker_without_a_cover_has_the_moving_light_of_its_tile(qtbot, state, cover, config, moves):
    song = {**SONG, 'entity_picture': '/cover'} if cover else {}
    o, _ = open_speaker(qtbot, state, cover=picture() if cover else None, config=config, **song)
    assert o._timer.isActive() is moves
    before, frame = o.grab(o._cover_rect).toImage(), o._frame
    qtbot.wait(400)
    assert (o._frame > frame) is moves and (o.grab(o._cover_rect).toImage() != before) is moves
    o.hide()
    qtbot.waitUntil(lambda: not o._timer.isActive(), timeout=2000)


def test_speaker_light_stands_still_without_animations(qtbot, monkeypatch):
    monkeypatch.setattr(motion, 'decorate', False)
    o, _ = open_speaker(qtbot, 'idle')
    assert not o._timer.isActive()


def test_speaker_cover_arrives_later_and_goes_with_the_music(qtbot):
    o, _ = open_speaker(qtbot, **SONG, entity_picture='/cover')
    assert o._shown_cover() is None and o._timer.isActive()
    o.set_cover(picture())
    assert o._shown_cover() is not None and not o._timer.isActive()
    assert o.grab().toImage().pixelColor(o._cover_rect.center()) == QColor('red')
    o.update_state({'state': 'idle', 'attributes': {'supported_features': EVERYTHING}})
    assert o._shown_cover() is None and o._timer.isActive() and o._states() == ('Idle',)


@pytest.mark.parametrize(
    "state,change,part",
    [
        ('playing', {}, 0.5),  # 40 s when it was reported, 10 s ago
        ('paused', {}, 0.4),
        ('idle', {}, None),
        ('playing', {'media_duration': None}, None),  # radio
        ('playing', {'media_duration': 0}, None),
        ('playing', {'media_position': 99}, 1.0),
        ('playing', {'media_position_updated_at': 'soon'}, None),
    ],
)
def test_speaker_knows_how_far_the_song_is(qtbot, state, change, part):
    reported = (datetime.now(timezone.utc) - timedelta(seconds=10)).isoformat()
    song = {'media_duration': 100, 'media_position': 40, 'media_position_updated_at': reported}
    o, _ = open_speaker(qtbot, state, **{**SONG, **song, **change})
    assert o._progress() == (part if part is None else pytest.approx(part, abs=0.05))


def test_speaker_source_is_chosen_from_a_list_that_scrolls(qtbot):
    names = [f'Source {i}' for i in range(9)]
    o, got = open_speaker(qtbot, source_list=names, source=names[0], target=QRect(10, 10, 384, 168))

    def choose():
        click(qtbot, o, o._buttons[-1][0])
        assert o._choosing and not o.grab().isNull()

    def wheel(steps):
        at = QPointF(o.rect().center())
        buttons, keys = Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier
        phase = Qt.ScrollPhase.NoScrollPhase
        o.wheelEvent(QWheelEvent(at, at, QPoint(), QPoint(0, 120 * steps), buttons, keys, phase, False))
        qtbot.wait(100)
        assert not o.grab().isNull()

    choose()
    o.go_back()  # Escape goes to the controls first
    assert not o._choosing and o.isVisible() and not o.grab().isNull()
    choose()
    click(qtbot, o, o._buttons[0][0])  # the arrow
    assert not o._choosing and got == [] and not o.grab().isNull()
    choose()
    wheel(-20)
    assert o._scroll == o._scroll_end > 0
    click(qtbot, o, o._buttons[-1][0])
    assert got == [('select_source', {'source': names[-1]})] and not o._choosing
    wheel(5)  # does nothing outside the list
    choose()
    wheel(20)
    assert o._scroll == 0


def open_number(qtbot, state='5', **attrs):
    o = add(qtbot, NumberOverlay())
    attrs = {'min': 0, 'max': 10, 'step': 1, **attrs}
    o.start_morph(START, TARGET, {'state': state, 'attributes': attrs}, "Level", icon='x')
    settle(qtbot, o)
    got = []
    o.value_changed.connect(got.append)
    return o, got


@pytest.mark.parametrize("language", ['en', 'he'])
def test_number_slider_counts_when_it_is_let_go(qtbot, language):
    init_localization(language)
    try:
        o, got = open_number(qtbot, min=0.1, max=1.05, step=0.1)
        ends = [
            QPoint(o._slider.x() + 2, o._slider.center().y()),
            QPoint(o._slider.right() - 2, o._slider.center().y()),
        ]
        low, high = reversed(ends) if language == 'he' else ends
        qtbot.mousePress(o, Qt.MouseButton.LeftButton, pos=low)
        assert o._targets == (0.1,) and got == []
        qtbot.mouseMove(o, o._slider.center())
        assert o._targets[0] in (0.5, 0.6)  # on a step, without 0.6000000000000001
        qtbot.mouseMove(o, high)
        o.update_state({'state': '0.3', 'attributes': {'min': 0.1, 'max': 1.05, 'step': 0.1}})
        assert o._targets == (1.05,) and got == []  # the highest, though it is between two steps
        qtbot.mouseRelease(o, Qt.MouseButton.LeftButton, pos=high)
        assert got == [(1.05,)] and o.isVisible()
    finally:
        init_localization('en')


def test_number_buttons_step_within_the_range(qtbot):
    o, got = open_number(qtbot, state='9')
    click(qtbot, o, o._btn_plus_click)
    click(qtbot, o, o._btn_plus_click)
    click(qtbot, o, o._btn_minus_click)
    assert got == [(10.0,), (9.0,)]


@pytest.mark.parametrize(
    "state,attrs,text",
    [
        ('unavailable', {}, ''),
        ('nan', {}, ''),
        ('5', {'min': 5, 'max': 5}, '5'),
        ('3680', {'max': 11000, 'unit_of_measurement': 'W'}, '3680'),
        ('18.5', {'step': 0.5, 'unit_of_measurement': '°C'}, '18.5°C'),
        ('5', {'unit_of_measurement': None}, '5'),
    ],
)
def test_number_card_with_any_state(qtbot, state, attrs, text):
    o, _ = open_number(qtbot, state=state, **attrs)
    assert o._target_text() == text
    assert o._slider.isNull() is (text == '')


def test_climate_adjust_temp_clamps_and_emits(qtbot):
    o = add(qtbot, ClimateOverlay())
    o.configure_temperature_range(10, 12, 0.5, display_unit='F')
    o.start_morph(START, TARGET, (11.5,), "Heat")
    got = []
    o.value_changed.connect(got.append)
    o.adjust(0.5)
    o.adjust(0.5)
    o.adjust(-5)
    assert got == [(12.0,), (10,)]
    assert o._display_temp_unit == 'F'


def test_climate_range_moves_as_a_whole_and_stays_within_the_limits(qtbot):
    o = add(qtbot, ClimateOverlay())
    o.configure_temperature_range(16, 25, 0.5)
    o.start_morph(START, TARGET, (19, 24), "Office")
    assert o._target_text() == '19–24°'
    got = []
    o.value_changed.connect(got.append)
    for _ in range(4):
        o.adjust(0.5)
    assert got == [(19.5, 24.5), (20.0, 25.0)]


def test_climate_keeps_what_was_just_set_until_home_assistant_has_it(qtbot):
    o = add(qtbot, ClimateOverlay())
    state = {'state': 'heat', 'attributes': {}}
    o.start_morph(START, TARGET, (20.0,), "Hall", current_state=state)
    o.update_state(state, (21.0,))
    assert o._targets == (21.0,)  # changed somewhere else
    o.adjust(0.5)
    o.update_state(state, (21.0,))
    assert o._targets == (21.5,)  # that was still the old target
    o.update_state(state, (22.0,))
    o._own_target_timer.timeout.emit()
    assert o._targets == (22.0,)  # a thermostat with whole degrees rounded it
    o.adjust(0.5)
    o._own_target_timer.timeout.emit()
    assert o._targets == (22.5,)  # nothing came in: a slow one is not set back


def test_climate_non_positive_step_falls_back(qtbot):
    o = add(qtbot, ClimateOverlay())
    o.configure_temperature_range(0, 40, 0, None)
    o.configure_temperature_range(0, 40, -1)
    assert o._step == 0.5


def test_climate_update_state_reads_modes(qtbot):
    o = add(qtbot, ClimateOverlay())
    o.update_state({})
    o.update_state(
        {'state': 'cool', 'attributes': {'fan_mode': 'high', 'hvac_modes': ['off', 'cool'], 'fan_modes': ['high']}}
    )
    assert (o._current_hvac_mode, o._current_fan_mode) == ('cool', 'high')
    assert o._hvac_modes == ['off', 'cool'] and o._fan_modes == ['high']


FOUR_COLUMNS = QRect(10, 10, 384, 168)
THERMOSTAT = {'hvac_modes': ['off', 'heat', 'cool'], 'fan_modes': ['low', 'high'], 'fan_mode': 'low'}


@pytest.mark.parametrize("own,heat,fan", [(True, '#6a1b9a', '#6a1b9a'), (False, *[ov.TONE_COLOURS['heating']] * 2)])
def test_climate_card_has_the_colour_of_its_tile(qtbot, own, heat, fan):
    o = add(qtbot, ClimateOverlay())
    state = {'state': 'heat', 'attributes': THERMOSTAT}
    o.start_morph(START, TARGET, (20.0,), "Heat", color=QColor('#6A1B9A'), current_state=state, own_color=own)
    assert (o._mode_button('heat')[2], o._fan_button('low')[2]) == (heat, fan)
    assert o._mode_button('off')[2] is None


@pytest.mark.parametrize("geo", [FOUR_COLUMNS, TARGET, WIDE])
def test_climate_renders_and_buttons_work(qtbot, geo):
    o = add(qtbot, ClimateOverlay())
    o.start_morph(START, geo, (20.0,), "Heat", current_state={'state': 'heat', 'attributes': THERMOSTAT})
    settle(qtbot, o)
    values, modes, fans = [], [], []
    o.value_changed.connect(values.append)
    o.mode_changed.connect(modes.append)
    o.fan_changed.connect(fans.append)
    click(qtbot, o, o._btn_plus_click)
    click(qtbot, o, o._btn_minus_click)
    assert values == [(20.5,), (20.0,)]
    assert [mode for _, mode in o._mode_btns] == ['off', 'heat', 'cool']
    click(qtbot, o, o._mode_btns[2][0])
    assert modes == ['cool'] and o._current_hvac_mode == 'cool'
    click(qtbot, o, o._fan_btns[1][0])
    assert fans == ['high']


def test_climate_shows_only_what_the_thermostat_has(qtbot):
    o = add(qtbot, ClimateOverlay())
    o.start_morph(START, TARGET, (20.0,), "Air", current_state={'state': 'cool', 'attributes': THERMOSTAT})
    settle(qtbot, o)
    # The same card, now for a radiator that is off.
    o.start_morph(START, TARGET, (), "Bath", current_state={'state': 'off', 'attributes': {'hvac_modes': ['off']}})
    settle(qtbot, o)
    got = []
    o.value_changed.connect(got.append)
    assert o._btn_plus_click.isNull() and o._btn_minus_click.isNull() and o._fan_btns == []
    o.adjust(0.5)
    assert got == []


def test_climate_with_one_mode_shows_a_button_only_to_get_there(qtbot):
    o = add(qtbot, ClimateOverlay())
    state = {'state': 'heat', 'attributes': {'hvac_modes': ['heat']}}
    o.start_morph(START, FOUR_COLUMNS, (20.0,), "Heater", current_state=state)
    settle(qtbot, o)
    assert o._mode_btns == [] and not o._btn_plus_click.isNull()
    o.update_state({**state, 'state': 'off'})
    o.grab()
    assert [mode for _, mode in o._mode_btns] == ['heat']


@pytest.mark.parametrize("targets", [(22.0,), (19.0, 24.0)])
def test_climate_buttons_stay_in_place_while_the_target_changes(qtbot, targets):
    o = add(qtbot, ClimateOverlay())
    o.start_morph(START, FOUR_COLUMNS, targets, "Hall", current_state={'state': 'heat', 'attributes': THERMOSTAT})
    settle(qtbot, o)
    before = QRect(o._btn_minus_click)
    o.adjust(0.5)
    o.grab()
    assert o._btn_minus_click == before


def test_climate_makes_room_for_three_digits(qtbot):
    def minus(max_temp):
        o = add(qtbot, ClimateOverlay())
        o.configure_temperature_range(5, max_temp, 0.5)
        state = {'state': 'heat', 'attributes': THERMOSTAT}
        o.start_morph(START, FOUR_COLUMNS, (22.0,), "Tub", current_state=state)
        settle(qtbot, o)
        return o._btn_minus_click.x()

    assert minus(104) < minus(35)


def test_climate_close_button_closes(qtbot):
    o = add(qtbot, ClimateOverlay())
    o.start_morph(START, TARGET, (20.0,), "Heat")
    settle(qtbot, o)
    with qtbot.waitSignal(o.finished, timeout=5000):
        click(qtbot, o, o._btn_close)


@pytest.mark.parametrize("rtl", [False, True])
def test_controls_stay_inside_the_card_and_apart(qtbot, monkeypatch, rtl):
    monkeypatch.setattr(ov, 'is_rtl', lambda: rtl)
    modes = ['off', 'heat_cool', 'heat', 'cool', 'dry', 'fan_only', 'auto']
    fans = ['auto', 'quiet', 'low', 'medium', 'high', 'turbo']
    o = add(qtbot, ClimateOverlay())
    state = {'state': 'cool', 'attributes': {'hvac_modes': modes, 'fan_modes': fans, 'fan_mode': 'low'}}
    o.start_morph(START, FOUR_COLUMNS, (19.0, 24.5), "Living room", current_state=state)
    settle(qtbot, o)
    assert len(o._hot) == 3 + 7 + 6
    for i, rect in enumerate(o._hot):
        assert o.rect().contains(rect)
        assert not any(rect.intersects(other) for other in o._hot[i + 1 :])
    assert (o._btn_close.center().x() < 192) is rtl
    assert (o._mode_btns[0][0].x() > o._mode_btns[-1][0].x()) is rtl


def test_printer_state_parsing_tolerates_garbage(qtbot):
    o = add(qtbot, PrinterOverlay())
    o.update_state(
        {
            'state': 'printing',
            'attributes': {
                'hotend_actual': 'abc',
                'bed_actual': None,
                'progress': '55.5',
                'time_remaining': '1h',
                'temperature_unit': 'C',
            },
        }
    )
    assert (o._hotend_actual, o._bed_actual, o._progress) == (None, None, 55.5)
    assert o._time_remaining == '1h' and o._printer_source_unit == 'C'


@pytest.mark.parametrize(
    "tile_type,state,color",
    [
        ('3d_printer', 'Printing', '#ff6d00'),
        ('3d_printer', 'idle', None),
        ('3d_printer', 'error', ov.TONE_COLOURS['alert']),
        ('vacuum', 'cleaning', '#ff6d00'),
        ('vacuum', 'docked', None),
        ('alarm_control_panel', 'triggered', ov.TONE_COLOURS['alert']),
    ],
)
def test_card_has_the_colour_of_the_tile(qtbot, tile_type, state, color):
    o = add(qtbot, PrinterOverlay())
    assert o._colour_of(tile_type, state) == color


@pytest.mark.parametrize(
    "state,can_pause,can_stop,shown",
    [
        ('printing', True, True, (True, True)),
        ('paused', True, True, (True, True)),
        ('printing', False, True, (False, True)),
        ('idle', True, True, (False, False)),
        ('unavailable', True, True, (False, False)),
    ],
)
def test_printer_buttons_are_there_only_when_they_do_something(qtbot, state, can_pause, can_stop, shown):
    o = add(qtbot, PrinterOverlay())
    o.configure_actions(can_pause, can_stop)
    o.start_morph(START, FOUR_COLUMNS, "Printer", current_state={'state': state, 'attributes': {'hotend_actual': 20}})
    settle(qtbot, o)
    assert (not o._btn_pause.isNull(), not o._btn_stop.isNull()) == shown


def test_printer_camera_has_the_whole_height_beside_the_rest(qtbot):
    o = add(qtbot, PrinterOverlay())
    camera = QPixmap(160, 90)
    camera.fill(QColor('#ff00ff'))
    o.set_camera_pixmap(camera)
    o.start_morph(START, QRect(0, 0, 580, 168), "P", current_state={'state': 'printing', 'attributes': {}})
    settle(qtbot, o)
    image = o.grab().toImage()
    seen = [image.pixelColor(x, y).name() == '#ff00ff' for x, y in ((30, 20), (30, 150), (260, 84), (290, 84))]
    assert seen == [True, True, True, False]
    assert o._btn_pause.left() > 273


@pytest.mark.parametrize("width,values", [(580, ['215°/220°', '60°C']), (200, ['215°C', '60°C'])])
def test_printer_without_a_print_shows_large_temperatures(qtbot, monkeypatch, width, values):
    """Both in one size: where a target has no room, both leave it out."""
    o = add(qtbot, PrinterOverlay())
    drawn = []
    monkeypatch.setattr(o, '_draw_text', lambda painter, rect, text, pixels, *_: drawn.append((text, pixels)))
    heat = {'hotend_actual': 215, 'hotend_target': 220, 'bed_actual': 60, 'temperature_unit': '°C'}
    o.start_morph(START, QRect(0, 0, width, 168), "P", current_state={'state': 'idle', 'attributes': heat})
    settle(qtbot, o)
    drawn.clear()
    o.grab()
    assert [text for text, pixels in drawn if pixels == 24] == values
    assert {'Nozzle', 'Bed'} <= {text for text, _ in drawn}


def test_printer_pause_resume_and_stop_confirmation(qtbot):
    o = add(qtbot, PrinterOverlay())
    o.start_morph(START, TARGET, "Printer", current_state={'state': 'printing', 'attributes': {'progress': 10}})
    settle(qtbot, o)
    got = []
    o.action_requested.connect(got.append)
    click(qtbot, o, o._btn_pause)
    o.update_state({'state': 'paused', 'attributes': {}})
    o.grab()
    click(qtbot, o, o._btn_pause)
    assert got == ['pause', 'resume']
    click(qtbot, o, o._btn_stop)
    assert o._confirm_stop_mode is True and 'stop' not in got
    with qtbot.waitSignal(o.finished, timeout=5000):
        click(qtbot, o, o._btn_stop)
    assert got[-1] == 'stop'


def test_printer_stop_confirmation_times_out(qtbot):
    o = add(qtbot, PrinterOverlay())
    o.start_morph(START, TARGET, "Printer", current_state={'state': 'printing', 'attributes': {}})
    settle(qtbot, o)
    click(qtbot, o, o._btn_stop)
    assert o._confirm_timer.isActive()
    o._confirm_timer.timeout.emit()
    assert o._confirm_stop_mode is False


def test_weather_overlay_renders_with_and_without_forecast(qtbot):
    o = add(qtbot, WeatherOverlay())
    o.set_temperature_unit_preference("celsius")
    o.update_state({})
    state = {'state': 'sunny', 'attributes': {'temperature': 20, 'temperature_unit': '°C'}}
    forecasts = [
        {'datetime': '2030-01-0%dT12:00:00+00:00' % d, 'condition': 'rainy', 'temperature': 15, 'templow': 5}
        for d in range(1, 6)
    ]
    o.start_morph(START, WIDE, state, forecasts, "Home")
    settle(qtbot, o)
    o.close_morph()
    o2 = add(qtbot, WeatherOverlay())
    o2.start_morph(START, TARGET, state, None, "Home")
    settle(qtbot, o2)


def test_weather_close_button(qtbot):
    o = add(qtbot, WeatherOverlay())
    o.start_morph(START, TARGET, {'state': 'cloudy', 'attributes': {}}, [], "Home")
    settle(qtbot, o)
    with qtbot.waitSignal(o.finished, timeout=5000):
        click(qtbot, o, o._btn_close)


def test_calendar_card_scrolls_through_its_days(qtbot):
    def wheel(steps):
        at = QPointF(o.rect().center())
        buttons, keys = Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier
        phase = Qt.ScrollPhase.NoScrollPhase
        o.wheelEvent(QWheelEvent(at, at, QPoint(), QPoint(0, 120 * steps), buttons, keys, phase, False))
        qtbot.wait(100)
        assert not o.grab().isNull()

    today = calendar_text.local_now().date()
    days = [today + timedelta(days=i) for i in range(10)]
    days = [{'summary': 'Day', 'start': str(day), 'end': str(day + timedelta(days=1))} for day in days]
    o = add(qtbot, CalendarOverlay())
    o.start_morph(START, TARGET, calendar_text.parse_events(days), 'Family', QColor('#0078d4'), QColor('#2d2d2d'))
    settle(qtbot, o)
    wheel(-50)
    assert o._scroll == o._scroll_end > 0
    wheel(50)
    assert o._scroll == 0
    for events in ([], None):  # nothing planned, and not known
        wheel(-50)
        o.set_events(events)
        assert not o.grab().isNull()
    with qtbot.waitSignal(o.finished, timeout=5000):
        click(qtbot, o, o._btn_close)


def test_camera_overlay_paints_pixmap_and_clears_after_close(qtbot):
    o = add(qtbot, CameraOverlay())
    pm = QPixmap(640, 360)
    pm.fill(QColor("green"))
    o.start_morph(START, TARGET, "Cam")
    o.set_camera_pixmap(pm)
    settle(qtbot, o)
    with qtbot.waitSignal(o.finished, timeout=5000):
        o.close_morph()
    assert o._camera_pixmap is None


def test_camera_overlay_close_button(qtbot):
    o = add(qtbot, CameraOverlay())
    o.start_morph(START, TARGET, "Cam")
    settle(qtbot, o)
    with qtbot.waitSignal(o.finished, timeout=5000):
        click(qtbot, o, o._btn_close)


@pytest.mark.parametrize(
    "cls,active,start", [(MowerOverlay, 'mowing', 'start_mowing'), (VacuumOverlay, 'cleaning', 'start')]
)
def test_robot_overlay_actions(qtbot, cls, active, start):
    o = add(qtbot, cls())
    o.start_morph(START, TARGET, "Bot", current_state={'state': 'docked', 'attributes': {'battery_level': '80'}})
    settle(qtbot, o)
    got = []
    o.action_requested.connect(got.append)
    click(qtbot, o, o._btn_start_pause)
    click(qtbot, o, o._btn_dock)
    o.update_state({'state': active, 'attributes': {}})
    o.grab()
    click(qtbot, o, o._btn_start_pause)
    assert got == [start, cls.DOCK_ACTION, 'pause']


def test_robot_overlay_invalid_battery_and_hover(qtbot):
    o = add(qtbot, MowerOverlay())
    o.update_state({'state': 'mowing', 'attributes': {'battery_level': 'x'}})
    o.start_morph(START, TARGET, "Bot")
    settle(qtbot, o)
    qtbot.mouseMove(o, o._btn_dock.center())
    assert o._hovered == o._btn_dock and o.cursor().shape() == Qt.CursorShape.PointingHandCursor
    o.leaveEvent(None)
    assert o._hovered.isNull() and o.cursor().shape() == Qt.CursorShape.ArrowCursor


def test_robot_overlay_close_button(qtbot):
    o = add(qtbot, VacuumOverlay())
    o.start_morph(START, TARGET, "Bot")
    settle(qtbot, o)
    with qtbot.waitSignal(o.finished, timeout=5000):
        click(qtbot, o, o._btn_close)


def make_alarm(qtbot, state='disarmed', code_arm=False, code_disarm=False, geo=TARGET):
    o = add(qtbot, AlarmOverlay())
    o.configure_modes(['arm_home', 'arm_away', 'bogus'])
    o.configure_code(code_arm, code_disarm)
    o.start_morph(START, geo, "Alarm", current_state={'state': state})
    settle(qtbot, o)
    return o


def test_alarm_arm_without_code_emits_immediately(qtbot):
    o = make_alarm(qtbot)
    got = []
    o.action_requested.connect(lambda a, c: got.append((a, c)))
    click(qtbot, o, o._mode_btns[0][0])
    assert got == [(o._mode_btns[0][1], '')]


def test_alarm_disarm_without_code(qtbot):
    o = make_alarm(qtbot, state='armed_home')
    got = []
    o.action_requested.connect(lambda a, c: got.append((a, c)))
    click(qtbot, o, o._btn_disarm)
    assert got == [('disarm', '')]


def test_alarm_keypad_flow_collects_code_and_submits(qtbot):
    o = make_alarm(qtbot, state='armed_home', code_disarm=True)
    got, toggles = [], []
    o.action_requested.connect(lambda a, c: got.append((a, c)))
    o.keypad_toggled.connect(toggles.append)
    click(qtbot, o, o._btn_disarm)
    assert o._pending_action == 'disarm' and toggles == [True] and got == []
    o.resize_to(QRect(10, 10, 320, 420))
    settle(qtbot, o)
    digits = {v: r for r, k, v in o._keypad_btns if k == 'digit'}
    for d in "1234":
        click(qtbot, o, digits[d])
    back = [r for r, k, v in o._keypad_btns if k == 'back'][0]
    click(qtbot, o, back)
    assert o._entered_code == "123"
    click(qtbot, o, digits["9"])
    submit = [r for r, k, v in o._keypad_btns if k == 'submit'][0]
    click(qtbot, o, submit)
    assert got == [('disarm', '1239')]
    assert o._pending_action is None and toggles == [True, False]


def test_alarm_keypad_back_on_empty_cancels_and_submit_needs_code(qtbot):
    o = make_alarm(qtbot, code_arm=True)
    click(qtbot, o, o._mode_btns[0][0])
    o.resize_to(QRect(10, 10, 320, 420))
    settle(qtbot, o)
    o.resize_to(QRect(10, 10, 320, 420))
    settle(qtbot, o)
    got = []
    o.action_requested.connect(lambda a, c: got.append((a, c)))
    submit = [r for r, k, v in o._keypad_btns if k == 'submit'][0]
    click(qtbot, o, submit)
    assert got == [] and o._pending_action
    back = [r for r, k, v in o._keypad_btns if k == 'back'][0]
    click(qtbot, o, back)
    assert o._pending_action is None


def test_alarm_code_length_is_capped(qtbot):
    o = make_alarm(qtbot, code_arm=True)
    click(qtbot, o, o._mode_btns[0][0])
    o.resize_to(QRect(10, 10, 320, 420))
    settle(qtbot, o)
    o.resize_to(QRect(10, 10, 320, 420))
    settle(qtbot, o)
    digit = [r for r, k, v in o._keypad_btns if k == 'digit' and v == '5'][0]
    for _ in range(12):
        click(qtbot, o, digit)
    assert o._entered_code == '5' * 8


def test_alarm_state_change_drops_pending_entry(qtbot):
    o = make_alarm(qtbot, code_arm=True)
    o._request_action('arm_home')
    o._entered_code = '12'
    o.update_state({'state': 'armed_home'})
    assert o._pending_action is None and o._entered_code == ''
    o.update_state({})


def test_alarm_close_button(qtbot):
    o = make_alarm(qtbot)
    with qtbot.waitSignal(o.finished, timeout=5000):
        click(qtbot, o, o._btn_close)


@pytest.mark.parametrize("state", ["triggered", "arming", "unknown", "armed_away"])
def test_alarm_renders_each_state(qtbot, state):
    make_alarm(qtbot, state=state)


# -- camera overlay picture-in-picture button ------------------------------------


def _open_camera_overlay(qtbot, pip_available):
    from PyQt6.QtCore import QRect
    from PyQt6.QtWidgets import QWidget
    from ui.widgets.overlays import CameraOverlay

    parent = QWidget()
    parent.resize(600, 400)
    qtbot.addWidget(parent)
    parent.show()
    ov = CameraOverlay(parent)
    ov.start_morph(QRect(0, 0, 100, 100), QRect(0, 0, 400, 300), "Cam", pip_available=pip_available)
    ov._morph_progress = 1.0
    ov.setGeometry(0, 0, 400, 300)
    ov.grab()  # paint lays out the buttons
    ov._test_parent = parent  # keep the parent alive
    return ov


def test_camera_overlay_pip_button_emits(qtbot):
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest

    ov = _open_camera_overlay(qtbot, True)
    assert not ov._btn_pip.isNull()
    with qtbot.waitSignal(ov.pip_requested):
        QTest.mouseClick(ov, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, ov._btn_pip.center())


def test_camera_overlay_has_no_pip_button_for_image_entities(qtbot):
    ov = _open_camera_overlay(qtbot, False)
    assert ov._btn_pip.isNull()


def test_press_feedback_scales_about_the_button_and_always_restores(qapp):
    from PyQt6.QtCore import QPointF, QRect
    from PyQt6.QtGui import QImage, QPainter
    from ui.widgets.overlays import ClimateOverlay

    overlay = ClimateOverlay()
    pressed = QRect(10, 10, 40, 40)
    overlay._press_rect, overlay._press_scale = pressed, 0.85
    image = QImage(100, 100, QImage.Format.Format_ARGB32)
    painter = QPainter(image)
    try:
        with overlay._press_feedback(painter, pressed):
            assert abs(painter.transform().m11() - 0.85) < 1e-9
            centre = painter.transform().map(QPointF(pressed.center()))
            assert (round(centre.x()), round(centre.y())) == (pressed.center().x(), pressed.center().y())
        assert painter.transform().isIdentity()

        with pytest.raises(RuntimeError):
            with overlay._press_feedback(painter, pressed):
                raise RuntimeError("drawing failed")
        assert painter.transform().isIdentity()

        with overlay._press_feedback(painter, QRect(60, 60, 10, 10)):
            assert painter.transform().isIdentity()  # not the pressed button
    finally:
        painter.end()
