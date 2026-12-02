"""Linking the Home Assistant PC power switch to this PC's device."""

import asyncio

from services.power_control import build_switch_form_data, find_device_id

SWITCH_SCHEMA = [
    {"name": "value_template"},
    {"name": "turn_on"},
    {"name": "turn_off"},
    {"name": "device_id"},
    {"name": "additional_options"},
]


def _form(schema, device_id):
    return build_switch_form_data(
        schema, name=None, state_template="{{ true }}", turn_on=[], turn_off=[], device_id=device_id
    )


def test_form_links_the_device_when_the_schema_has_the_field():
    assert _form(SWITCH_SCHEMA, "dev123")["device_id"] == "dev123"


def test_form_leaves_the_device_out_when_the_schema_is_unknown():
    # An empty or missing schema may come from an older HA that rejects device_id.
    assert "device_id" not in _form(None, "dev123")
    assert "device_id" not in _form([], "dev123")


def test_form_leaves_the_device_out_when_the_schema_has_no_field():
    schema = [item for item in SWITCH_SCHEMA if item["name"] != "device_id"]
    assert "device_id" not in _form(schema, "dev123")


def test_form_leaves_the_device_out_when_it_is_unknown():
    assert "device_id" not in _form(SWITCH_SCHEMA, "")


class _FakeClient:
    def __init__(self, ok, result):
        self.reply = (ok, result)
        self.commands = []

    async def ws_command(self, command):
        self.commands.append(command)
        return self.reply


def test_find_device_id_reads_the_sensor_registry_entry():
    client = _FakeClient(True, {"entity_id": "sensor.pc_logged_in", "device_id": "dev123"})
    assert asyncio.run(find_device_id(client, "sensor.pc_logged_in")) == "dev123"
    assert client.commands == [{"type": "config/entity_registry/get", "entity_id": "sensor.pc_logged_in"}]


def test_find_device_id_is_empty_when_the_lookup_fails():
    assert asyncio.run(find_device_id(_FakeClient(False, "not found"), "sensor.pc_logged_in")) == ""


def test_find_device_id_is_empty_for_an_entity_without_device():
    client = _FakeClient(True, {"entity_id": "sensor.pc_logged_in", "device_id": None})
    assert asyncio.run(find_device_id(client, "sensor.pc_logged_in")) == ""
