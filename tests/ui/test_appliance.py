import pytest

from core.localization_manager import init_localization
from ui.widgets import appliance

DAMP = {'humidity': 50, 'current_humidity': 41, 'min_humidity': 30, 'max_humidity': 80}
WARM = {'temperature': 55, 'current_temperature': 48.5, 'min_temp': 30, 'max_temp': 65, 'temperature_unit': '°C'}
MODES = {'available_modes': ['auto', 'eco'], 'mode': 'eco'}


@pytest.fixture(autouse=True)
def english():
    init_localization('en')


def read(kind, state, attrs, unit='celsius'):
    return appliance.read(kind, {'state': state, 'attributes': attrs}, unit)


@pytest.mark.parametrize(
    "state,attrs,activity,words",
    [
        ('on', {**DAMP, 'action': 'idle'}, 'idle', 'Set to 50%'),
        ('on', DAMP, 'humidifying', 'Humidifying to 50%'),  # it doesn't say what it does
        ('on', {**DAMP, 'device_class': 'dehumidifier', 'humidity': 35}, 'drying', 'Drying to 35%'),
        ('on', {**DAMP, 'device_class': 'dehumidifier'}, 'idle', 'Set to 50%'),
        ('on', {}, 'on', 'On'),
        ('on', MODES, 'on', 'Eco'),
        ('off', {**DAMP, **MODES}, 'off', 'Off'),
        ('unknown', {}, 'unknown', 'Unknown'),
    ],
)
def test_what_a_humidifier_does(state, attrs, activity, words):
    reading = read('humidifier', state, attrs)
    assert reading.activity == activity and reading.tile_states()[0][0] == words


def test_modes_of_a_humidifier():
    plain, off, on = read('humidifier', 'on', DAMP), read('humidifier', 'off', MODES), read('humidifier', 'on', MODES)
    assert (plain.modes, plain.mode) == (('off', 'on'), 'on')
    assert (off.modes, off.mode, on.mode) == (('off', 'auto', 'eco'), 'off', 'eco')
    assert appliance.mode_calls('humidifier', plain, 'off') == [('turn_off', {})]
    assert appliance.mode_calls('humidifier', on, 'auto') == [('set_mode', {'mode': 'auto'})]
    assert appliance.mode_calls('humidifier', off, 'auto') == [('turn_on', {}), ('set_mode', {'mode': 'auto'})]


def test_a_water_heater_only_offers_what_it_can():
    listed = {**WARM, 'operation_list': ['off', 'eco'], 'supported_features': 3}
    reading = read('water_heater', 'off', listed)
    assert reading.modes == ('off', 'eco') and reading.settable
    assert appliance.mode_calls('water_heater', reading, 'eco') == [('set_operation_mode', {'operation_mode': 'eco'})]
    assert appliance.mode_calls('water_heater', reading, 'off') == [('set_operation_mode', {'operation_mode': 'off'})]
    fixed = read('water_heater', 'unknown', {**WARM, 'supported_features': 0})
    assert fixed.modes == () and not fixed.settable and fixed.activity == 'on'
    assert read('water_heater', 'eco', {**WARM, 'supported_features': 8}).modes == ('off', 'on')


def test_a_water_heater_is_shown_in_one_unit_and_set_in_its_own():
    reading = read('water_heater', 'eco', WARM, 'fahrenheit')
    assert (reading.text(reading.target), reading.text(reading.now), reading.step) == ('131°', '119.3°', 1.0)
    service, data = appliance.target_call('water_heater', {'attributes': WARM}, 131.0, 'fahrenheit')
    assert service == 'set_temperature' and data['temperature'] == pytest.approx(55)
    assert appliance.target_call('humidifier', {}, 45.0, '') == ('set_humidity', {'humidity': 45})
