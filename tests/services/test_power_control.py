import asyncio
import socket
from types import SimpleNamespace

import psutil
import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from core.ha_client import HAClient
from services import power_control as pc


# ── Parsing, support & permissions ────────────────────────────────────────────


@pytest.mark.parametrize(
    "msg,expected",
    [
        ("command_shutdown", "shutdown"),
        ("command_restart", "restart"),
        ("command_sleep", "sleep"),
        ("command_hibernate", "hibernate"),
        ("command_lock", "lock"),
        ("  COMMAND_SHUTDOWN  ", "shutdown"),
        ("command_unknown", None),
        ("shutdown", None),
        ("", None),
        (None, None),
        (123, None),
    ],
)
def test_parse_power_command(msg, expected):
    assert pc.parse_power_command(msg) == expected


def test_commands_are_off_by_default():
    for action in pc.POWER_ACTIONS:
        assert pc.is_action_allowed({}, action) is False
        assert pc.is_action_allowed({"power_control": {}}, action) is False
        assert pc.is_action_allowed({"power_control": None}, action) is False


def test_only_explicitly_enabled_command_is_allowed():
    cfg = {"power_control": {"allow_shutdown": True, "allow_lock": False}}
    assert pc.is_action_allowed(cfg, "shutdown") is True
    assert pc.is_action_allowed(cfg, "lock") is False
    assert pc.is_action_allowed(cfg, "restart") is False
    assert pc.is_action_allowed(cfg, "bogus") is False


@pytest.mark.parametrize(
    "plat,action,expected",
    [
        ("win32", "shutdown", True),
        ("win32", "hibernate", True),
        ("linux", "hibernate", True),
        ("darwin", "sleep", True),
        ("darwin", "lock", True),
        ("darwin", "hibernate", False),
        ("linux", "unknown", False),
    ],
)
def test_is_action_supported(plat, action, expected):
    assert pc.is_action_supported(action, platform_name=plat) is expected


# ── OS execution ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "action,expected_cmd",
    [
        ("shutdown", ["/usr/bin/systemctl", "poweroff"]),
        ("restart", ["/usr/bin/systemctl", "reboot"]),
        ("sleep", ["/usr/bin/systemctl", "suspend"]),
        ("hibernate", ["/usr/bin/systemctl", "hibernate"]),
        ("lock", ["/usr/bin/loginctl", "lock-session"]),
    ],
)
def test_execute_linux_runs_expected_command_with_clean_env(monkeypatch, action, expected_cmd):
    monkeypatch.setenv("LD_LIBRARY_PATH", "/tmp/bundled")
    monkeypatch.setenv("LD_PRELOAD", "/tmp/lib.so")
    monkeypatch.setattr(pc.shutil, "which", lambda name, path=None: f"/usr/bin/{name}")
    seen = []

    def fake_run(cmd, **kwargs):
        seen.append((cmd, kwargs.get("env", {})))
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(pc.subprocess, "run", fake_run)
    ok, err = pc.execute_power_action(action, platform_name="linux")
    assert (ok, err) == (True, "")
    assert seen[0][0] == expected_cmd
    assert "LD_LIBRARY_PATH" not in seen[0][1]
    assert "LD_PRELOAD" not in seen[0][1]


def test_execute_linux_falls_back_when_primary_binary_missing(monkeypatch):
    monkeypatch.setattr(pc.shutil, "which", lambda name, path=None: "/bin/loginctl" if name == "loginctl" else None)
    seen = []
    monkeypatch.setattr(
        pc.subprocess,
        "run",
        lambda cmd, **kw: seen.append(cmd) or SimpleNamespace(returncode=0, stdout="", stderr=""),
    )
    ok, _ = pc.execute_power_action("shutdown", platform_name="linux")
    assert ok is True and seen == [["/bin/loginctl", "poweroff"]]


def test_execute_linux_tries_next_command_when_one_fails(monkeypatch):
    monkeypatch.setattr(pc.shutil, "which", lambda name, path=None: f"/usr/bin/{name}")
    seen = []

    def fake_run(cmd, **kw):
        seen.append(cmd)
        if cmd[0].endswith("loginctl"):
            return SimpleNamespace(returncode=1, stdout="", stderr="Caller does not belong to any known session")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(pc.subprocess, "run", fake_run)
    assert pc.execute_power_action("lock", platform_name="linux") == (True, "")
    assert seen == [["/usr/bin/loginctl", "lock-session"], ["/usr/bin/xdg-screensaver", "lock"]]


def test_execute_linux_reports_every_failure(monkeypatch):
    monkeypatch.setattr(pc.shutil, "which", lambda name, path=None: f"/usr/bin/{name}")
    monkeypatch.setattr(
        pc.subprocess, "run", lambda cmd, **kw: SimpleNamespace(returncode=1, stdout="", stderr="denied")
    )
    ok, err = pc.execute_power_action("sleep", platform_name="linux")
    assert ok is False and err == "systemctl: denied; loginctl: denied"


def test_execute_linux_does_not_try_next_command_after_timeout(monkeypatch):
    monkeypatch.setattr(pc.shutil, "which", lambda name, path=None: f"/usr/bin/{name}")
    seen = []

    def fake_run(cmd, **kw):
        seen.append(cmd)
        raise pc.subprocess.TimeoutExpired(cmd, kw["timeout"])

    monkeypatch.setattr(pc.subprocess, "run", fake_run)
    ok, err = pc.execute_power_action("shutdown", platform_name="linux")
    assert ok is False and err == pc._TIMED_OUT and len(seen) == 1


def test_macos_lock_prefers_login_framework(monkeypatch):
    calls = []
    monkeypatch.setattr(pc, "_macos_lock_function", lambda: lambda: calls.append("sac") or 0)
    monkeypatch.setattr(pc.subprocess, "run", lambda cmd, **kw: pytest.fail("keystroke fallback used"))
    assert pc.execute_power_action("lock", platform_name="darwin") == (True, "")
    assert calls == ["sac"]


def test_macos_lock_falls_back_to_keystroke_when_framework_fails(monkeypatch):
    monkeypatch.setattr(pc, "_macos_lock_function", lambda: lambda: 1)
    seen = []
    monkeypatch.setattr(
        pc.subprocess,
        "run",
        lambda cmd, **kw: seen.append(cmd) or SimpleNamespace(returncode=0, stdout="", stderr=""),
    )
    assert pc.execute_power_action("lock", platform_name="darwin") == (True, "")
    assert "keystroke" in seen[0][-1]


def test_macos_permission_needed(monkeypatch):
    monkeypatch.setattr(pc, "_macos_lock_function", lambda: None)
    assert pc.macos_permission_needed("shutdown", "darwin") == "automation"
    assert pc.macos_permission_needed("restart", "darwin") == "automation"
    assert pc.macos_permission_needed("lock", "darwin") == "accessibility"
    assert pc.macos_permission_needed("sleep", "darwin") is None
    assert pc.macos_permission_needed("shutdown", "win32") is None
    assert pc.macos_permission_needed("lock", "linux") is None
    monkeypatch.setattr(pc, "_macos_lock_function", lambda: object())
    assert pc.macos_permission_needed("lock", "darwin") is None


def test_request_macos_permission_runs_probe_with_long_timeout(monkeypatch):
    seen = []
    monkeypatch.setattr(
        pc.subprocess,
        "run",
        lambda cmd, **kw: seen.append((cmd, kw["timeout"])) or SimpleNamespace(returncode=1, stdout="", stderr="-1743"),
    )
    assert pc.request_macos_permission("automation") == (False, "-1743")
    assert seen[0][0][0] == "osascript" and seen[0][1] == pc._MACOS_PROBE_TIMEOUT
    assert pc.request_macos_permission("bogus")[0] is False


def test_execute_linux_returns_error_when_no_binary_found(monkeypatch):
    monkeypatch.setattr(pc.shutil, "which", lambda name, path=None: None)
    ok, err = pc.execute_power_action("sleep", platform_name="linux")
    assert ok is False and "sleep" in err


@pytest.mark.parametrize(
    "action,expected_cmd",
    [
        ("shutdown", ["/s", "/t", "0"]),
        ("restart", ["/r", "/t", "0"]),
        ("hibernate", ["/h"]),
    ],
)
def test_execute_windows_subprocess_commands(monkeypatch, action, expected_cmd):
    monkeypatch.setenv("SystemRoot", "D:\\Win")
    expected_cmd = [pc.os.path.join("D:\\Win", "System32", "shutdown.exe"), *expected_cmd]
    seen = []
    monkeypatch.setattr(
        pc.subprocess,
        "run",
        lambda cmd, **kw: seen.append(cmd) or SimpleNamespace(returncode=0, stdout="", stderr=""),
    )
    ok, err = pc.execute_power_action(action, platform_name="win32")
    assert (ok, err) == (True, "") and seen == [expected_cmd]


def test_execute_windows_sleep_and_lock_via_ctypes(monkeypatch):
    import ctypes

    calls = []
    fake_windll = SimpleNamespace(
        user32=SimpleNamespace(LockWorkStation=lambda: calls.append("lock") or 1),
        powrprof=SimpleNamespace(SetSuspendState=lambda h, f, w: calls.append(("sleep", h, f, w)) or 1),
    )
    monkeypatch.setattr(ctypes, "windll", fake_windll, raising=False)
    assert pc.execute_power_action("lock", platform_name="win32") == (True, "")
    assert pc.execute_power_action("sleep", platform_name="win32") == (True, "")
    assert calls == ["lock", ("sleep", 0, 0, 0)]


def test_execute_macos_commands_and_unsupported_hibernate(monkeypatch):
    seen = []
    monkeypatch.setattr(
        pc.subprocess,
        "run",
        lambda cmd, **kw: seen.append(cmd) or SimpleNamespace(returncode=0, stdout="", stderr=""),
    )
    assert pc.execute_power_action("sleep", platform_name="darwin") == (True, "")
    assert seen[-1] == ["pmset", "sleepnow"]
    assert pc.execute_power_action("shutdown", platform_name="darwin") == (True, "")
    assert "shut down" in seen[-1][-1]
    assert pc.execute_power_action("restart", platform_name="darwin") == (True, "")
    assert "restart" in seen[-1][-1]
    assert pc.execute_power_action("lock", platform_name="darwin") == (True, "")
    ok, err = pc.execute_power_action("hibernate", platform_name="darwin")
    assert ok is False and "macOS" in err


def test_execute_unknown_action_fails():
    ok, err = pc.execute_power_action("explode")
    assert ok is False and "Unknown" in err


def test_run_command_reports_nonzero_exit_and_oserror(monkeypatch):
    monkeypatch.setattr(
        pc.subprocess,
        "run",
        lambda cmd, **kw: SimpleNamespace(returncode=1, stdout="", stderr="permission denied"),
    )
    assert pc._run_command(["systemctl", "poweroff"]) == (False, "permission denied")

    def boom(*a, **k):
        raise OSError("missing")

    monkeypatch.setattr(pc.subprocess, "run", boom)
    assert pc._run_command(["systemctl", "poweroff"]) == (False, "missing")


# ── MAC address normalization & detection ─────────────────────────────────────


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("aa:bb:cc:dd:ee:ff", "AA:BB:CC:DD:EE:FF"),
        (" 01-23-45-67-89-ab ", "01:23:45:67:89:AB"),
        ("00:00:00:00:00:00", None),
        ("ff:ff:ff:ff:ff:ff", None),
        ("not-a-mac", None),
        ("AA:BB:CC:DD:EE", None),
        ("", None),
        (None, None),
    ],
)
def test_normalize_mac(raw, expected):
    assert pc.normalize_mac(raw) == expected


def _addr(family, address):
    return SimpleNamespace(family=family, address=address)


def test_detect_mac_prefers_interface_matching_ha_route(monkeypatch):
    af_link = psutil.AF_LINK
    monkeypatch.setattr(pc, "_route_local_ip", lambda url: "192.168.1.42")
    monkeypatch.setattr(
        pc.psutil,
        "net_if_addrs",
        lambda: {
            "docker0": [_addr(socket.AF_INET, "172.17.0.1"), _addr(af_link, "02:42:ac:11:00:01")],
            "eth0": [_addr(socket.AF_INET, "192.168.1.42"), _addr(af_link, "aa:bb:cc:11:22:33")],
            "wlan0": [_addr(socket.AF_INET, "192.168.1.99"), _addr(af_link, "dd:ee:ff:44:55:66")],
        },
    )
    monkeypatch.setattr(
        pc.psutil,
        "net_if_stats",
        lambda: {k: SimpleNamespace(isup=True) for k in ("docker0", "eth0", "wlan0")},
    )
    assert pc.detect_mac_address("http://192.168.1.10:8123") == "AA:BB:CC:11:22:33"


def test_detect_mac_falls_back_to_up_physical_interface(monkeypatch):
    af_link = psutil.AF_LINK
    monkeypatch.setattr(pc, "_route_local_ip", lambda url: None)
    monkeypatch.setattr(
        pc.psutil,
        "net_if_addrs",
        lambda: {
            "lo": [_addr(socket.AF_INET, "127.0.0.1"), _addr(af_link, "00:00:00:00:00:00")],
            "docker0": [_addr(socket.AF_INET, "172.17.0.1"), _addr(af_link, "02:42:ac:11:00:01")],
            "eth0": [_addr(socket.AF_INET, "192.168.1.50"), _addr(af_link, "11:22:33:44:55:66")],
            "enp0s3": [_addr(socket.AF_INET, "192.168.1.51"), _addr(af_link, "77:88:99:aa:bb:cc")],
        },
    )
    monkeypatch.setattr(
        pc.psutil,
        "net_if_stats",
        lambda: {
            "lo": SimpleNamespace(isup=True),
            "docker0": SimpleNamespace(isup=True),
            "eth0": SimpleNamespace(isup=False),
            "enp0s3": SimpleNamespace(isup=True),
        },
    )
    assert pc.detect_mac_address() == "77:88:99:AA:BB:CC"


# ── HA switch schema & service resolution ─────────────────────────────────────


def test_slugify_and_service_resolution():
    assert pc.slugify_ha("My-Gaming PC.local") == "my_gaming_pc_local"
    services = [
        {"domain": "notify", "services": {"mobile_app_workstation": {}}},
        {"domain": "wake_on_lan", "services": {"send_magic_packet": {}}},
    ]
    assert pc.resolve_notify_service("Workstation", services) == "notify.mobile_app_workstation"
    assert pc.has_wake_on_lan_service(services) is True
    assert pc.has_wake_on_lan_service([{"domain": "notify", "services": {}}]) is False


def test_build_switch_form_data_adapts_to_schema_keys():
    classic = pc.build_switch_form_data(
        [{"name": "name"}, {"name": "value_template"}, {"name": "turn_on"}, {"name": "turn_off"}],
        name="My PC",
        state_template="{{ true }}",
        turn_on=[{"action": "wake_on_lan.send_magic_packet"}],
        turn_off=[{"action": "notify.mobile_app_my_pc"}],
    )
    assert set(classic) == {"name", "value_template", "turn_on", "turn_off"}

    modern = pc.build_switch_form_data(
        [{"name": "state"}, {"name": "on_action"}, {"name": "off_action"}],
        name=None,
        state_template="{{ true }}",
        turn_on=[{"action": "wake_on_lan.send_magic_packet"}],
        turn_off=[{"action": "notify.mobile_app_my_pc"}],
    )
    assert set(modern) == {"state", "on_action", "off_action"}


# ── Full HA switch creation & update flow ─────────────────────────────────────


class FakeHAPowerServer:
    def __init__(self):
        self.wol_enabled = True
        self.entries = []
        self.flow_submissions = []
        self.options_submissions = []
        self.aborted_flows = []
        self.start_status = 200
        self.final_status = 200
        self.final_body = None
        self.registrations = []
        self.states = [{"entity_id": "sensor.workstation_logged_in", "state": "logged-in"}]
        self.registry = {}  # entity_id -> registry entry, served over the WebSocket
        self.ws_commands = []
        self.app = web.Application()
        self.app.router.add_get("/api/websocket", self.websocket)
        self.app.router.add_get("/api/services", self.get_services)
        self.app.router.add_get("/api/states", self.get_states)
        self.app.router.add_get("/api/config/config_entries/entry", self.get_entries)
        self.app.router.add_post("/api/config/config_entries/flow", self.start_flow)
        self.app.router.add_post("/api/config/config_entries/flow/{fid}", self.continue_flow)
        self.app.router.add_delete("/api/config/config_entries/flow/{fid}", self.abort_flow)
        self.app.router.add_post("/api/config/config_entries/options/flow", self.start_options)
        self.app.router.add_post("/api/config/config_entries/options/flow/{fid}", self.continue_options)
        self.app.router.add_delete("/api/config/config_entries/options/flow/{fid}", self.abort_options)
        self.app.router.add_post("/api/mobile_app/registrations", self.register_mobile)
        self.app.router.add_post("/api/webhook/{wid}", self.webhook)
        self.server = None

    async def get_services(self, request):
        svcs = [{"domain": "notify", "services": {"mobile_app_workstation": {}}}]
        if self.wol_enabled:
            svcs.append({"domain": "wake_on_lan", "services": {"send_magic_packet": {}}})
        return web.json_response(svcs)

    async def get_states(self, request):
        return web.json_response(self.states)

    async def websocket(self, request):
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        await ws.send_json({"type": "auth_required"})
        auth = await ws.receive_json()
        if auth.get("access_token") != "admin-tok":
            await ws.send_json({"type": "auth_invalid"})
            await ws.close()
            return ws
        await ws.send_json({"type": "auth_ok"})
        msg = await ws.receive_json()
        self.ws_commands.append(msg)
        if msg.get("type") == "config/entity_registry/get_entries":
            result = {eid: self.registry.get(eid) for eid in msg["entity_ids"]}
            await ws.send_json({"id": msg["id"], "type": "result", "success": True, "result": result})
        else:
            await ws.send_json(
                {"id": msg["id"], "type": "result", "success": False, "error": {"message": "Unknown command"}}
            )
        await ws.close()
        return ws

    async def get_entries(self, request):
        return web.json_response(self.entries)

    async def start_flow(self, request):
        body = await request.json()
        self.flow_submissions.append(("start", body))
        if self.start_status != 200:
            return web.json_response({"message": "Forbidden"}, status=self.start_status)
        return web.json_response(
            {"flow_id": "flow-123", "type": "menu", "step_id": "user", "menu_options": ["sensor", "switch"]}
        )

    async def continue_flow(self, request):
        fid = request.match_info["fid"]
        body = await request.json()
        self.flow_submissions.append((fid, body))
        if body.get("next_step_id") == "switch":
            return web.json_response(
                {
                    "flow_id": fid,
                    "type": "form",
                    "step_id": "switch",
                    "data_schema": [
                        {"name": "name"},
                        {"name": "value_template"},
                        {"name": "turn_on"},
                        {"name": "turn_off"},
                    ],
                }
            )
        if self.final_body is not None:
            return web.json_response(self.final_body, status=self.final_status)
        entry = {"entry_id": "entry-new-1", "domain": "template", "title": body.get("name", "")}
        self.entries.append(entry)
        return web.json_response({"type": "create_entry", "result": entry})

    async def abort_flow(self, request):
        self.aborted_flows.append(request.match_info["fid"])
        return web.json_response({})

    async def start_options(self, request):
        body = await request.json()
        self.options_submissions.append(("start", body))
        return web.json_response(
            {
                "flow_id": "opt-1",
                "type": "form",
                "step_id": "switch",
                "data_schema": [{"name": "value_template"}, {"name": "turn_on"}, {"name": "turn_off"}],
            }
        )

    async def continue_options(self, request):
        fid = request.match_info["fid"]
        body = await request.json()
        self.options_submissions.append((fid, body))
        return web.json_response({"type": "create_entry", "result": {}})

    async def abort_options(self, request):
        self.aborted_flows.append(request.match_info["fid"])
        return web.json_response({})

    async def register_mobile(self, request):
        self.registrations.append(await request.json())
        return web.json_response({"webhook_id": "wh-created"}, status=201)

    async def webhook(self, request):
        return web.json_response({})

    @property
    def url(self):
        return str(self.server.make_url("")).rstrip("/")


@pytest.fixture
async def fake_ha():
    srv = FakeHAPowerServer()
    srv.server = TestServer(srv.app, host="127.0.0.1")
    await srv.server.start_server()
    client = HAClient(srv.url, "admin-tok")
    yield srv, client
    await client.close()
    await srv.server.close()


async def test_create_ha_power_switch_creates_wol_and_shutdown_switch_and_enables_shutdown(fake_ha):
    srv, client = fake_ha
    saved = []
    config = {"mobile_app": {"webhook_id": "wh1", "device_name": "Workstation", "send_logged_in": False}}
    result = await pc.create_ha_power_switch(
        client,
        config,
        lambda: saved.append(1),
        mac_address="aa-bb-cc-dd-ee-ff",
    )
    assert result.ok is True
    assert result.created is True and result.updated is False
    assert result.entry_id == "entry-new-1"
    assert result.mac == "AA:BB:CC:DD:EE:FF"
    assert result.wol_available is True

    # Remote shutdown is enabled automatically; other power commands remain off!
    assert config["power_control"]["allow_shutdown"] is True
    assert config["power_control"].get("allow_restart", False) is False
    assert config["power_control"]["wol_mac"] == "AA:BB:CC:DD:EE:FF"
    assert config["power_control"]["switch_entry_id"] == "entry-new-1"
    # The switch's state reads the logged_in sensor, so sending it is turned on.
    assert config["mobile_app"]["send_logged_in"] is True
    assert saved == [1]

    # Check exact HA config flow payloads
    assert srv.flow_submissions[0] == ("start", {"handler": "template", "show_advanced_options": False})
    assert srv.flow_submissions[1] == ("flow-123", {"next_step_id": "switch"})
    submitted = srv.flow_submissions[2][1]
    assert submitted["name"] == "Workstation"
    assert submitted["value_template"] == "{{ is_state('sensor.workstation_logged_in', 'logged-in') }}"
    assert submitted["turn_on"] == [{"action": "wake_on_lan.send_magic_packet", "data": {"mac": "AA:BB:CC:DD:EE:FF"}}]
    assert submitted["turn_off"] == [
        {"action": "notify.mobile_app_workstation", "data": {"message": "command_shutdown"}}
    ]


async def test_create_ha_power_switch_updates_existing_entry_via_options_flow(fake_ha):
    srv, client = fake_ha
    srv.entries.append({"entry_id": "existing-entry", "domain": "template", "title": "Workstation"})
    config = {
        "mobile_app": {"webhook_id": "wh1", "device_name": "Workstation"},
        "power_control": {"switch_entry_id": "existing-entry", "allow_shutdown": False},
    }
    result = await pc.create_ha_power_switch(client, config, lambda: None, mac_address="11:22:33:44:55:66")
    assert result.ok is True and result.updated is True and result.created is False
    assert srv.flow_submissions == []
    assert srv.options_submissions[0] == ("start", {"handler": "existing-entry"})
    assert srv.options_submissions[1][1]["turn_on"][0]["data"]["mac"] == "11:22:33:44:55:66"
    assert config["power_control"]["allow_shutdown"] is True


async def test_create_ha_power_switch_recreates_when_saved_entry_deleted_in_ha(fake_ha):
    srv, client = fake_ha
    config = {
        "mobile_app": {"webhook_id": "wh1", "device_name": "Workstation"},
        "power_control": {"switch_entry_id": "deleted-entry"},
    }
    result = await pc.create_ha_power_switch(client, config, lambda: None, mac_address="11:22:33:44:55:66")
    assert result.ok is True and result.created is True
    assert config["power_control"]["switch_entry_id"] == "entry-new-1"


async def test_create_ha_power_switch_warns_when_wol_not_loaded(fake_ha):
    srv, client = fake_ha
    srv.wol_enabled = False
    config = {"mobile_app": {"webhook_id": "wh1", "device_name": "Workstation"}}
    result = await pc.create_ha_power_switch(client, config, lambda: None, mac_address="11:22:33:44:55:66")
    assert result.ok is True and result.wol_available is False
    assert config["power_control"]["allow_shutdown"] is True


async def test_create_ha_power_switch_auto_registers_mobile_app_when_needed(fake_ha, monkeypatch):
    srv, client = fake_ha
    monkeypatch.setattr(pc, "_get_device_name", lambda: "Workstation")
    config = {}
    result = await pc.create_ha_power_switch(client, config, lambda: None, mac_address="11:22:33:44:55:66")
    assert result.ok is True
    assert len(srv.registrations) == 1
    assert config["mobile_app"]["webhook_id"] == "wh-created"


async def test_create_ha_power_switch_failure_does_not_enable_shutdown_and_aborts_flow(fake_ha):
    srv, client = fake_ha
    srv.final_status = 400
    srv.final_body = {"type": "form", "errors": {"base": "invalid_template"}}
    config = {"mobile_app": {"webhook_id": "wh1", "device_name": "Workstation"}, "power_control": {}}
    result = await pc.create_ha_power_switch(client, config, lambda: None, mac_address="11:22:33:44:55:66")
    assert result.ok is False
    assert "invalid_template" in result.error
    assert srv.aborted_flows == ["flow-123"]
    assert config["power_control"].get("allow_shutdown", False) is False


async def test_create_ha_power_switch_rejects_missing_creds_and_bad_mac(fake_ha):
    srv, client = fake_ha
    no_creds = HAClient("", "")
    r1 = await pc.create_ha_power_switch(no_creds, {}, lambda: None)
    assert r1.ok is False and "URL" in r1.error

    r2 = await pc.create_ha_power_switch(client, {}, lambda: None, mac_address="not-valid")
    assert r2.ok is False and "MAC" in r2.error

    srv.start_status = 403
    config = {"mobile_app": {"webhook_id": "wh1", "device_name": "Workstation"}}
    r3 = await pc.create_ha_power_switch(client, config, lambda: None, mac_address="11:22:33:44:55:66")
    assert r3.ok is False and "admin" in r3.error.lower()


# ── Finding this PC's logged_in sensor ─────────────────────────────────────────


async def test_find_logged_in_entity_uses_registry_unique_id_over_stale_sensor(fake_ha):
    srv, client = fake_ha
    srv.states = [
        {"entity_id": "sensor.workstation_logged_in", "state": "logged-out"},  # older registration
        {"entity_id": "sensor.workstation_logged_in_2", "state": "logged-in"},
        {"entity_id": "sensor.laptop_logged_in", "state": "logged-in"},
        {"entity_id": "light.kitchen", "state": "on"},
    ]
    srv.registry = {
        "sensor.workstation_logged_in": {"platform": "mobile_app", "unique_id": "wh-old_logged_in"},
        "sensor.workstation_logged_in_2": {"platform": "mobile_app", "unique_id": "wh-live_logged_in"},
        "sensor.laptop_logged_in": {"platform": "mobile_app", "unique_id": "wh-laptop_logged_in"},
    }
    eid = await pc.find_logged_in_entity(client, "wh-live", "workstation", srv.states)
    assert eid == "sensor.workstation_logged_in_2"
    assert srv.ws_commands[0]["entity_ids"] == [
        "sensor.workstation_logged_in",
        "sensor.workstation_logged_in_2",
        "sensor.laptop_logged_in",
    ]


async def test_find_logged_in_entity_finds_renamed_device_sensor(fake_ha):
    srv, client = fake_ha
    srv.states = [{"entity_id": "sensor.office_pc_logged_in", "state": "logged-in"}]
    srv.registry = {"sensor.office_pc_logged_in": {"platform": "mobile_app", "unique_id": "wh-live_logged_in"}}
    assert await pc.find_logged_in_entity(client, "wh-live", "workstation", srv.states) == "sensor.office_pc_logged_in"


async def test_find_logged_in_entity_falls_back_to_expected_name(fake_ha):
    srv, client = fake_ha
    # Not in the registry (lookup answers None) -> the expected name.
    assert (
        await pc.find_logged_in_entity(client, "wh-live", "workstation", srv.states) == "sensor.workstation_logged_in"
    )
    # WebSocket unusable -> the expected name too.
    broken = HAClient(srv.url, "wrong-token")
    try:
        assert await pc.find_logged_in_entity(broken, "wh-live", "workstation", []) == "sensor.workstation_logged_in"
        assert srv.ws_commands == [srv.ws_commands[0]]  # no candidates: no lookup at all
    finally:
        await broken.close()


async def test_ws_command_reports_rejected_token(fake_ha):
    srv, _ = fake_ha
    broken = HAClient(srv.url, "wrong-token")
    try:
        ok, detail = await broken.ws_command({"type": "config/entity_registry/get_entries", "entity_ids": []})
        assert ok is False and "Authentication" in detail
    finally:
        await broken.close()


async def test_create_ha_power_switch_state_reads_current_registrations_sensor(fake_ha):
    srv, client = fake_ha
    srv.states = [
        {"entity_id": "sensor.workstation_logged_in", "state": "logged-out"},
        {"entity_id": "sensor.workstation_logged_in_2", "state": "logged-in"},
    ]
    srv.registry = {
        "sensor.workstation_logged_in": {"platform": "mobile_app", "unique_id": "wh-old_logged_in"},
        "sensor.workstation_logged_in_2": {"platform": "mobile_app", "unique_id": "wh-1_logged_in"},
    }
    config = {"mobile_app": {"webhook_id": "wh-1", "device_name": "workstation"}}
    result = await pc.create_ha_power_switch(client, config, lambda: None, mac_address="AA:BB:CC:DD:EE:FF")
    assert result.ok
    final = srv.flow_submissions[-1][1]
    assert "sensor.workstation_logged_in_2" in final["value_template"]


# ── Linking the switch to this PC's device ────────────────────────────────────


SWITCH_SCHEMA = [
    {"name": "value_template"},
    {"name": "turn_on"},
    {"name": "turn_off"},
    {"name": "device_id"},
    {"name": "additional_options"},
]


def _form(schema, device_id):
    return pc.build_switch_form_data(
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
    assert asyncio.run(pc.find_device_id(client, "sensor.pc_logged_in")) == "dev123"
    assert client.commands == [{"type": "config/entity_registry/get", "entity_id": "sensor.pc_logged_in"}]


def test_find_device_id_is_empty_when_the_lookup_fails():
    assert asyncio.run(pc.find_device_id(_FakeClient(False, "not found"), "sensor.pc_logged_in")) == ""


def test_find_device_id_is_empty_for_an_entity_without_device():
    client = _FakeClient(True, {"entity_id": "sensor.pc_logged_in", "device_id": None})
    assert asyncio.run(pc.find_device_id(client, "sensor.pc_logged_in")) == ""
