import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from PyQt6.QtGui import QFont, QFontMetrics

from core.localization_manager import init_localization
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
        ('not_home', 'Away'),
        ('half_open', 'Half open'),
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
    assert tile_text.climate_text(climate('heat', 21.5, 16, 'heating'), None) == (
        '16°',
        ('Heating to 21.5°', '→ 21.5°'),
        ('16° · Heating to 21.5°', '16 → 21.5°', '16°'),
    )
    ranged = climate('heat_cool', current=21, action='idle', target_temp_low=19, target_temp_high=24)
    # "21 19°–24°" would say nothing, so the short text is only the room.
    assert tile_text.climate_text(ranged, None)[2] == ('21° · Set to 19°–24°', '21°')
    assert tile_text.climate_text(climate('fan_only', current=21), None) == ('21°', ('Fan',), ('21° · Fan', '21°'))
    assert tile_text.climate_text({}, None) == ('', ('Off',), ('Off',))


def test_climate_text_in_the_chosen_unit():
    assert tile_text.climate_text(climate('heat', 20, 10, 'heating'), 'fahrenheit')[0] == '50°'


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


def test_wrap_keeps_words_whole_after_an_emoji(qapp):
    bulb = '\U0001f4a1'
    assert tile_text.wrap(f'{bulb}{bulb} Bedroom ceiling', font(), 95, 2) == (
        [f'{bulb}{bulb} Bedroom', 'ceiling'],
        True,
    )
    lines, _ = tile_text.wrap(f'{bulb}{bulb} Bedroom ceiling lamp left', font(), 95, 2)
    assert lines[0].endswith('Bedroom') and lines[1].startswith('ceiling')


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


def test_climate_card_text_from_long_to_short():
    state = climate('heat', target=21.5, current=20.4, action='heating')
    # The target is the one on the card, which can be newer than Home Assistant's.
    assert tile_text.climate_card_text(state, '22°', 'C') == ('20.4° · Heating to 22°', '20.4 → 22°', '20.4°')
    assert tile_text.climate_card_text(climate('off', current=17), '', 'C') == ('17° · Off', '17°')
    assert tile_text.climate_card_text(climate('heat', current=20), '', 'F') == ('68° · Heat', '68°')
    assert tile_text.climate_card_text(climate('off'), '', 'C') == ('Off',)
    # The card shows the target large: it is only said again on the way to it.
    assert tile_text.climate_card_text(climate('heat', current=23, action='idle'), '22°', 'C') == ('23° · Idle', '23°')
    assert tile_text.climate_card_text(climate('dry', current=23, action='drying'), '22°', 'C') == ('23° · Dry', '23°')


@pytest.mark.parametrize(
    "btn_type,attrs,percent",
    [
        ('switch', {'brightness': 127}, 50),
        ('curtain', {'current_position': 60, 'brightness': 1}, 60),
        ('fan', {'percentage': 33}, 33),
        ('switch', {'brightness': None}, None),
        ('curtain', {}, None),
    ],
)
def test_percent(btn_type, attrs, percent):
    assert tile_text.percent(btn_type, attrs) == percent


def test_forecast_days_are_local_days_from_today_on():
    midnight = datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
    entries = [
        # As Home Assistant sends them: in UTC, where a local day can begin on the day before.
        {'datetime': (midnight + timedelta(days=i)).astimezone(timezone.utc).isoformat(), 'temperature': 20.6 + i}
        for i in (-1, 0, 1)
    ]
    entries[2] |= {'templow': 3, 'condition': 'rainy', 'precipitation_probability': 80}
    today, tomorrow = tile_text.forecast_days([{'datetime': 'x'}, {}, *entries], '°C', 'celsius')
    assert today.is_today and not tomorrow.is_today
    assert (today.high, today.low, today.rain) == ('21°', '', '')
    assert (tomorrow.high, tomorrow.low, tomorrow.rain, tomorrow.condition) == ('22°', '3°', '80%', 'rainy')
    assert tomorrow.name == (midnight + timedelta(days=1)).strftime('%a')  # the tests run in English
    assert tile_text.forecast_days(None, None, None) == []


@pytest.mark.parametrize("lang,name", [('de', 'Mo'), ('sr', 'pon'), ('zh-TW', '週一'), ('no', 'man')])
def test_forecast_days_have_names_in_the_apps_language(lang, name):
    init_localization(lang)
    monday = tile_text.forecast_days([{'datetime': '2035-01-01T12:00:00+00:00'}], '°C', 'celsius')[0]
    assert monday.name == name


@pytest.mark.parametrize("level,text", [(82, '82%'), ('15', '15%'), (130, '100%'), ('x', None), (None, None)])
def test_battery_reading(level, text):
    assert [reading for _, reading in tile_text.battery_reading({'battery_level': level})] == ([text] if text else [])


def test_large_text_shrinks_before_it_is_replaced(qapp):
    width = tile_text.large_width
    long, short = '1342.55 kWh', '1343'
    assert tile_text.fit_large((long, short), width(long, 24)) == (long, 24)
    assert tile_text.fit_large((long, short), width(long, 20) - 1)[0] == short
    assert tile_text.fit_large((long,), width(long, 20) - 1) == ('', 0)


@pytest.mark.parametrize(
    "number,unit,text,parts",
    [
        ('742', 'W', '742 W', ('742', 'W')),
        ('-0.31', '€/kWh', '-0.31 €/kWh', ('-0.31', '€/kWh')),
        ('48', '%', '48%', ('48%', '')),
        ('21.5', '°C', '21.5°C', ('21.5°C', '')),
        ('12', '', '12', ('12', '')),
    ],
)
def test_a_unit_of_letters_is_apart_from_its_number(number, unit, text, parts):
    assert tile_text.with_unit(number, unit) == text
    assert tile_text.split_unit(text) == parts


def test_a_time_is_not_a_number_with_a_unit():
    assert tile_text.split_unit('6:01 PM') == ('6:01 PM', '')
