"""Pixel snapshots of tiles and overlays, so drawing code can be refactored safely.

The first run writes render_snapshots.json next to this file; later runs must
render every case identically. Delete the JSON to accept an intended change.
Time is frozen so the sun tile and anything clock-based render the same.
"""

import hashlib
import json
from datetime import datetime as _datetime, timezone
from pathlib import Path

import pytest
from PyQt6.QtCore import QPropertyAnimation, QRect
from PyQt6.QtGui import QColor, QPixmap
from PyQt6.QtWidgets import QWidget

from ui.widgets import dashboard_button_painter as painter_mod
from ui.widgets import overlays as ov

BASELINE = Path(__file__).with_name("render_snapshots.json")
FIXED_NOW = _datetime(2026, 6, 21, 12, 0, tzinfo=timezone.utc)


class _FrozenDatetime(_datetime):
    @classmethod
    def now(cls, tz=None):
        return FIXED_NOW if tz else FIXED_NOW.replace(tzinfo=None)


def _digest(widget) -> str:
    image = widget.grab().toImage()
    return hashlib.md5(bytes(image.constBits().asstring(image.sizeInBytes()))).hexdigest()


PRINTER_STATES = {
    'sensor.p_state': {'state': 'printing', 'attributes': {}},
    'sensor.p_progress': {'state': '42', 'attributes': {}},
    'sensor.p_nozzle': {'state': '215.4', 'attributes': {'unit_of_measurement': '°C'}},
    'sensor.p_nozzle_t': {'state': '220', 'attributes': {}},
    'sensor.p_bed': {'state': '59.8', 'attributes': {'unit_of_measurement': '°C'}},
    'sensor.p_bed_t': {'state': '60', 'attributes': {}},
}
PRINTER_CFG = {
    'printer_state_entity': 'sensor.p_state',
    'printer_progress_entity': 'sensor.p_progress',
    'printer_nozzle_entity': 'sensor.p_nozzle',
    'printer_nozzle_target_entity': 'sensor.p_nozzle_t',
    'printer_bed_entity': 'sensor.p_bed',
    'printer_bed_target_entity': 'sensor.p_bed_t',
}


def _tile_cases():
    spans = [(1, 1), (2, 1), (1, 2), (2, 2), (3, 2)]
    media_state = {'state': 'playing', 'attributes': {'media_title': 'Song', 'media_artist': 'Band'}}
    sun_state = {
        'state': 'above_horizon',
        'attributes': {
            'next_rising': '2026-06-22T03:30:00+00:00',
            'next_setting': '2026-06-21T19:45:00+00:00',
            'elevation': 35.5,
            'rising': False,
        },
    }
    for span in spans:
        for label in ('Media', ''):
            yield (
                f"media-{span}-{label or 'nolabel'}",
                {'type': 'media_player', 'label': label, 'animated_bg': False},
                span,
                media_state,
                None,
            )
            yield (
                f"media-art-{span}-{label or 'nolabel'}",
                {'type': 'media_player', 'label': label},
                span,
                media_state,
                'art',
            )
        for state in ('printing', 'idle', 'paused'):
            yield (
                f"printer-{span}-{state}",
                {'type': '3d_printer', 'label': 'Printer', **PRINTER_CFG},
                span,
                {'state': state, 'attributes': {}},
                None,
            )
        for style in ('normal', 'gauge', 'bar', 'perimeter'):
            for label, color in (('Temp', None), ('', '#ff00aa'), ('', '#3c3c3c')):
                cfg = {'type': 'widget', 'label': label, 'display_style': style, 'sensor_min': 0, 'sensor_max': 40}
                if color:
                    cfg['color'] = color
                name = f"widget-{span}-{style}" + (f"-{color}" if color else "")
                yield name, cfg, span, {'state': '21.5', 'attributes': {'unit_of_measurement': 'W'}}, None
        if span[1] == 1:
            for rising in (True, False):
                st = {**sun_state, 'attributes': {**sun_state['attributes'], 'rising': rising}}
                yield f"sun-{span}-{rising}", {'type': 'sun', 'label': 'Sun'}, span, st, None
        for btype, state in (
            ('switch', 'on'),
            ('climate', 'heat'),
            ('weather', 'sunny'),
            ('lock', 'locked'),
            ('curtain', 'open'),
            ('vacuum', 'cleaning'),
            ('lawn_mower', 'mowing'),
            ('alarm_control_panel', 'armed_home'),
            ('input_number', '5'),
        ):
            st = {'state': state, 'attributes': {'temperature': 21, 'min': 0, 'max': 10, 'step': 1}}
            yield f"{btype}-{span}", {'type': btype, 'label': btype.title()}, span, st, None


@pytest.mark.parametrize("times", ["normal", "garbled", "missing", "past"])
@pytest.mark.parametrize("sun_state", ["above_horizon", "below_horizon"])
@pytest.mark.parametrize("span", [(1, 1), (2, 1), (1, 2)])
def test_sun_tile_renders_like_baseline(qtbot, monkeypatch, snapshots, times, sun_state, span):
    from ui.widgets.dashboard_button import DashboardButton

    monkeypatch.setattr(painter_mod, 'datetime', _FrozenDatetime)
    attrs = {
        'normal': {'next_rising': '2026-06-22T03:30:00+00:00', 'next_setting': '2026-06-21T19:45:00Z'},
        'garbled': {'next_rising': 'soon', 'next_setting': 'later'},
        'missing': {},
        'past': {'next_rising': '2026-06-21T03:30:00+00:00', 'next_setting': '2026-06-21T11:00:00+00:00'},
    }[times]
    host = QWidget()
    qtbot.addWidget(host)
    btn = DashboardButton(0, {'type': 'sun', 'entity_id': 'sun.sun', 'label': 'Sun'}, parent=host)
    btn.set_spans(*span)
    btn.apply_ha_state({'state': sun_state, 'attributes': {**attrs, 'elevation': 12.0, 'rising': True}})
    for anim in btn.findChildren(QPropertyAnimation):
        anim.stop()
    _check(snapshots, f"sun:{span}-{sun_state}-{times}", _digest(btn))


@pytest.mark.parametrize("state", ["printing", "unavailable", "offline", "error"])
@pytest.mark.parametrize("camera", [False, True])
@pytest.mark.parametrize("span", [(2, 2), (4, 2), (3, 2), (2, 1), (1, 2), (1, 1)])
def test_printer_tile_renders_like_baseline(qtbot, monkeypatch, snapshots, state, camera, span):
    from ui.widgets.dashboard_button import DashboardButton

    host = QWidget()
    host._entity_states = dict(PRINTER_STATES)
    qtbot.addWidget(host)
    cfg = {'type': '3d_printer', 'entity_id': 'sensor.p_state', 'label': 'Printer', **PRINTER_CFG}
    btn = DashboardButton(0, cfg, parent=host)
    btn.set_spans(*span)
    btn.apply_ha_state({'state': state, 'attributes': {}})
    if camera:
        frame = QPixmap(160, 90)
        frame.fill(QColor('#7a2a4a'))
        btn.set_camera_image(frame)
    for anim in btn.findChildren(QPropertyAnimation):
        anim.stop()
    _check(snapshots, f"printer:{span}-{state}-{'cam' if camera else 'nocam'}", _digest(btn))


@pytest.mark.parametrize("cached", [True, False])
@pytest.mark.parametrize("label", ["Door", ""])
@pytest.mark.parametrize("span", [(1, 1), (2, 2)])
def test_camera_tile_renders_like_baseline(qtbot, snapshots, cached, label, span):
    from ui.widgets.dashboard_button import DashboardButton

    host = QWidget()
    qtbot.addWidget(host)
    btn = DashboardButton(0, {'type': 'camera', 'entity_id': 'camera.x', 'label': label}, parent=host)
    btn.set_spans(*span)
    frame = QPixmap(160, 90)
    frame.fill(QColor('#2a7a4a'))
    if cached:
        btn.set_camera_image(frame)
    else:
        btn._last_camera_pixmap = frame  # no cached rounded frame yet
        btn._cached_display_pixmap = None
    for anim in btn.findChildren(QPropertyAnimation):
        anim.stop()
    _check(snapshots, f"camera:{span}-{label or 'nolabel'}-{'cached' if cached else 'raw'}", _digest(btn))


@pytest.fixture(autouse=True)
def stable_environment(qapp):
    """The same globals however the suite ran before: icon font loaded, English UI,
    and the style's own palette (ThemeManager.set_theme replaces the app palette)."""
    from core.localization_manager import init_localization
    from ui.icons import load_mdi_font

    load_mdi_font()
    init_localization("en")
    qapp.setPalette(qapp.style().standardPalette())


@pytest.fixture(scope="module")
def snapshots():
    recorded = {}
    yield recorded
    if not BASELINE.exists():
        BASELINE.write_text(json.dumps(recorded, indent=1, sort_keys=True))


def _check(snapshots, name, digest):
    snapshots[name] = digest
    if BASELINE.exists():
        assert json.loads(BASELINE.read_text()).get(name) == digest, f"{name} renders differently"


@pytest.mark.parametrize("case", list(_tile_cases()), ids=lambda c: c[0])
def test_tile_renders_like_baseline(qtbot, monkeypatch, snapshots, case):
    from ui.widgets.dashboard_button import DashboardButton

    name, cfg, (sx, sy), state, art = case
    monkeypatch.setattr(painter_mod, 'datetime', _FrozenDatetime)
    host = QWidget()
    host._entity_states = dict(PRINTER_STATES)
    qtbot.addWidget(host)
    cfg = {'entity_id': f"{cfg['type']}.x", **cfg, 'span_x': sx, 'span_y': sy}
    btn = DashboardButton(0, cfg, parent=host)
    btn.set_spans(sx, sy)
    btn.apply_ha_state(state)
    if art:
        pixmap = QPixmap(64, 48)
        pixmap.fill(QColor('#3366aa'))
        btn.set_album_art(pixmap)
    for anim in btn.findChildren(QPropertyAnimation):
        anim.stop()
    _check(snapshots, f"tile:{name}", _digest(btn))


TARGET = QRect(0, 0, 360, 260)
START = QRect(0, 0, 90, 80)


def _overlay_cases():
    printer_state = {'state': 'printing', 'attributes': {}}
    modes = {'supported_color_modes': ['color_temp', 'hs'], 'color_mode': 'color_temp', 'color_temp_kelvin': 3000}
    for name, tile_type, state in (
        ("dimmer", 'switch', {'state': 'on', 'attributes': {'brightness': 102}}),
        ("dimmer-colour", 'switch', {'state': 'on', 'attributes': {'brightness': 102, **modes}}),
        ("dimmer-off", 'switch', {'state': 'off', 'attributes': {'supported_color_modes': ['rgb']}}),
        ("dimmer-cover", 'curtain', {'state': 'open', 'attributes': {'current_position': 40}}),
    ):
        yield (
            name,
            lambda: ov.DimmerOverlay(),
            lambda o, tile_type=tile_type, state=state: o.start_morph(
                START, TARGET, state, "Lamp", tile_type=tile_type, color=QColor('#ffd700')
            ),
        )
    for mode in ('heat', 'cool', 'off'):

        def climate(o, mode=mode):
            o.configure_temperature_range(5, 35, 0.5, 'celsius')
            o.start_morph(
                START,
                TARGET,
                (21.5,),
                "Climate",
                color=QColor('#ea4335'),
                current_state={
                    'state': mode,
                    'attributes': {
                        'hvac_modes': ['heat', 'cool', 'off', 'auto'],
                        'fan_modes': ['auto', 'low', 'high'],
                        'fan_mode': 'low',
                        'current_temperature': 20.1,
                        'temperature': 21.5,
                    },
                },
            )

        yield f"climate-{mode}", lambda: ov.ClimateOverlay(), climate

    number = {'state': '3680', 'attributes': {'min': 0, 'max': 11000, 'step': 10, 'unit_of_measurement': 'W'}}
    yield "number", lambda: ov.NumberOverlay(), lambda o: o.start_morph(START, TARGET, number, "Power", icon='x')

    def crowded_climate(o):
        o.configure_temperature_range(5, 35, 0.5, 'celsius')
        o.start_morph(
            START,
            TARGET,
            (21.5,),
            "Climate",
            current_state={
                'state': 'dry',
                'attributes': {
                    'hvac_modes': ['off', 'heat', 'cool', 'auto', 'dry', 'fan_only', 'heat_cool'],
                    'fan_modes': ['auto', 'min', 'low', 'medium', 'high', 'max', 'turbo', 'eco'],
                    'fan_mode': 'turbo',
                    'temperature': 21.5,
                },
            },
        )

    yield "climate-crowded", lambda: ov.ClimateOverlay(), crowded_climate
    yield (
        "printer",
        lambda: ov.PrinterOverlay(),
        lambda o: o.start_morph(START, TARGET, "Printer", color=QColor('#ff6d00'), current_state=printer_state),
    )
    for variant in ("paused", "confirm", "narrow"):

        def printer(o, variant=variant):
            heat = {'hotend_actual': 215, 'hotend_target': 220, 'bed_actual': 60, 'progress': 42}
            state = {'state': 'paused' if variant == 'paused' else 'printing', 'attributes': heat}
            target = QRect(0, 0, 200, 260) if variant == "narrow" else TARGET
            o.start_morph(START, target, "Printer", current_state=state)
            o._confirm_stop_mode = variant == "confirm"

        yield f"printer-{variant}", lambda: ov.PrinterOverlay(), printer
    yield (
        "weather",
        lambda: ov.WeatherOverlay(),
        lambda o: o.start_morph(START, TARGET, {'state': 'sunny', 'attributes': {'temperature': 21}}, [], "Weather"),
    )
    forecasts = [
        {'datetime': '2036-06-22T12:00:00+00:00', 'condition': 'rainy', 'temperature': 18, 'templow': 11},
        {'datetime': '2036-06-23T12:00:00+00:00', 'condition': 'cloudy', 'temperature': 20},
        {'datetime': 'not a date', 'condition': 'snowy', 'temperature': -2, 'templow': -7},
        {'datetime': '2036-06-25T12:00:00+00:00', 'condition': 'sunny', 'temperature': 25, 'templow': 14},
    ]
    for count in (2, 4):
        yield (
            f"weather-forecast-{count}",
            lambda: ov.WeatherOverlay(),
            lambda o, count=count: o.start_morph(
                START,
                TARGET,
                {'state': 'partlycloudy', 'attributes': {'temperature': 19.4, 'temperature_unit': '°C'}},
                forecasts[:count],
                "Weather",
            ),
        )
    yield "camera", lambda: ov.CameraOverlay(), lambda o: o.start_morph(START, TARGET, "Camera", pip_available=True)
    for cls, state in ((ov.MowerOverlay, 'mowing'), (ov.VacuumOverlay, 'docked')):
        yield (
            f"{cls.__name__}-{state}",
            cls,
            lambda o, state=state: o.start_morph(
                START, TARGET, "Robot", current_state={'state': state, 'attributes': {'battery_level': 80}}
            ),
        )
    for keypad in (False, True):

        def alarm(o, keypad=keypad):
            o.configure_modes(['arm_home', 'arm_away', 'arm_night'])
            o.configure_code(True, True)
            o.start_morph(START, TARGET, "Alarm", current_state={'state': 'disarmed', 'attributes': {}})
            if keypad:
                o._set_pending_action('arm_home')
                o._entered_code = '12'

        yield f"alarm-keypad-{keypad}", lambda: ov.AlarmOverlay(), alarm


@pytest.mark.parametrize("case", list(_overlay_cases()), ids=lambda c: c[0])
def test_overlay_renders_like_baseline(qtbot, snapshots, case):
    name, make, start = case
    host = QWidget()
    host.resize(400, 300)
    qtbot.addWidget(host)
    overlay = make()
    overlay.setParent(host)
    start(overlay)
    for anim in overlay.findChildren(QPropertyAnimation):
        anim.stop()
    overlay.set_morph_progress(1.0)
    overlay.set_border_progress(1.0)
    overlay.set_content_opacity(1.0)
    _check(snapshots, f"overlay:{name}", _digest(overlay))
