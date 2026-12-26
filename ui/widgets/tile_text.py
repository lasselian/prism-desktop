"""What a tile says: the state in words, and whether it is doing something worth a colour. No widgets here."""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFontMetrics, QTextLayout, QTextOption

from core.localization_manager import is_rtl, t
from core.temperature_utils import format_temperature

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
    }
)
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
    if state in _WORDS:
        return t(f'tile_state.{state}')
    if state in _ALARM_WORDS:
        return t(f'overlay.alarm.state_{_ALARM_WORDS[state]}')
    return state[:1].upper() + state[1:].replace('_', ' ')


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


def climate_text(label: str, state_obj: dict, unit_preference) -> tuple[str, tuple]:
    """('Hallway 16°', ('Heating to 21.5°', '→ 21.5°')): the room first, then the target."""
    attrs = state_obj.get('attributes') or {}

    def degrees(key):
        if attrs.get(key) is None:
            return ''
        text = format_temperature(attrs[key], attrs.get('temperature_unit'), unit_preference, precision=1, fallback='')
        return text.rstrip('CF')

    name = f"{label} {degrees('current_temperature')}".strip()
    activity = climate_activity(state_obj)
    if activity == 'off':
        return name, (state_word(state_obj.get('state') or 'off'),)
    target = degrees('temperature')
    if not target and degrees('target_temp_low') and degrees('target_temp_high'):
        target = f"{degrees('target_temp_low')}–{degrees('target_temp_high')}"
    if not target:
        return name, (state_word(state_obj['state']),)
    key = {'heating': 'heating_to', 'cooling': 'cooling_to'}.get(activity, 'set_to')
    short = f"→ {target}" if activity != 'on' and not is_rtl() else target
    return name, (t(f'tile_state.{key}', temp=target), short)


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
    parts = []
    while (line := layout.createLine()).isValid():
        line.setLineWidth(width)
        start = line.textStart()
        if len(parts) == max_lines - 1:
            parts.append(text[start:].strip())
            break
        parts.append(text[start : start + line.textLength()].strip())
    layout.endLayout()
    lines = [metrics.elidedText(part, Qt.TextElideMode.ElideRight, width) for part in parts]
    return lines, lines == parts
