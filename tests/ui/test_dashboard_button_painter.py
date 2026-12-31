from datetime import datetime, timedelta, timezone

import pytest
from PyQt6.QtCore import QPointF, QPropertyAnimation, QRect, QRectF, Qt
from PyQt6.QtGui import QColor, QFontMetrics, QImage, QPainter, QPixmap

from core.localization_manager import init_localization
from ui.icons import _WEATHER_ICONS, Icons, load_mdi_font, weather_icon
from ui.theme_manager import ThemeManager
from ui.visuals.weather_sky import SKIES, _falling, draw_sky_icon
from ui.widgets import dashboard_button as db
from ui.widgets import dashboard_button_painter as painter_mod
from ui.widgets import dashboard_button_styles as styles_mod
from ui.widgets.dashboard_button_painter import DashboardButtonPainter as P
from ui.widgets.dashboard_button_styles import DashboardButtonStyleManager as SM
from ui.widgets.overlays import WeatherOverlay


@pytest.fixture
def make(make_button):
    return make_button


def cfg(btype='switch', **extra):
    return {'type': btype, 'entity_id': f'{btype}.x', 'label': 'Thing', **extra}


@pytest.mark.parametrize(
    "btype",
    [
        'switch',
        'light',
        'lock',
        'script',
        'automation',
        'scene',
        'fan',
        'curtain',
        'climate',
        'widget',
        'weather',
        'calendar',
        'media_player',
        'camera',
        '3d_printer',
        'lawn_mower',
        'vacuum',
        'alarm_control_panel',
        'input_number',
        'sun',
        'select',
        'timer',
        'person',
        'humidifier',
        'water_heater',
        'pin_window',
        'unknown_type',
    ],
)
def test_every_type_builds_and_renders(make, btype):
    b = make(cfg(btype))
    b.resize(b.size())
    assert not b.grab().isNull()


def test_widget_numeric_value_formatting(make):
    b = make(cfg('widget', precision=1))
    b.set_value("21.456C")
    assert b.state_label.text() == "21.5 C"
    b.set_value("not_home")
    assert b.state_label.text() == "Away"


def test_widget_without_value_shows_dashes(make):
    assert make(cfg('widget')).state_label.text() == "--"


def test_widget_fraction_from_sensor_range(make):
    b = make(cfg('widget', sensor_min=0, sensor_max=200, display_style='gauge'))
    b.set_value("50")
    assert b._sensor_fraction == 0.25


@pytest.mark.parametrize(
    "style,span",
    [
        ('bar', (1, 1)),
        ('gauge', (1, 1)),
        ('gauge', (1, 2)),
        ('gauge', (2, 1)),
        ('perimeter', (1, 1)),
        ('normal', (1, 1)),
    ],
)
def test_widget_display_styles_render(make, style, span):
    b = make(cfg('widget', display_style=style, span_x=span[0], span_y=span[1]))
    b.set_value("42")
    b.play_entry_animation()
    assert not b.grab().isNull()


def test_apply_ha_state_none_and_empty_are_noops(make):
    b = make(cfg('switch'))
    b.apply_ha_state(None)
    b.apply_ha_state({})
    assert b._state == 'off'


def test_apply_ha_state_switch(make):
    b = make(cfg('switch'))
    b.apply_ha_state({'state': 'on', 'attributes': {'brightness': 100}})
    assert b._state == 'on'
    assert b._brightness == 100


def test_apply_ha_state_widget_unit_only_for_numbers(make):
    b = make(cfg('widget'))
    b.apply_ha_state({'state': '12', 'attributes': {'unit_of_measurement': 'W'}})
    assert b._value == '12W'
    b.apply_ha_state({'state': 'unavailable', 'attributes': {'unit_of_measurement': 'W'}})
    assert b._value == 'unavailable'


def test_apply_ha_state_climate_sets_state_and_target(make):
    b = make(cfg('climate'))
    attrs = {'temperature': 21, 'current_temperature': 18.5, 'temperature_unit': '°C'}
    b.apply_ha_state({'state': 'heat', 'attributes': {**attrs, 'hvac_action': 'heating'}})
    assert (b.name_label.text(), b.state_label.text()) == ('Thing', '18.5 → 21°')
    b.set_spans(2, 1)  # room for the words
    assert b.state_label.text() == '18.5° · Heating to 21°'
    b.apply_ha_state({'state': 'heat', 'attributes': {**attrs, 'hvac_action': 'idle'}})
    assert b.state_label.text() == '18.5° · Set to 21°'
    b.apply_ha_state({'state': 'off', 'attributes': attrs})
    assert (b.name_label.text(), b.state_label.text()) == ('Thing', '18.5° · Off')


@pytest.mark.parametrize("ha,word", [('open', 'Open'), ('closed', 'Closed'), ('opening', 'Opening')])
def test_apply_ha_state_curtain(make, ha, word):
    b = make(cfg('curtain'))
    assert b.state_label.text() == 'Unknown'  # nothing heard yet
    b.apply_ha_state({'state': ha, 'attributes': {}})
    assert b.state_label.text() == word


@pytest.mark.parametrize(
    "btype,ha,expected",
    [
        ('lawn_mower', 'mowing', 'mowing'),
        ('vacuum', 'cleaning', 'cleaning'),
        ('alarm_control_panel', 'armed_home', 'armed_home'),
        ('automation', 'on', 'on'),
        ('3d_printer', 'printing', 'printing'),
    ],
)
def test_apply_ha_state_passthrough_types(make, btype, ha, expected):
    b = make(cfg(btype))
    b.apply_ha_state({'state': ha, 'attributes': {}})
    assert b._state == expected


def test_apply_ha_state_sun_updates_attributes(make):
    b = make(cfg('sun'))
    b.apply_ha_state(
        {
            'state': 'above_horizon',
            'attributes': {'elevation': '12.5', 'rising': True, 'next_rising': 'a', 'next_setting': 'b'},
        }
    )
    assert (b.sun_state, b.sun_elevation, b.sun_rising) == ('above_horizon', 12.5, True)
    assert (b.sun_next_rising, b.sun_next_setting) == ('a', 'b')


def test_apply_ha_state_input_number_shows_formatted_value(make):
    b = make(cfg('input_number'))
    b.apply_ha_state({'state': '5', 'attributes': {'step': 0.5, 'unit_of_measurement': 'x'}})
    assert b.state_label.text() == "5.0 x"


def test_input_number_non_numeric_state_shown_raw(make):
    b = make(cfg('input_number'))
    b.apply_ha_state({'state': 'unknown', 'attributes': {'unit_of_measurement': 'x'}})
    assert b.state_label.text() == "Unknown"


def test_media_state_sets_tooltip(make, monkeypatch):
    monkeypatch.setattr(db, 't', lambda key, **kw: kw.get('info', key))
    b = make(cfg('media_player'))
    b.set_media_state({'state': 'playing', 'attributes': {'media_title': 'T', 'media_artist': 'A'}})
    assert b.toolTip() == 'A \u2014 T'
    b.set_media_state({'state': 'idle', 'attributes': {'media_title': 'Only'}})
    assert b.toolTip() == 'Only'
    b.set_media_state({'state': 'idle', 'attributes': {}})
    assert b.toolTip() == ''


def test_weather_state_stored_and_rendered(make):
    b = make(cfg('weather'))
    b.set_weather_state({'state': 'sunny', 'attributes': {'temperature': 20}})
    assert b._value['state'] == 'sunny'
    assert not b.grab().isNull()


WARM = {'temperature': 17.3, 'temperature_unit': '°C', 'humidity': 60, 'wind_speed': 10}


@pytest.mark.parametrize(
    "span,state,headline,readings",
    [((1, 1), '17.3°C', '', 0), ((2, 1), '17.3°C', '', 2), ((1, 2), '', '17°C', 0), ((2, 2), '', '17°C', 0)],
)
def test_weather_tile(make, span, state, headline, readings):
    b = make(cfg('weather'))
    b.set_spans(*span)
    b.set_weather_state({'state': 'sunny', 'attributes': WARM})
    assert (b.state_label.text(), b.headline[0], len(b.readings)) == (state, headline, readings)
    # A large one is a picture of the weather, so it needs no icon.
    assert (b.sky, bool(b.value_label.text())) == (('sunny', False) if span == (2, 2) else (None, True))
    assert not b.grab().isNull()


def test_every_kind_of_weather_has_its_own_sky(make):
    b = make(cfg('weather'))
    b.set_spans(2, 2)
    pictures = set()
    for condition in SKIES:
        b.set_weather_state({'state': condition, 'attributes': WARM})
        image = b.grab().toImage()
        pictures.add(bytes(image.constBits().asstring(image.sizeInBytes())))
    assert len(pictures) == len(SKIES)
    assert set(_WEATHER_ICONS) - set(SKIES) == {'exceptional'}


@pytest.mark.parametrize("theme", ['dark', 'light'])
def test_weather_picture_is_on_an_ordinary_tile(make, theme):
    """A tile that is all coloured is one that is on."""
    themes = ThemeManager()
    themes.set_theme(theme)
    weather, sensor = (make(cfg(kind), theme_manager=themes) for kind in ('weather', 'widget'))
    weather.set_spans(2, 2)
    sensor.set_spans(2, 2)
    for condition in SKIES:
        weather.set_weather_state({'state': condition, 'attributes': WARM})
        assert weather.styleSheet() == sensor.styleSheet()
        image = weather.grab().toImage()
        # The part that is drawn on: the upper right, inside the tile's edge
        area = [image.pixelColor(x, y) for x in range(60, image.width() - 8) for y in range(8, 110)]
        background = image.pixelColor(30, 60)
        drawn = sum(abs(c.lightness() - background.lightness()) > 60 or c.saturation() > 100 for c in area)
        assert 100 < drawn < len(area) / 2, condition


@pytest.mark.parametrize("condition", ['exceptional', 'unknown'])
def test_weather_without_a_sky_keeps_its_icon(make, condition):
    b = make(cfg('weather'))
    b.set_spans(2, 2)
    b.set_weather_state({'state': condition, 'attributes': {}})
    assert b.sky is None and b.value_label.text() == weather_icon(condition)


def sky_icon(condition, opacity=1.0):
    """The icon in a box of 26 pixels with a margin of 10, eight times as large."""
    image = QImage(46 * 8, 46 * 8, QImage.Format.Format_ARGB32)
    image.fill(0)
    painter = QPainter(image)
    painter.scale(8, 8)
    painter.setOpacity(opacity)
    draw_sky_icon(painter, QRectF(10, 10, 26, 26), condition, QColor('white'))
    painter.end()
    return image


@pytest.mark.parametrize("condition", [*SKIES, 'exceptional'])
def test_weather_card_icons_fit_and_fade_with_the_card(qapp, condition):
    load_mdi_font()
    icon = sky_icon(condition)
    drawn = [(x, y) for x in range(icon.width()) for y in range(icon.height()) if icon.pixelColor(x, y).alpha() > 25]
    xs, ys = zip(*drawn, strict=True)
    assert min(xs) >= 80 and max(xs) < 288 and min(ys) >= 80 and max(ys) < 288
    assert abs(min(ys) + max(ys) - 367) < 16  # in the middle, give or take a pixel
    blank = sky_icon(condition, opacity=0)
    assert not any(blank.pixelColor(*at).alpha() for at in drawn)


def test_falling_drops_leave_the_opacity_as_it_was(qapp):
    """Or the snow in sleet would fade with the last drop of rain."""
    image = QImage(8, 8, QImage.Format.Format_ARGB32)
    painter = QPainter(image)
    painter.setOpacity(0.5)
    assert len(list(_falling(painter, ((1, 1), (2, 2)), 0.07, 4))) == 2
    assert painter.opacity() == 0.5
    painter.end()


def test_every_weather_has_its_own_icon(qapp):
    load_mdi_font()
    icons = [sky_icon(condition) for condition in (*SKIES, 'exceptional')]
    assert all(a != b for i, a in enumerate(icons) for b in icons[:i])
    assert sky_icon('') == sky_icon('definitely-not-weather') == sky_icon('cloudy')


@pytest.mark.parametrize("platform", ['win32', 'darwin'])
def test_the_weather_card_has_no_emoji(qapp, monkeypatch, platform):
    """It looks the same on every system."""

    def card():
        overlay = WeatherOverlay()
        forecast = {'datetime': f'{datetime.now().date()}T12:00:00', 'condition': 'rainy', 'temperature': 18}
        state = {'state': 'exceptional', 'attributes': {'temperature': 20}}
        overlay.start_morph(QRect(0, 0, 90, 90), QRect(0, 0, 370, 190), state, [forecast], 'Weather')
        for anim in overlay.findChildren(QPropertyAnimation):
            anim.stop()
        overlay.set_morph_progress(1.0)
        overlay.set_border_progress(1.0)
        overlay.set_content_opacity(1.0)
        return overlay.grab().toImage()

    linux = card()
    monkeypatch.setattr('sys.platform', platform)
    assert card() == linux


def test_values_in_large_type_have_one_size(make):
    """It follows the tile's width, not how long the value is."""
    sizes = set()
    for degrees in (24, 18.1, 9):
        b = make(cfg('climate'))
        b.set_spans(1, 2)
        b.apply_ha_state({'state': 'heat', 'attributes': {'current_temperature': degrees, 'temperature': 22}})
        sizes.add(b.headline[1])
    assert sizes == {28}


@pytest.mark.parametrize(
    "btype,state,attrs,wide,tall",
    [
        ('switch', 'on', {'brightness': 180}, 'On · 71%', '71%'),
        ('switch', 'on', {}, 'On', ''),
        ('switch', 'off', {'brightness': 180}, 'Off', ''),
        ('fan', 'on', {'percentage': 66}, 'On · 66%', '66%'),
        ('curtain', 'open', {'current_position': 60}, 'Open · 60%', '60%'),
        ('curtain', 'closed', {'current_position': 0}, 'Closed', ''),
    ],
)
def test_larger_tiles_show_how_bright_open_or_fast(make, btype, state, attrs, wide, tall):
    b = make(cfg(btype))
    b.apply_ha_state({'state': state, 'attributes': attrs})
    assert '%' not in b.state_label.text()  # 1x1
    b.set_spans(2, 1)
    b.update_content()
    assert b.state_label.text() == wide
    b.set_spans(2, 2)
    b.update_content()
    assert b.headline[0] == tall and '%' not in b.state_label.text()
    assert not b.grab().isNull()


def test_a_change_of_brightness_alone_redraws_the_tile(make):
    b = make(cfg('switch'))
    b.set_spans(2, 2)
    b.apply_ha_state({'state': 'on', 'attributes': {'brightness': 180}})
    b.apply_ha_state({'state': 'on', 'attributes': {'brightness': 51}})
    assert b.headline[0] == '20%'


def test_large_climate_tile_is_a_dial(make):
    b = make(cfg('climate'))
    b.set_spans(2, 2)
    attrs = {'min_temp': 10, 'max_temp': 30, 'current_temperature': 20, 'temperature': 25, 'temperature_unit': '°C'}
    b.apply_ha_state({'state': 'heat', 'attributes': attrs})
    assert b.dial == (0.5, (0.75,)) and b.headline[0] == '20°' and b.name_label.text() == 'Thing'
    b.apply_ha_state({'state': 'off', 'attributes': attrs})
    assert b.dial == (0.5, ())
    b.apply_ha_state({'state': 'heat', 'attributes': {'temperature': 25, 'temperature_unit': '°C'}})
    assert b.dial is None  # it doesn't say how warm the room is
    assert not b.grab().isNull()


@pytest.mark.parametrize("btype,state", [('vacuum', 'docked'), ('lawn_mower', 'mowing')])
def test_wide_robot_tile_shows_its_battery(make, btype, state):
    b = make(cfg(btype))
    b.set_spans(2, 1)
    b.apply_ha_state({'state': state, 'attributes': {'battery_level': 82}})
    assert [text for _, text in b.readings] == ['82%']


def test_weather_icon_known_and_unknown():
    assert weather_icon('sunny') != weather_icon('cloudy') == weather_icon('definitely-not-weather')
    assert all(ord(weather_icon(condition)) > 0xF0000 for condition in _WEATHER_ICONS)  # in the icon font: no emoji


def test_reset_state_restores_defaults(make):
    b = make(cfg('switch'))
    b.apply_ha_state({'state': 'on', 'attributes': {'brightness': 10}})
    b.reset_state()
    assert (b._state, b._value, b._brightness) == ('off', None, 255)


def test_camera_image_cover_scaled_to_button(make):
    b = make(cfg('camera'))
    pm = QPixmap(400, 100)
    pm.fill(Qt.GlobalColor.green)
    b.set_camera_image(pm)
    assert b._cached_display_pixmap.size() == b.size()
    b.set_camera_image(QPixmap())
    assert b._last_camera_pixmap.isNull()


def test_flash_refresh_only_when_enabled(make):
    b = make(cfg())
    b.flash_refresh_indicator()
    assert b.refresh_flash_anim.state() != b.refresh_flash_anim.State.Running
    b.refresh_indicators_enabled = True
    b.flash_refresh_indicator()
    assert b.refresh_flash_anim.state() == b.refresh_flash_anim.State.Running


def test_style_cache_skips_unchanged_and_invalidates(make):
    b = make(cfg())
    fp = b._style_fp
    b.update_style()
    assert b._style_fp == fp
    b.invalidate_style_cache()
    assert b._style_fp is None
    b.update_style()
    assert b._style_fp is not None


def test_style_uses_theme_manager_colors(make, qapp):
    tm = ThemeManager()
    tm._effective_theme = 'light'
    b = make(cfg(), theme_manager=tm)
    assert b._style_fp[-1] == 'light'
    assert 'background' in b.styleSheet()


@pytest.fixture
def canvas(qapp):
    img = QImage(120, 90, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    painter = QPainter(img)
    yield img, painter
    if painter.isActive():
        painter.end()


def painted_pixels(img):
    count = 0
    for y in range(img.height()):
        for x in range(img.width()):
            if QColor.fromRgba(img.pixel(x, y)).alpha() > 0:
                count += 1
    return count


RECT = QRectF(10, 10, 100, 70)


@pytest.mark.parametrize("fraction", [None, 0.0, 0.4, 1.0, 5.0, -1.0])
def test_bar_pill_draws_track_for_any_fraction(canvas, fraction):
    img, p = canvas
    P.draw_horizontal_bar_pill(p, QRectF(10, 30, 100, 16), fraction, QColor("green"), QColor(80, 80, 80))
    p.end()
    assert painted_pixels(img) > 0


def test_bar_pill_with_text(canvas):
    img, p = canvas
    P.draw_horizontal_bar_pill(
        p,
        QRectF(10, 30, 100, 16),
        0.5,
        QColor("green"),
        QColor(80, 80, 80),
        text="50%",
        font=p.font(),
        text_color=QColor("white"),
    )
    p.end()
    assert painted_pixels(img) > 0


def test_bar_pill_fill_grows_with_fraction(qapp):
    def fill_px(frac):
        img = QImage(120, 40, QImage.Format.Format_ARGB32)
        img.fill(Qt.GlobalColor.transparent)
        p = QPainter(img)
        P.draw_horizontal_bar_pill(p, QRectF(10, 10, 100, 16), frac, QColor(0, 255, 0), QColor(0, 0, 0))
        p.end()
        return sum(1 for x in range(120) if QColor.fromRgba(img.pixel(x, 18)).green() > 100)

    assert fill_px(0.8) > fill_px(0.2)


def test_perimeter_path_is_closed_and_starts_top_center():
    path = P._perimeter_path(QRectF(0, 0, 80, 60), 8)
    assert path.currentPosition().x() == pytest.approx(40)
    assert path.currentPosition().y() == pytest.approx(0)
    assert path.length() > 2 * (80 + 60) - 8 * 8


def test_perimeter_progress_longer_fraction_paints_more(qapp):
    def count(frac):
        img = QImage(120, 90, QImage.Format.Format_ARGB32)
        img.fill(Qt.GlobalColor.transparent)
        p = QPainter(img)
        P.draw_perimeter_progress(p, QRectF(0, 0, 120, 90), frac, QColor(0, 255, 0), QColor(0, 0, 0, 0))
        p.end()
        return painted_pixels(img)

    assert count(None) == 0
    assert count(0.0) == 0
    assert count(0.75) > count(0.25) > 0
    assert count(5.0) == count(1.0)


def test_perimeter_progress_with_degenerate_rect_does_not_raise(canvas):
    img, p = canvas
    P.draw_perimeter_progress(p, QRectF(0, 0, 10, 10), 0.5, QColor("red"), QColor("blue"), offset=8)
    p.end()


@pytest.mark.parametrize("fraction,thickness", [(None, None), (0.0, None), (0.5, None), (1.0, 6), (2.0, 4)])
def test_gauge_arc_variants(canvas, fraction, thickness):
    img, p = canvas
    P.draw_gauge_arc(p, QRectF(20, 10, 70, 70), fraction, QColor("green"), QColor(60, 60, 60), thickness=thickness)
    p.end()
    assert painted_pixels(img) > 0


@pytest.mark.parametrize("light", [False, True])
@pytest.mark.parametrize("clamped", [False, True])
def test_edge_effects_and_bevel_render(canvas, light, clamped):
    img, p = canvas
    P.draw_image_edge_effects(p, RECT, is_top_clamped=clamped, is_light=light)
    P.draw_button_bevel_edge(p, RECT, intensity_modifier=0.25, is_top_clamped=clamped, corner_radius=4, is_light=light)
    p.end()
    assert painted_pixels(img) > 0


def test_style_manager_gradient_for_dark_and_near_white():
    dark = SM._get_gradient("#202020", 120)
    white = SM._get_gradient("#ffffff", 120)
    assert dark.startswith("background: qlineargradient") and "rgba(" in dark
    assert dark != white
    top_stop = white.split("stop: 0 ")[1].split(",")[0:3]
    assert "255" in top_stop[0]


def test_style_manager_preserves_alpha():
    assert ", 0.50)" in SM._get_gradient(QColor(10, 20, 30, 128).name(QColor.NameFormat.HexArgb))


@pytest.mark.parametrize(
    "config,state",
    [
        ({}, 'off'),
        ({'type': 'forbidden'}, 'off'),
        ({'type': 'sun', 'entity_id': 's'}, 'on'),
        ({'type': 'lock', 'entity_id': 'l'}, 'jammed'),
        ({'type': 'lock', 'entity_id': 'l'}, 'locked'),
        ({'type': 'switch', 'entity_id': 'x', 'color': '#ff0000'}, 'on'),
        ({'type': 'switch', 'entity_id': 'x'}, 'off'),
        ({'type': 'script', 'entity_id': 'x'}, 'off'),
        ({'type': 'media_player', 'entity_id': 'x'}, 'playing'),
    ],
)
@pytest.mark.parametrize("style", ['Gradient', 'Flat'])
def test_style_manager_applies_stylesheet_for_all_states(make, config, state, style):
    b = make(config)
    b.button_style = style
    b._state = state
    SM.apply_style(b)
    assert b.styleSheet().strip()
    assert "DashboardButton" in b.styleSheet()


@pytest.mark.parametrize("state", ['jammed', 'unlocked', 'open'])
def test_lock_that_is_not_locked_uses_alert_color_regardless_of_config(make, state):
    b = make({'type': 'lock', 'entity_id': 'l', 'color': '#00ff00'})
    b._state = state
    b.button_style = 'Flat'
    SM.apply_style(b)
    assert '#c4321f' in b.styleSheet()
    assert '#00ff00' not in b.styleSheet()


def test_flat_style_has_no_gradient(make):
    b = make({'type': 'switch', 'entity_id': 'x'})
    b.button_style = 'Flat'
    b._state = 'on'
    SM.apply_style(b)
    assert 'qlineargradient' not in b.styleSheet()
    b.button_style = 'Gradient'
    SM.apply_style(b)
    assert 'qlineargradient' in b.styleSheet()


def test_forbidden_style_has_no_hover_rule(make):
    b = make({'type': 'forbidden'})
    SM.apply_style(b)
    assert ':hover' not in b.styleSheet()


def test_track_background_seed_is_stable_across_runs(make, monkeypatch):
    import zlib

    b = make(cfg('media_player', span_x=2, span_y=2))
    b.resize(200, 200)
    b.set_media_state({'state': 'playing', 'attributes': {'media_title': 'Song', 'media_artist': 'Band'}})
    seeds = []
    real = b._ensure_anim_bg_layers
    monkeypatch.setattr(b, "_ensure_anim_bg_layers", lambda seed: (seeds.append(seed), real(seed)))
    assert not b.grab().isNull()
    assert seeds and seeds[0] == zlib.crc32(b"SongBand")


def test_resize_handle_fade_restarts_only_for_a_new_target(make):
    b = make(cfg('switch'))
    starts = []
    b.resize_anim.start = lambda *a: starts.append(b.resize_anim.endValue())
    b._fade_resize_handle(1.0)
    b._fade_resize_handle(1.0)
    b._fade_resize_handle(0.0)
    assert starts == [1.0, 0.0]


@pytest.mark.parametrize(
    "btype,state,extra,tone",
    [
        ('lock', 'locked', {}, 'neutral'),
        ('lock', 'unlocked', {}, 'alert'),
        ('curtain', 'open', {}, 'neutral'),
        ('script', 'off', {}, 'neutral'),
        ('script', 'on', {}, 'on'),
        ('switch', 'on', {}, 'on'),
        ('switch', 'off', {}, 'neutral'),
        ('automation', 'on', {}, 'on'),
        ('automation', 'on', {'action': 'trigger'}, 'neutral'),
        ('climate', 'heating', {}, 'heating'),
        ('climate', 'on', {}, 'neutral'),
        ('climate', 'heating', {'own_color': True}, 'on'),
        ('climate', 'on', {'own_color': True}, 'on'),
        ('climate', 'off', {'own_color': True}, 'neutral'),
        ('climate', 'cooling', {'color': '#6A1B9A'}, 'cooling'),  # only when it was asked for
        ('vacuum', 'cleaning', {}, 'on'),
        ('vacuum', 'docked', {}, 'neutral'),
        ('vacuum', 'error', {}, 'alert'),
        ('alarm_control_panel', 'armed_home', {}, 'neutral'),
        ('alarm_control_panel', 'triggered', {}, 'alert'),
        ('input_number', '5', {'color': '#ff0000'}, 'neutral'),
        ('3d_printer', 'RUNNING', {}, 'on'),
        ('3d_printer', 'Error', {}, 'alert'),
        ('3d_printer', 'idle', {}, 'neutral'),
        ('media_player', 'playing', {}, 'on'),
        ('media_player', 'standby', {}, 'neutral'),
    ],
)
def test_a_tile_is_coloured_only_when_that_means_something(make, btype, state, extra, tone):
    b = make(cfg(btype, **extra))
    b._state = state
    assert styles_mod.tile_tone(b) == tone


@pytest.mark.parametrize("color", ['#4285F4', '#34A853', '#FF6D01', '#0078d4', '#000000'])
def test_white_text_is_readable_on_a_tile_that_is_on(color):
    shade, dark_text = styles_mod.readable(color)
    assert not dark_text and styles_mod._white_contrast(shade) >= 4.5


def test_a_pale_tile_gets_dark_text():
    assert styles_mod.readable('#FFEE88') == ('#FFEE88', True)


def test_small_gauge_shows_its_name(make):
    with_name, without = (
        make(cfg('widget', display_style='gauge')),
        make(cfg('widget', display_style='gauge', label='')),
    )
    assert with_name.grab().toImage() != without.grab().toImage()


def test_a_button_entity_does_not_show_when_it_was_last_pressed(make):
    b = make(cfg('switch', entity_id='input_button.doorbell'))
    b.apply_ha_state({'state': '2026-01-01T10:00:00+00:00', 'attributes': {}})
    assert b.name_label.text() == 'Thing' and b.state_label.isHidden()


def shown(b):
    return [label.text() for label in (b.name_label, b.state_label) if not label.isHidden()]


def white_pixmap(w=200, h=200):
    pixmap = QPixmap(w, h)
    pixmap.fill(Qt.GlobalColor.white)
    return pixmap


def test_a_playing_tile_follows_the_song(make):
    b = make(cfg('media_player'))
    for title in ('One', 'Two'):
        b.set_media_state({'state': 'playing', 'attributes': {'media_title': title}})
        assert shown(b) == ['Thing', title]
    b.set_media_state({'state': 'idle', 'attributes': {}})
    assert shown(b) == ['Thing', 'Idle']


def contrast_at(b, image, x, y):
    ratio = image.devicePixelRatio()
    return styles_mod._white_contrast(image.pixelColor(int(x * ratio), int(y * ratio)).name())


@pytest.mark.parametrize("state", ['idle', 'error'])
@pytest.mark.parametrize(
    "btype,span", [('camera', (1, 1)), ('camera', (2, 2)), ('3d_printer', (2, 2)), ('3d_printer', (4, 2))]
)
def test_white_text_is_readable_on_a_white_picture(make, btype, span, state):
    b = make(cfg(btype, span_x=span[0], span_y=span[1]))
    b.apply_ha_state({'state': state, 'attributes': {}})
    b.set_camera_image(white_pixmap())
    assert b.picture is not None
    b.readings = [('', '')]  # the shade behind them, without the text
    b.name_label.setText(' ')
    b.state_label.setText(' ')
    behind = b.grab().toImage()
    for label in (b.name_label, b.state_label):
        if not label.isHidden():
            assert contrast_at(b, behind, b.width() / 2, label.geometry().center().y()) >= 4.5
    for y in (14, 20, 27):  # the readings' text
        assert contrast_at(b, behind, b.width() / 2, y) >= 4.5


@pytest.mark.parametrize("span", [(2, 1), (1, 2), (2, 2)])
def test_song_and_controls_are_readable_on_a_white_cover(make, monkeypatch, span):
    circles = []
    real = painter_mod._draw_control
    monkeypatch.setattr(
        painter_mod, '_draw_control', lambda p, b, icon, circle: (circles.append(circle), real(p, b, '', circle))
    )
    b = make(cfg('media_player', span_x=span[0], span_y=span[1]))
    b.set_media_state({'state': 'playing', 'attributes': {'media_title': 'Song'}})
    b.set_album_art(white_pixmap())
    b.name_label.setText(' ')
    b.state_label.setText(' ')
    behind = b.grab().toImage()
    for label in (b.name_label, b.state_label):
        assert contrast_at(b, behind, b.width() / 2, label.geometry().center().y()) >= 4.5
    for circle in circles[-3:]:
        assert QRectF(b.rect()).contains(circle) and circle.bottom() <= b.name_label.y() + 1
        assert contrast_at(b, behind, circle.center().x(), circle.center().y()) >= 3  # an icon, not text


@pytest.mark.parametrize("style", ['gauge', 'history'])
def test_a_drawing_beside_the_text_leaves_room_for_it(make, style):
    b = make(cfg('widget', display_style=style, span_x=2, label='A sensor with a rather long name'))
    b._histories = {'widget.x': ([20.0] * 24, False)}
    b.apply_ha_state({'state': '47', 'attributes': {}})
    b.grab()
    text = QFontMetrics(b.name_label.font()).horizontalAdvance(max(b.name_label.text().split('\n'), key=len))
    size = painter_mod.drawing_size(b) if style == 'gauge' else painter_mod.WIDE_DRAWING
    assert b.name_label.x() + text <= painter_mod._corner(b, size, size).left()


@pytest.mark.parametrize("span", [(1, 1), (2, 1), (1, 2), (2, 2), (3, 2)])
def test_a_display_style_moves_nothing_on_the_tile(make, span):
    """The style adds a drawing; the icon, the value and the name stay where they are on a normal tile."""

    def shown(style, value):
        b = make(cfg('widget', display_style=style, span_x=span[0], span_y=span[1]))
        b.set_value(value)
        b.grab()
        texts = b.value_label.text(), b.name_label.text(), b.state_label.text(), b.headline
        return b, (*texts, b.value_label.geometry(), b.name_label.geometry())

    for style, drawing in (('gauge', 'dial'), ('bar', 'level'), ('perimeter', 'edge')):
        b, tile = shown(style, '47')
        assert tile == shown('normal', '47')[1] and getattr(b, drawing) is not None
        assert getattr(shown(style, 'Rinsing')[0], drawing) is None  # a word is not a level


@pytest.mark.parametrize("span", [(2, 1), (1, 2), (2, 2), (4, 3)])
def test_media_controls_are_drawn_where_a_click_works(make, monkeypatch, span):
    drawn = {}
    monkeypatch.setattr(painter_mod, '_draw_control', lambda p, b, icon, circle: drawn.update({icon: circle}))
    b = make(cfg('media_player', span_x=span[0], span_y=span[1], animated_bg=False))
    b.set_media_state({'state': 'playing', 'attributes': {}})
    b.grab()
    actions = {Icons.PREVIOUS: 'media_previous_track', Icons.PAUSE: 'media_play_pause', Icons.NEXT: 'media_next_track'}
    assert drawn.keys() == actions.keys()
    for icon, circle in drawn.items():
        for x in (circle.left() + 2, circle.right() - 2):
            assert b._media_action_at(QPointF(x, circle.center().y()).toPoint()) == actions[icon]


@pytest.mark.parametrize("unit,wind", [(None, '3.9 m/s'), ('km/h', '3.9 m/s'), ('mph', '14 mph'), ('m/s', '14 m/s')])
def test_weather_shows_humidity_and_wind(make, unit, wind):
    b = make(cfg('weather', span_x=2))
    attrs = {'temperature': 17, 'humidity': 63, 'wind_speed': 14, 'wind_speed_unit': unit}
    b.apply_ha_state({'state': 'sunny', 'attributes': {k: v for k, v in attrs.items() if v is not None}})
    assert [text for _, text in b.readings] == ['63%', wind]
    before = b.grab().toImage()
    b.apply_ha_state({'state': 'sunny', 'attributes': {**attrs, 'humidity': 64, 'wind_speed_unit': unit or 'km/h'}})
    assert b.readings[0][1] == '64%' and b.grab().toImage() != before


def test_the_sun_tile_counts_down_between_updates(make):
    b = make(cfg('sun'))
    soon, later = (datetime.now(timezone.utc) + timedelta(hours=h, minutes=5) for h in (2, 5))
    b.apply_ha_state({'state': 'above_horizon', 'attributes': {'next_setting': later.isoformat()}})
    assert shown(b) == ['5h', 'Until sunset']
    b.sun_next_setting = soon.isoformat()
    for _ in range(90):
        b._tick_animated_bg()
    assert shown(b) == ['2h', 'Until sunset']


def test_a_bounce_keeps_the_tiles_margins(make):
    b = make(cfg('switch'))
    before = b.layout().contentsMargins()
    b.bounce_offset = 3.0
    b.bounce_offset = 0.0
    assert b.layout().contentsMargins() == before


@pytest.mark.parametrize("offline", [False, True])
@pytest.mark.parametrize(
    "btype,extra",
    [
        ('switch', {}),
        ('input_number', {}),
        ('widget', {'display_style': 'gauge'}),
        ('widget', {'display_style': 'bar'}),
        ('3d_printer', {}),
        ('weather', {}),
        ('media_player', {}),
    ],
)
@pytest.mark.parametrize("span", [(1, 1), (2, 1), (3, 1)])
def test_a_long_name_never_runs_into_the_icon(make, btype, extra, span, offline):
    load_mdi_font()
    b = make(cfg(btype, label='A long name for this thing in the workshop', span_x=span[0], span_y=span[1], **extra))
    b.apply_ha_state({'state': '5', 'attributes': {'humidity': 5, 'wind_speed': 5}})
    b.set_connection_lost(offline)
    b.grab()
    assert b.name_label.height() >= b.name_label.sizeHint().height() - 4  # the blank edge of two lines of 12
    if not b.value_label.isHidden() and b.value_label.text():
        assert b.value_label.geometry().bottom() <= b.name_label.geometry().top()


@pytest.mark.parametrize("language", ['en', 'ar', 'he', 'ja'])
def test_progress_line_stays_clear_of_the_temperatures(make, monkeypatch, language):
    load_mdi_font()
    init_localization(language)
    try:
        monkeypatch.setattr(db, 'printer_values', lambda b: painter_mod.PrinterValues(42.0, '215°C', '60°C'))
        b = make(cfg('3d_printer', span_x=2))
        b.apply_ha_state({'state': 'printing', 'attributes': {}})
        b.grab()
        assert b.level == 0.42 and len(b.readings) == 2
        assert b.name_label.y() - 7 >= 27  # the line's top, under text that is centred on 20
        assert b.state_label.height() >= b.state_label.sizeHint().height()  # nothing of the word is cut off
    finally:
        init_localization('en')


def test_the_line_of_a_day_ends_with_the_reading_of_now(make):
    b = make(cfg('widget', display_style='history', span_x=2, span_y=2))
    b._histories = {'widget.x': ([20.0] * 24, False)}  # a tile on its own is its own window
    b.apply_ha_state({'state': '68', 'attributes': {'unit_of_measurement': '°F', 'device_class': 'temperature'}})
    assert b.day == [20.0] * 24 + [68.0] and b.headline[0]
    b._histories = {'widget.x': ([0.5] * 24, True)}  # what a meter counted is not its reading
    assert b.day == [0.5] * 24
    b._histories = {'widget.x': ([20.0] * 5, False)}
    assert b.day == []
    b._histories = {'widget.x': ([20.0] * 24, False)}
    for no_number in ('unknown', 'nan', 'inf'):
        b.apply_ha_state({'state': no_number, 'attributes': {}})
        assert b.day == []


@pytest.mark.parametrize("language", ['en', 'he'])
def test_the_line_of_a_day_never_runs_ahead_of_its_dot(make, language):
    init_localization(language)
    b = make(cfg('widget', display_style='history', span_x=2, span_y=2))
    b.apply_ha_state({'state': '0', 'attributes': {'unit_of_measurement': 'W'}})
    without = b.grab().toImage()
    b._histories = {'widget.x': ([0.0, 2000.0] * 12, False)}  # as steep as it gets
    b.update_content()
    b.grab()  # the new text is laid out
    b.set_entry_fraction(0)
    dot = b.grab().toImage()
    drawn = [y for x in range(b.width()) for y in range(b.height()) if dot.pixelColor(x, y) != without.pixelColor(x, y)]
    assert drawn and max(drawn) - min(drawn) <= 10  # only the dot


@pytest.mark.parametrize("span", [(1, 1), (2, 1), (1, 2), (2, 2), (4, 3)])
@pytest.mark.parametrize("hours", [[5.0] * 24, [0.0] * 24, [-4.0, 9.0] * 12, [0.0, 2000.0, 3.0] * 5])
def test_the_line_of_a_day_is_drawn_inside_every_tile(make, span, hours):
    b = make(cfg('widget', display_style='history', span_x=span[0], span_y=span[1], label='Four words of name'))
    b.apply_ha_state({'state': '5', 'attributes': {'unit_of_measurement': 'W'}})
    without = b.grab().toImage()
    b._histories = {'widget.x': (hours, False)}
    b.update_content()
    b.grab()  # the new text is laid out
    with_line = b.grab().toImage()
    assert with_line != without
    edge = [(x, y) for x in range(2, b.width() - 2, 3) for y in (3, b.height() - 4)]
    assert all(with_line.pixelColor(x, y) == without.pixelColor(x, y) for x, y in edge)


@pytest.mark.parametrize("color,lighter", [('', True), ('#8b0000', False)])
def test_only_the_standard_blue_is_lighter_on_a_dark_tile(make, color, lighter):
    b = make(cfg('widget', display_style='bar', color=color))
    b.theme_manager = ThemeManager()
    b.theme_manager.set_theme('dark')
    b.set_value('47')
    b.update_style()
    accent = b.theme_manager.get_colors()['accent']
    assert painter_mod._drawing_colors(b)[0] == (QColor(accent).lighter(115) if lighter else QColor(color))


def test_a_bar_makes_way_for_the_temperatures_of_a_printer(make):
    b = make(cfg('widget', display_style='bar', span_x=2))
    b.set_value('47')
    b.grab()
    lines = []
    for readings in ((), (('x', '215°C'),)):
        b.readings = readings
        image = QImage(b.size(), QImage.Format.Format_ARGB32)
        image.fill(0)
        painter = QPainter(image)
        painter_mod._draw_level(painter, b)
        painter.end()
        lines.append(next(y for y in range(b.height()) if image.pixelColor(b.width() // 2, y).alpha()))
    beside, above = lines
    assert beside < painter_mod._ICON_Y + 2 < above < b.name_label.y()


@pytest.mark.parametrize("effect", ['Liquid Mercury', 'Shooting Star', 'Silver Thread'])
def test_a_border_effect_leaves_a_meter_on_the_edge_readable(make, effect):
    b = make(cfg('widget', display_style='perimeter', span_x=2, span_y=2))
    b.set_value('50')
    b.set_border_effect(effect)
    b.grab()
    before = b.grab().toImage()
    b._anim_progress = 0.4
    b.anim.setStartValue(0.4)
    b._show_border_effect = True
    image = b.grab().toImage()
    assert all(image.pixelColor(x, b.height() - 1) == before.pixelColor(x, b.height() - 1) for x in range(20, 170))
