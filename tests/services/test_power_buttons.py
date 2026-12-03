"""Home Assistant buttons for the enabled remote power commands."""

import asyncio

import pytest

from services import power_buttons
from services.power_buttons import build_button_form_data, needs_sync, sync_power_buttons, wanted_actions

BUTTON_SCHEMA = [{"name": n} for n in ("name", "press", "device_class", "device_id", "additional_options")]
OPTIONS_SCHEMA = [{"name": n} for n in ("press", "device_class", "device_id", "additional_options")]


@pytest.fixture(autouse=True)
def every_action_supported(monkeypatch):
    monkeypatch.setattr(power_buttons, "is_action_supported", lambda action: True)
    monkeypatch.setattr(power_buttons, "t", lambda key: key.split(".")[-1].replace("_toggle", "").title())


def _config(*allowed, entries=None, synced=None):
    power = {f"allow_{a}": True for a in allowed}
    if entries is not None:
        power["button_entry_ids"] = entries
    if synced is not None:
        power["button_actions"] = synced
    return {
        "power_control": power,
        "mobile_app": {"webhook_id": "hook", "device_name": "PC-TEST"},
    }


class FakeHA:
    """Just enough of HAClient for a sync: config entries, entity registry, config and options flows."""

    def __init__(self, buttons=None, others=None):
        # entry id -> registry entries; buttons are lone Template button entities
        self.registry = {e: [{"entity_id": f"button.{e}", "disabled_by": d}] for e, d in (buttons or {}).items()}
        self.registry.update(others or {})
        for entry_id, regs in self.registry.items():
            for reg in regs:
                reg.setdefault("platform", "template")
                reg["config_entry_id"] = entry_id
        self.created = []  # (entry_id, form)
        self.updated = []  # (entry_id, form)
        self.registry_updates = []  # (entity_id, disabled_by)
        self.removed = []
        self._next = 0
        self._flows = {}

    def disabled_by(self, entry_id):
        return self.registry[entry_id][0]["disabled_by"]

    async def get_config_entries(self):
        return 200, [{"entry_id": e, "domain": "template"} for e in sorted(self.registry)]

    async def get_services(self):
        return [{"domain": "notify", "services": {"mobile_app_pc_test": {}}}]

    async def get_entities(self):
        return [{"entity_id": "sensor.pc_test_logged_in"}]

    async def ws_command(self, command, timeout=10):
        kind = command["type"]
        if kind == "config/entity_registry/get_entries":
            return True, {"sensor.pc_test_logged_in": {"platform": "mobile_app", "unique_id": "hook_logged_in"}}
        if kind == "config/entity_registry/get":
            return True, {"device_id": "dev1"}
        if kind == "config/entity_registry/list":
            return True, [dict(reg) for regs in self.registry.values() for reg in regs]
        if kind == "config/entity_registry/update":
            self.registry_updates.append((command["entity_id"], command["disabled_by"]))
            for regs in self.registry.values():
                for reg in regs:
                    if reg["entity_id"] == command["entity_id"]:
                        reg["disabled_by"] = command["disabled_by"]
            return True, {}
        if kind == "config_entries/remove":
            self.removed.append(command["entry_id"])
            return True, {}
        raise AssertionError(command)

    async def start_config_flow(self, handler):
        assert handler == "template"
        self._next += 1
        flow_id = f"flow{self._next}"
        self._flows[flow_id] = "menu"
        return 200, {"type": "menu", "flow_id": flow_id, "menu_options": ["button", "switch"]}

    async def continue_config_flow(self, flow_id, data):
        if self._flows[flow_id] == "menu":
            assert data == {"next_step_id": "button"}
            self._flows[flow_id] = "form"
            return 200, {"type": "form", "flow_id": flow_id, "data_schema": BUTTON_SCHEMA}
        entry_id = f"entry{len(self.created) + 1}"
        self.registry[entry_id] = [
            {
                "entity_id": f"button.{entry_id}",
                "disabled_by": None,
                "platform": "template",
                "config_entry_id": entry_id,
            }
        ]
        self.created.append((entry_id, data))
        return 200, {"type": "create_entry", "result": {"entry_id": entry_id}}

    async def abort_config_flow(self, flow_id):
        return True

    async def start_options_flow(self, entry_id):
        self._flows[f"opt-{entry_id}"] = entry_id
        return 200, {"type": "form", "flow_id": f"opt-{entry_id}", "data_schema": OPTIONS_SCHEMA}

    async def continue_options_flow(self, flow_id, data):
        self.updated.append((self._flows[flow_id], data))
        return 200, {"type": "create_entry"}

    async def abort_options_flow(self, flow_id):
        return True


def _sync(ha, config, refresh=False):
    saves = []
    result = asyncio.run(sync_power_buttons(ha, config, lambda: saves.append(1), refresh=refresh))
    return result, saves


def test_wanted_actions_follow_the_toggles_in_settings_order():
    assert wanted_actions(_config("lock", "shutdown", "sleep")) == ["shutdown", "sleep", "lock"]


def test_wanted_actions_skip_actions_this_os_cannot_run(monkeypatch):
    monkeypatch.setattr(power_buttons, "is_action_supported", lambda action: action != "hibernate")
    assert wanted_actions(_config("shutdown", "hibernate")) == ["shutdown"]


def test_needs_sync_when_the_toggles_changed_since_the_last_good_sync():
    assert needs_sync(_config("shutdown"))  # never synced
    assert not needs_sync(_config("shutdown", synced=["shutdown"]))
    assert needs_sync(_config(synced=["shutdown"]))
    assert needs_sync(_config("shutdown", "lock", synced=["shutdown"]))
    assert not needs_sync(_config(synced=[]))


def test_needs_no_sync_while_no_command_is_enabled_and_no_button_exists():
    assert not needs_sync(_config())  # fresh config, Power Control unused
    assert needs_sync(_config(entries={"lock": "e2"}))  # a button left to disable


class NoRequests:
    """An HAClient that fails the test on any request."""

    def __getattr__(self, name):
        raise AssertionError(f"unexpected Home Assistant request: {name}")


@pytest.mark.parametrize("refresh", [False, True])
def test_sync_makes_no_request_while_no_command_is_enabled_and_no_button_exists(refresh):
    result, saves = _sync(NoRequests(), _config(), refresh=refresh)
    assert not result.errors and not result.created and not saves


def test_button_form_presses_the_command_on_this_pc():
    form = build_button_form_data(
        BUTTON_SCHEMA, name="PC Restart", notify_service="notify.mobile_app_pc", action="restart", device_id="dev1"
    )
    assert form == {
        "name": "PC Restart",
        "press": [{"action": "notify.mobile_app_pc", "data": {"message": "command_restart"}}],
        "device_id": "dev1",
        "device_class": "restart",
    }


def test_button_form_leaves_out_fields_the_schema_lacks():
    form = build_button_form_data(
        [{"name": "press"}], name="PC Sleep", notify_service="notify.x", action="sleep", device_id="dev1"
    )
    assert set(form) == {"press"}


def test_button_form_sends_no_device_id_when_the_schema_is_empty():
    form = build_button_form_data([], name="PC Lock", notify_service="notify.x", action="lock", device_id="dev1")
    assert "device_id" not in form and form["name"] == "PC Lock"


def test_sync_creates_a_linked_button_per_enabled_command():
    ha = FakeHA()
    config = _config("shutdown", "restart", "sleep")
    result, saves = _sync(ha, config)

    assert result.created == ["shutdown", "restart", "sleep"] and not result.errors
    assert [form["name"] for _, form in ha.created] == ["PC-TEST Shutdown", "PC-TEST Restart", "PC-TEST Sleep"]
    assert all(form["device_id"] == "dev1" for _, form in ha.created)
    assert ha.created[0][1]["press"] == [
        {"action": "notify.mobile_app_pc_test", "data": {"message": "command_shutdown"}}
    ]
    assert config["power_control"]["button_entry_ids"] == {"shutdown": "entry1", "restart": "entry2", "sleep": "entry3"}
    assert saves


def test_sync_disables_the_button_of_an_unchecked_command_and_never_deletes_it():
    ha = FakeHA(buttons={"e1": None, "e2": None})
    config = _config("shutdown", entries={"shutdown": "e1", "lock": "e2"})
    result, _ = _sync(ha, config)

    assert result.disabled == ["lock"] and ha.registry_updates == [("button.e2", "user")]
    assert not ha.removed and not ha.created
    assert config["power_control"]["button_entry_ids"] == {"shutdown": "e1", "lock": "e2"}
    assert config["power_control"]["button_actions"] == ["shutdown"]


def test_sync_enables_the_button_again_when_the_command_is_checked():
    ha = FakeHA(buttons={"e2": "user"})
    config = _config("lock", entries={"lock": "e2"})
    result, _ = _sync(ha, config)

    assert result.enabled == ["lock"] and ha.disabled_by("e2") is None
    assert not ha.created


def test_sync_leaves_an_already_disabled_button_alone():
    ha = FakeHA(buttons={"e2": "user"})
    _sync(ha, _config(entries={"lock": "e2"}))
    assert not ha.registry_updates


def test_sync_recreates_a_button_deleted_in_home_assistant():
    ha = FakeHA()
    config = _config("shutdown", entries={"shutdown": "gone"})
    result, _ = _sync(ha, config)

    assert result.created == ["shutdown"]
    assert config["power_control"]["button_entry_ids"] == {"shutdown": "entry1"}


def test_sync_forgets_an_unchecked_button_already_deleted_in_home_assistant():
    ha = FakeHA()
    config = _config(entries={"lock": "gone"})
    _sync(ha, config)

    assert not ha.registry_updates and not ha.removed
    assert config["power_control"]["button_entry_ids"] == {}


def test_sync_never_touches_an_entry_that_is_not_a_lone_template_button():
    others = {
        "two": [{"entity_id": "button.a", "disabled_by": None}, {"entity_id": "button.b", "disabled_by": None}],
        "switch": [{"entity_id": "switch.pc", "disabled_by": None}],
    }
    ha = FakeHA(others=others)
    config = _config(entries={"lock": "two", "sleep": "switch"})
    _sync(ha, config)

    assert not ha.registry_updates and not ha.removed
    assert config["power_control"]["button_entry_ids"] == {}


def test_refresh_updates_existing_buttons_without_renaming_them():
    ha = FakeHA(buttons={"e1": None, "e2": "user"})
    config = _config("shutdown", entries={"shutdown": "e1", "lock": "e2"}, synced=["shutdown"])
    result, saves = _sync(ha, config, refresh=True)

    # Disabled buttons too, so they point at the right device when checked again.
    assert result.updated == ["shutdown", "lock"] and not ha.created
    entry_id, form = ha.updated[0]
    assert entry_id == "e1" and "name" not in form and form["device_id"] == "dev1"
    assert not saves  # nothing to store: the entry ids did not change


def test_sync_does_nothing_before_registration():
    ha = FakeHA()
    config = _config("shutdown")
    config["mobile_app"].pop("webhook_id")
    result, saves = _sync(ha, config)

    assert not result.created and not ha.created and not saves


def test_a_failed_creation_is_retried_on_the_next_sync():
    ha = FakeHA()

    async def refuse(flow_id, data):
        return 401, {"message": "Unauthorized"}

    ha.continue_config_flow = refuse
    config = _config("shutdown")
    result, _ = _sync(ha, config)

    assert "shutdown" in result.errors
    assert config["power_control"]["button_entry_ids"] == {}
    assert "button_actions" not in config["power_control"]
    assert needs_sync(config)


def test_first_buttons_skip_the_helper_lookup_and_report_home_assistants_error():
    ha = FakeHA()

    async def admin_only():
        raise AssertionError("no helper lookup before the first button")

    async def refuse(handler):
        return 403, {"message": "Forbidden"}

    ha.get_config_entries = admin_only
    ha.start_config_flow = refuse
    result, _ = _sync(ha, _config("shutdown"))

    assert result.errors == {"shutdown": "Home Assistant rejected the request (admin token required)"}
