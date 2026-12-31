"""Humidifiers and water heaters: like a thermostat they have a target and modes. No widgets here."""

from __future__ import annotations

from dataclasses import dataclass

from core.localization_manager import t
from core.temperature_utils import convert_temperature, convert_temperature_delta, preference_to_unit
from ui.widgets.tile_text import arrow_to, humidifier_activity, option_word, state_word, with_room

# supported_features of a water heater
_TARGET_TEMPERATURE, _ON_OFF = 1, 8


@dataclass(frozen=True)
class Appliance:
    """What Home Assistant reports, with temperatures in the unit that is shown."""

    activity: str  # 'humidifying', 'drying', 'idle', 'on', 'off' or 'unknown'
    now: float | None
    target: float | None
    settable: bool  # the target can be changed
    low: float
    high: float
    step: float
    unit: str
    mode: str  # one of the modes, or '' when it isn't known
    own_modes: tuple  # without the 'off' and 'on' that are added for turning it off and on
    modes: tuple

    def text(self, value: float | None) -> str:
        return '' if value is None else f"{value:.1f}".removesuffix('.0') + self.unit

    @property
    def is_working(self) -> bool:
        return self.activity in ('humidifying', 'drying')

    def tile_states(self) -> tuple[tuple, tuple]:
        """(('Humidifying to 50%', '→ 50%'), the same with the 45% that it is now in front)"""
        target = self.text(self.target)
        if self.activity in ('off', 'unknown') or not target:
            states = (self._word(),)
        else:
            key = f'{self.activity}_to' if self.is_working else 'set_to'
            states = t(f'tile_state.{key}', temp=target), arrow_to(target) if self.is_working else target
        return states, with_room(self.text(self.now), states, target)

    def card_states(self) -> tuple:
        """The card has the target in large type: it is only said again when it is on its way there."""
        return self.tile_states()[1] if self.is_working else with_room(self.text(self.now), (self._word(),), '')

    def _word(self) -> str:
        return option_word(self.mode) if self.mode else state_word(self.activity)

    def mode_calls(self, mode: str, set_mode: str, name: str) -> list[tuple[str, dict]]:
        """The services that choose a mode, in this order: some devices only take one while they are on."""
        if mode not in self.own_modes:
            return [(f'turn_{mode}', {})]
        wake = self.activity == 'off' and 'off' not in self.own_modes
        return [('turn_on', {})] * wake + [(set_mode, {name: mode})]


def read(kind: str, state_obj: dict, preference: str) -> Appliance:
    """kind: 'humidifier' or 'water_heater'"""
    state, attrs = state_obj.get('state') or 'unknown', state_obj.get('attributes') or {}
    return (_humidifier if kind == 'humidifier' else _water_heater)(state, attrs, preference)


def mode_calls(kind: str, appliance: Appliance, mode: str) -> list[tuple[str, dict]]:
    if kind == 'humidifier':
        return appliance.mode_calls(mode, 'set_mode', 'mode')
    return appliance.mode_calls(mode, 'set_operation_mode', 'operation_mode')


def target_call(kind: str, state_obj: dict, target: float, preference: str) -> tuple[str, dict]:
    if kind == 'humidifier':
        return 'set_humidity', {'humidity': round(target)}
    source = (state_obj.get('attributes') or {}).get('temperature_unit')
    shown = preference_to_unit(preference, fallback=source)
    return 'set_temperature', {'temperature': convert_temperature(target, shown, source)}


def _humidifier(state: str, attrs: dict, _preference) -> Appliance:
    own = tuple(attrs.get('available_modes') or ())
    modes = own if 'off' in own else ('off', *(own or ('on',)))
    mode = (attrs.get('mode') if own else 'on') if state == 'on' else state

    def percent(key, default=None):
        value = convert_temperature(attrs.get(key), None, None)  # only reads the number
        return default if value is None else value

    return Appliance(
        activity=humidifier_activity({'state': state, 'attributes': attrs}),
        now=percent('current_humidity'),
        target=percent('humidity'),
        settable=True,
        low=percent('min_humidity', 0.0),
        high=percent('max_humidity', 100.0),
        step=percent('target_humidity_step') or 1.0,
        unit='%',
        mode=mode if mode in modes else '',
        own_modes=own,
        modes=modes,
    )


def _water_heater(state: str, attrs: dict, preference: str) -> Appliance:
    source = attrs.get('temperature_unit')
    shown = preference_to_unit(preference, fallback=source)
    features = int(attrs.get('supported_features') or 0)
    modes = own = tuple(attrs.get('operation_list') or ())
    if features & _ON_OFF and 'off' not in own:
        modes = ('off', *(own or ('on',)))

    def degrees(key, default=None):
        value = convert_temperature(attrs.get(key), source, shown)
        return default if value is None else value

    return Appliance(
        # Home Assistant doesn't know whether it is heating; one without modes has no state while it is on.
        activity='off' if state == 'off' else 'unknown' if state == 'unknown' and own else 'on',
        now=degrees('current_temperature'),
        target=degrees('temperature'),
        settable=bool(features & _TARGET_TEMPERATURE),
        low=degrees('min_temp', 110.0 if shown == 'F' else 43.0),
        high=degrees('max_temp', 140.0 if shown == 'F' else 60.0),
        step=convert_temperature_delta(attrs.get('target_temp_step'), source, shown) or (1.0 if shown == 'F' else 0.5),
        unit='°',
        mode=state if state in modes else '',
        own_modes=own,
        modes=modes,
    )
