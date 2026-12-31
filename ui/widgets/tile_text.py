"""What tiles and cards say: the state in words, values, and whether it is worth a colour. No widgets here."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

from PyQt6.QtCore import QLocale, Qt
from PyQt6.QtGui import QFont, QFontMetrics, QTextLayout, QTextOption

from core.localization_manager import current_language, is_rtl, t
from core.temperature_utils import convert_temperature, format_temperature, is_temperature_entity
from core.utils import SYSTEM_FONT
from ui.icons import get_icon

# Home Assistant states with a translation under "tile_state"
_WORDS = frozenset(
    {
        'on',
        'off',
        'open',
        'closed',
        'opening',
        'closing',
        'locked',
        'unlocked',
        'locking',
        'unlocking',
        'jammed',
        'docked',
        'cleaning',
        'mowing',
        'returning',
        'paused',
        'idle',
        'error',
        'playing',
        'printing',
        'finished',
        'offline',
        'unknown',
        'home',
        'away',
    }
)
_CLIMATE_WORDS = frozenset({'heat', 'cool', 'auto', 'dry', 'fan_only', 'heat_cool'})
_ALARM_WORDS = {
    'armed_home': 'armed_home',
    'armed_away': 'armed_away',
    'armed_night': 'armed_night',
    'armed_vacation': 'armed_vacation',
    'armed_custom_bypass': 'armed_bypass',
    'disarmed': 'disarmed',
    'arming': 'arming',
    'pending': 'pending',
    'disarming': 'disarming',
    'triggered': 'triggered',
}


def state_word(state) -> str:
    """'docked' -> 'Docked', in the app's language where there is a word for it."""
    state = str(state or 'unknown')
    state = {'unavailable': 'offline', 'not_home': 'away'}.get(state, state)
    if state in _CLIMATE_WORDS:
        return t(f'overlay.climate.{state}')
    if state in _WORDS:
        return t(f'tile_state.{state}')
    if state in _ALARM_WORDS:
        return t(f'overlay.alarm.state_{_ALARM_WORDS[state]}')
    return state[:1].upper() + state[1:].replace('_', ' ')


# Modes of humidifiers and water heaters with a translation under "mode"
_MODES = frozenset(
    {
        'normal',
        'eco',
        'boost',
        'comfort',
        'sleep',
        'baby',
        'electric',
        'performance',
        'high_demand',
        'heat_pump',
        'gas',
    }
)


def option_word(option: str) -> str:
    """A mode or an option of a dropdown: 'heat_pump' -> 'Heat pump', but one that somebody typed stays as it is."""
    if option in _MODES:
        return t(f'mode.{option}')
    if option == 'auto':
        return t('overlay.climate.auto')
    return option if option != option.lower() or ' ' in option else state_word(option)


# Every 3D printer integration has its own names for the same thing.
_PRINTER_STATES = {
    'running': 'printing',
    'prepare': 'preparing',
    'pause': 'paused',
    'pausing': 'paused',
    'operational': 'idle',
    'ready': 'idle',
    'standby': 'idle',
    'complete': 'finished',
    'completed': 'finished',
    'finish': 'finished',
    'unavailable': 'offline',  # what a printer says when it is switched off
}


def printer_state(state) -> str:
    state = str(state or 'unknown').lower()
    return 'error' if 'error' in state else _PRINTER_STATES.get(state, state)


def percent(btn_type: str, attrs: dict) -> int | None:
    """0 to 100: how bright a light is, how far a cover is open, how fast a fan runs."""
    key, full = {'curtain': ('current_position', 100), 'fan': ('percentage', 100)}.get(btn_type, ('brightness', 255))
    try:
        return round(float(attrs[key]) * 100 / full)
    except (KeyError, TypeError, ValueError):
        return None


@dataclass(frozen=True)
class Day:
    """One day of a weather forecast, ready to show."""

    name: str
    condition: str
    high: str
    low: str
    rain: str
    is_today: bool


def app_locale() -> QLocale:
    """For names of days and months in the app's language. Qt has Serbian in Cyrillic; the app's is in Latin letters."""
    return QLocale({'sr': 'sr-Latn'}.get(current_language(), current_language()))


def clock(local: datetime) -> str:
    """A time of day, as the computer writes times."""
    return QLocale.system().toString(local.time(), QLocale.FormatType.ShortFormat)


def short_day_name(day: date) -> str:
    return app_locale().standaloneDayName(day.isoweekday(), QLocale.FormatType.ShortFormat).rstrip('.')


def forecast_days(forecasts, source_unit, unit_preference) -> list[Day]:
    def degrees(value):
        text = format_temperature(value, source_unit, unit_preference, precision=0, fallback='')
        return text.rstrip('CF') if value is not None else ''

    days = []
    for entry in forecasts or ():
        try:
            # The time is often in UTC, where a local day starts on the day before.
            day = datetime.fromisoformat(entry['datetime'].replace('Z', '+00:00')).astimezone().date()
        except (AttributeError, KeyError, ValueError):
            continue
        if day < date.today():
            continue
        rain = entry.get('precipitation_probability')
        days.append(
            Day(
                short_day_name(day),
                entry.get('condition') or '',
                degrees(entry.get('temperature')),
                degrees(entry.get('templow')),
                f"{rain:.0f}%" if rain else '',
                day == date.today(),
            )
        )
    return days


def climate_activity(state_obj: dict) -> str:
    """'heating', 'cooling', 'on' (idle, drying, fan...) or 'off'."""
    mode = state_obj.get('state')
    if mode in (None, 'off', 'unavailable', 'unknown'):
        return 'off'
    attrs = state_obj.get('attributes') or {}
    action = attrs.get('hvac_action')
    if action:
        return {'heating': 'heating', 'preheating': 'heating', 'cooling': 'cooling'}.get(action, 'on')
    # Not every thermostat reports what it is doing: compare the room with the target.
    try:
        gap = float(attrs['temperature']) - float(attrs['current_temperature'])
    except (KeyError, TypeError, ValueError):
        gap = 0.0
    if mode == 'heat' and gap > 0:
        return 'heating'
    if mode == 'cool' and gap < 0:
        return 'cooling'
    return 'on'


def humidifier_activity(state_obj: dict) -> str:
    """'humidifying', 'drying', 'idle', 'on' (it doesn't say more), 'off' or 'unknown'."""
    if state_obj.get('state') != 'on':
        return 'off' if state_obj.get('state') == 'off' else 'unknown'
    attrs = state_obj.get('attributes') or {}
    if attrs.get('action') in ('humidifying', 'drying', 'idle'):
        return attrs['action']
    # Not every one reports what it is doing: compare the room with the target.
    try:
        gap = float(attrs['humidity']) - float(attrs['current_humidity'])
    except (KeyError, TypeError, ValueError):
        return 'on'
    if attrs.get('device_class') == 'dehumidifier':
        return 'drying' if gap < 0 else 'idle'
    return 'humidifying' if gap > 0 else 'idle'


def activity(btn_type: str, state_obj: dict) -> str | None:
    """What a tile's colour depends on: for some types that is more than Home Assistant's state."""
    read = {'climate': climate_activity, 'humidifier': humidifier_activity}.get(btn_type)
    return read(state_obj) if read else state_obj.get('state')


def climate_text(state_obj: dict, unit_preference) -> tuple[str, tuple, tuple]:
    """('16°', ('Heating to 21.5°', '→ 21.5°'), ('16° · Heating to 21.5°', '16 → 21.5°', '16°')): the room, the state, both."""
    attrs = state_obj.get('attributes') or {}

    def degrees(key):
        if attrs.get(key) is None:
            return ''
        text = format_temperature(attrs[key], attrs.get('temperature_unit'), unit_preference, precision=1, fallback='')
        return text.rstrip('CF')

    target = degrees('temperature')
    if not target and degrees('target_temp_low') and degrees('target_temp_high'):
        target = f"{degrees('target_temp_low')}–{degrees('target_temp_high')}"
    room, states = degrees('current_temperature'), _climate_state(state_obj, target)
    return room, states, with_room(room, states, target)


def climate_card_text(state_obj: dict, target: str, unit: str) -> tuple:
    """('16° · Heating to 21.5°', '16 → 21.5°', '16°'); target is the one on the card, which can be newer.

    The card shows the target in large type: it isn't said again when nothing is on its way to it.
    """
    attrs = state_obj.get('attributes') or {}
    room = convert_temperature(attrs.get('current_temperature'), attrs.get('temperature_unit'), unit)
    if climate_activity(state_obj) == 'on':
        states = (state_word('idle' if attrs.get('hvac_action') == 'idle' else state_obj['state']),)
    else:
        states = _climate_state(state_obj, target)
    return with_room('' if room is None else f"{room:.1f}".removesuffix('.0') + '°', states, target)


def with_room(room: str, states: tuple, target: str) -> tuple:
    """From long to short; two temperatures without a word or an arrow between them would say nothing."""
    if not room:
        return states
    return f"{room} · {states[0]}", *(f"{room.rstrip('°')} {text}" for text in states[1:] if text != target), room


def _climate_state(state_obj: dict, target: str) -> tuple:
    activity = climate_activity(state_obj)
    if activity == 'off' or not target:
        return (state_word(state_obj.get('state') or 'off'),)
    key = {'heating': 'heating_to', 'cooling': 'cooling_to'}.get(activity, 'set_to')
    short = arrow_to(target) if activity != 'on' else target
    return t(f'tile_state.{key}', temp=target), short


def arrow_to(text: str) -> str:
    # The mark in front makes the text run from right to left: it has no letters that would.
    return ('\u200f← ' if is_rtl() else '→ ') + text


def weather_readings(attrs: dict) -> list[tuple[str, str]]:
    """Humidity and wind, where Home Assistant has them; km/h is shown in m/s."""
    readings = []
    if attrs.get('humidity') is not None:
        readings.append((get_icon('water-percent'), f"{attrs['humidity']}%"))
    unit = attrs.get('wind_speed_unit', 'km/h')
    try:
        wind = float(attrs['wind_speed'])
        text = f"{round(wind / 3.6, 1)} m/s" if unit == 'km/h' else f"{wind:g} {unit}"
        readings.append((get_icon('weather-windy'), text))
    except (KeyError, TypeError, ValueError):
        pass
    return readings


def battery_reading(attrs: dict) -> list[tuple[str, str]]:
    try:
        level = max(0, min(100, float(attrs['battery_level'])))
    except (KeyError, TypeError, ValueError):
        return []
    tens = round(level / 10) * 10
    icon = 'battery-alert' if level <= 20 else 'battery' if tens == 100 else f'battery-{tens}'
    return [(get_icon(icon), f"{level:.0f}%")]


def text_font(pixels: int, weight=QFont.Weight.Normal) -> QFont:
    font = QFont(SYSTEM_FONT)
    font.setPixelSize(pixels)
    font.setWeight(weight)
    return font


def split_unit(text: str) -> tuple[str, str]:
    """'742 W' -> ('742', 'W'); '48%', '21°C' and '6:01 PM' stay together."""
    number, _, unit = text.partition(' ')
    return (number, unit) if number.lstrip('-').replace('.', '', 1).isdigit() else (text, '')


def with_unit(number: str, unit: str) -> str:
    """'1342 W' and '0.31 €/kWh', but '47%' and '21°C'."""
    return f"{number} {unit}" if unit[:1] != '°' and any(map(str.isalpha, unit)) else f"{number}{unit}"


def decimals(step: float) -> int:
    """How many a number with this step needs: 0.05 -> 2."""
    return 0 if step.is_integer() else len(str(step).split('.')[-1])


def number_text(value: float, attrs: dict, unit_preference) -> str:
    """A number entity's value with its unit."""
    unit = attrs.get('unit_of_measurement') or ''
    precision = decimals(float(attrs.get('step', 1.0)))
    if is_temperature_entity(attrs):
        return format_temperature(value, unit, unit_preference, precision=precision)
    return with_unit(f"{value:.{precision}f}", unit)


def unit_font(pixels: int) -> QFont:
    """For the unit next to a number in large type of this size."""
    return text_font(round(pixels * 0.6))


def large_width(text: str, pixels: int) -> int:
    number, unit = split_unit(text)
    width = QFontMetrics(text_font(pixels)).horizontalAdvance(number)
    if unit:
        width += pixels // 6 + QFontMetrics(unit_font(pixels)).horizontalAdvance(unit)
    return width


def fit_large(candidates, width: float, largest: int = 34) -> tuple[str, int]:
    """(text, pixels): a value in large type; the first candidate that fits, as large as it can be."""
    for text in filter(None, candidates):
        for pixels in (34, 28, 24, 20):
            if pixels <= largest and large_width(text, pixels) <= width:
                return text, pixels
    return '', 0


def fit(candidates, metrics: QFontMetrics, width: int) -> tuple[str, bool]:
    """(text, complete): the first candidate that fits, else the last one cut off with an ellipsis."""
    for text in candidates:
        if metrics.horizontalAdvance(text) <= width:
            return text, True
    if not candidates:
        return '', True
    return metrics.elidedText(candidates[-1], Qt.TextElideMode.ElideRight, width), False


def wrap(text: str, font, width: int, max_lines: int) -> tuple[list[str], bool]:
    """(lines, complete): text on at most max_lines lines, cut off with an ellipsis where it doesn't fit."""
    metrics = QFontMetrics(font)
    layout = QTextLayout(text, font)
    layout.setTextOption(QTextOption(Qt.AlignmentFlag.AlignLeft))  # breaks between words only
    layout.beginLayout()
    units = text.encode('utf-16-le', 'surrogatepass')  # what Qt counts in: an emoji is two of them
    parts = []
    while (line := layout.createLine()).isValid():
        line.setLineWidth(width)
        start = line.textStart()
        last = len(parts) == max_lines - 1
        end = None if last else 2 * (start + line.textLength())
        parts.append(units[2 * start : end].decode('utf-16-le', 'surrogatepass').strip())
        if last:
            break
    layout.endLayout()
    lines = [metrics.elidedText(part, Qt.TextElideMode.ElideRight, width) for part in parts]
    return lines, lines == parts
