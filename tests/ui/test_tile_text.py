import json
from pathlib import Path

import pytest
from PyQt6.QtGui import QFont, QFontMetrics

from core.utils import SYSTEM_FONT
from ui.widgets import tile_text


def font(pixels=12):
    f = QFont(SYSTEM_FONT)
    f.setPixelSize(pixels)
    return f


def climate(state, target=None, current=None, action=None, **extra):
    attrs = {'temperature': target, 'current_temperature': current, 'hvac_action': action, 'temperature_unit': '°C'}
    return {'state': state, 'attributes': {k: v for k, v in attrs.items() if v is not None} | extra}


def test_every_state_word_is_translated():
    english = json.loads((Path(__file__).parents[2] / 'translations' / 'en.json').read_text(encoding='utf-8'))
    keys = {f'tile_state.{w}' for w in tile_text._WORDS}
    keys |= {f'overlay.alarm.state_{w}' for w in tile_text._ALARM_WORDS.values()}
    assert keys <= english.keys()


@pytest.mark.parametrize(
    "state,word",
    [
        ('docked', 'Docked'),
        ('armed_home', 'Armed · Home'),
        ('not_home', 'Not home'),
        (None, 'Unknown'),
        ('', 'Unknown'),
    ],
)
def test_state_word(state, word):
    assert tile_text.state_word(state) == word


@pytest.mark.parametrize(
    "state_obj,activity",
    [
        (climate('heat', 21, 18, 'heating'), 'heating'),
        (climate('heat', 21, 18, 'idle'), 'on'),
        (climate('heat_cool', 21, 25, 'cooling'), 'cooling'),
        (climate('heat', 21, 18), 'heating'),  # doesn't report what it does: compare
        (climate('heat', 21, 22), 'on'),
        (climate('cool', 19, 24), 'cooling'),
        (climate('heat', 21), 'on'),
        (climate('off', 21, 18), 'off'),
        (climate('unknown'), 'off'),
        ({}, 'off'),
    ],
)
def test_climate_activity(state_obj, activity):
    assert tile_text.climate_activity(state_obj) == activity


def test_climate_text_leads_with_the_room_temperature():
    assert tile_text.climate_text('Hall', climate('heat', 21.5, 16, 'heating'), None) == (
        'Hall 16°',
        ('Heating to 21.5°', '→ 21.5°'),
    )
    ranged = climate('heat_cool', current=21, action='idle', target_temp_low=19, target_temp_high=24)
    assert tile_text.climate_text('Hall', ranged, None) == ('Hall 21°', ('Set to 19°–24°', '19°–24°'))
    assert tile_text.climate_text('Hall', climate('fan_only', current=21), None) == ('Hall 21°', ('Fan only',))
    assert tile_text.climate_text('Hall', {}, None) == ('Hall', ('Off',))


def test_climate_text_in_the_chosen_unit():
    assert tile_text.climate_text('Hall', climate('heat', 20, 10, 'heating'), 'fahrenheit')[0] == 'Hall 50°'


def test_fit_prefers_the_longest_text_that_fits(qapp):
    metrics = QFontMetrics(font())
    assert tile_text.fit(('Heating to 21.5°', '→ 21.5°'), metrics, 500) == ('Heating to 21.5°', True)
    assert tile_text.fit(('Heating to 21.5°', '→ 21.5°'), metrics, 60) == ('→ 21.5°', True)
    text, complete = tile_text.fit(('A very long state',), metrics, 40)
    assert text.endswith('…') and not complete
    assert tile_text.fit((), metrics, 40) == ('', True)


def test_wrap_breaks_between_words_and_says_when_it_had_to_cut(qapp):
    assert tile_text.wrap('Living room', font(), 500, 2) == (['Living room'], True)
    assert tile_text.wrap('Bedroom ceiling', font(), 60, 2) == (['Bedroom', 'ceiling'], True)
    lines, complete = tile_text.wrap('Bedroom ceiling lamp left', font(), 60, 2)
    assert len(lines) == 2 and lines[-1].endswith('…') and not complete
    assert tile_text.wrap('', font(), 60, 2)[1]


@pytest.mark.parametrize(
    "state,normal",
    [
        ('RUNNING', 'printing'),
        ('Operational', 'idle'),
        ('pausing', 'paused'),
        ('FINISH', 'finished'),
        ('Offline after error', 'error'),
        ('unavailable', 'offline'),
        ('cancelling', 'cancelling'),
        (None, 'unknown'),
    ],
)
def test_printer_state(state, normal):
    assert tile_text.printer_state(state) == normal
