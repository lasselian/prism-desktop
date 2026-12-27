"""The logged_in sensor follows shutdown, sleep and wake-up on every system."""

import asyncio
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from services import mobile_app, session_watcher as ws


@pytest.fixture(scope="module")
def main_mod(tmp_path_factory):
    import core.utils as cu

    original = cu.get_config_path
    cfg_dir = tmp_path_factory.mktemp("sessioncfg")
    cu.get_config_path = lambda filename="config.json": cfg_dir / filename
    try:
        import main
    finally:
        cu.get_config_path = original
    return main


def _watcher():
    calls = []
    return ws.WindowsSessionWatcher(lambda: calls.append("leaving"), lambda: calls.append("resumed")), calls


@pytest.mark.parametrize(
    ("message", "wparam", "expected"),
    [
        (ws.WM_ENDSESSION, 1, ["leaving"]),
        (ws.WM_ENDSESSION, 0, []),  # shutdown cancelled
        (ws.WM_POWERBROADCAST, ws.PBT_APMSUSPEND, ["leaving"]),
        (ws.WM_POWERBROADCAST, 0x000A, []),  # power source changed
        (0x0011, 0, []),  # only asking whether the session may end
    ],
)
def test_windows_messages(qapp, message, wparam, expected):
    watcher, calls = _watcher()
    watcher.handle_message(message, wparam)
    assert calls == expected


def test_windows_sleep_is_reported_once(qapp):
    """Windows may send each message twice."""
    watcher, calls = _watcher()
    for wparam in (ws.PBT_APMSUSPEND, ws.PBT_APMRESUMEAUTOMATIC, ws.PBT_APMSUSPEND):
        watcher.handle_message(ws.WM_POWERBROADCAST, wparam)
        watcher.handle_message(ws.WM_POWERBROADCAST, wparam)
    assert calls == ["leaving", "resumed", "leaving"]


# Run in its own process: the tests' offscreen platform creates no real window.
_NATIVE_PROBE = """
import ctypes, sys
from ctypes import wintypes
from PyQt6.QtWidgets import QApplication
from services import session_watcher as ws

app = QApplication([])
calls = []
watcher = ws.create_session_watcher(lambda: calls.append("leaving"), lambda: calls.append("resumed"))
send = ctypes.WinDLL("user32").SendMessageW
send.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
for message, wparam in ((ws.WM_POWERBROADCAST, ws.PBT_APMSUSPEND), (ws.WM_POWERBROADCAST, ws.PBT_APMRESUMEAUTOMATIC),
                        (ws.WM_ENDSESSION, 1)):
    send(int(watcher.winId()), message, wparam, 0)
print(calls, watcher.isVisible(), bool(watcher._registration))
"""


@pytest.mark.skipif(sys.platform != "win32", reason="Windows messages")
def test_native_messages_reach_the_hidden_window():
    root = Path(__file__).resolve().parents[2]
    env = {**os.environ, "QT_QPA_PLATFORM": "windows", "PYTHONPATH": str(root)}
    result = subprocess.run(
        [sys.executable, "-c", _NATIVE_PROBE], cwd=root, env=env, capture_output=True, text=True, timeout=60
    )
    assert result.stdout.strip() == "['leaving', 'resumed', 'leaving'] False True", result.stderr


def test_leaving_cancels_the_resume_report_and_reports_logged_out(main_mod):
    calls = []
    app = SimpleNamespace(
        _resume_task=SimpleNamespace(cancel=lambda: calls.append("cancel")),
        _push_sensor_state_sync=calls.append,
    )
    main_mod.PrismDesktopApp._on_pc_leaving(app)
    assert calls == ["cancel", False]


async def test_resume_report_retries_until_it_gets_through(main_mod, monkeypatch):
    monkeypatch.setattr(main_mod, "_RESUME_RETRY_DELAYS", (0, 0, 0, 0))
    results, pushed = [False, False, True, True], []

    async def push(value):
        pushed.append(value)
        return results.pop(0)

    await main_mod.PrismDesktopApp._report_resumed(SimpleNamespace(_push_sensor_state=push))
    assert pushed == [True, True, True]


@pytest.mark.parametrize(("send_logged_in", "states"), [(True, {"logged_in": "logged-in"}), (False, {})])
async def test_reconnect_registers_logged_in_with_its_real_state(main_mod, monkeypatch, send_logged_in, states):
    registered, updated = [], []

    async def fake_register_app(**_):
        return "wh"

    async def fake_register_sensors(url, webhook_id, initial):
        registered.append(initial)

    async def fake_update(url, webhook_id, new_states):
        updated.append(new_states)

    async def nothing(**_):
        pass

    monkeypatch.setattr(main_mod, "register_mobile_app", fake_register_app)
    monkeypatch.setattr(main_mod, "register_sensors", fake_register_sensors)
    monkeypatch.setattr(main_mod, "update_sensor_states", fake_update)
    app = SimpleNamespace(
        config={"mobile_app": {"webhook_id": "wh", "send_logged_in": send_logged_in}},
        _ha_url=lambda: "http://ha",
        _ha_websocket=None,
        save_config=lambda: None,
        _sync_power_buttons=nothing,
        _start_metrics_loop=lambda: None,
    )
    await main_mod.PrismDesktopApp._register_mobile_app(app)
    assert registered == [states]
    assert updated == ([states] if states else [])


def test_a_lost_connection_does_not_report_logged_out(main_mod, monkeypatch):
    started = []
    monkeypatch.setattr(main_mod, "_create_task_safe", lambda coro: started.append(coro))
    app = SimpleNamespace(
        _ws_connected=True,
        _offline_timer=SimpleNamespace(isActive=lambda: False, start=lambda: None),
        _push_sensor_state=lambda value: value,
    )
    main_mod.PrismDesktopApp.on_ws_disconnected(app)
    assert app._ws_connected is False
    assert started == []


async def test_register_sensors_sends_the_given_state(monkeypatch):
    sent = {}

    class Response:
        status = 201

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return False

    class Session(Response):
        def post(self, url, json, timeout):
            sent[json["data"]["unique_id"]] = json["data"]["state"]
            return Response()

    monkeypatch.setattr(mobile_app.aiohttp, "ClientSession", Session)
    monkeypatch.setattr(mobile_app.system_sensors, "collect", lambda ids: {})
    await mobile_app.register_sensors("http://ha", "wh", {"logged_in": "logged-in"})
    assert sent["logged_in"] == "logged-in"
    assert sent["cpu_usage"] == 0


def _signal(member, going, interface=ws.LOGIND_MANAGER):
    return SimpleNamespace(interface=interface, member=member, body=[going])


@pytest.mark.parametrize("member", ["PrepareForSleep", "PrepareForShutdown"])
def test_logind_reports_before_releasing_its_lock(member):
    read_end, write_end = os.pipe()
    os.close(read_end)
    held = []

    def leaving():
        os.fstat(write_end)  # still open: logind is still waiting for us
        held.append(True)

    watcher = ws.LogindSessionWatcher(leaving, lambda: None)
    watcher._lock_fds = [write_end]
    watcher.handle_signal(_signal(member, True))
    assert held == [True]
    assert watcher._lock_fds == []
    with pytest.raises(OSError):
        os.fstat(write_end)


async def test_logind_wake_up_reports_and_takes_a_new_lock():
    calls = []
    watcher = ws.LogindSessionWatcher(lambda: calls.append("leaving"), lambda: calls.append("resumed"))

    async def take_lock():
        calls.append("lock")

    watcher._take_delay_locks = take_lock
    watcher.handle_signal(_signal("PrepareForSleep", False))
    watcher.handle_signal(_signal("SessionNew", True))
    watcher.handle_signal(_signal("PrepareForSleep", True, interface="org.example.Other"))
    await asyncio.sleep(0)
    assert calls == ["resumed", "lock"]


def test_mac_notifications(qapp, monkeypatch):
    observers, later, calls = {}, [], []
    center = SimpleNamespace(
        addObserverForName_object_queue_usingBlock_=lambda name, obj, queue, block: observers.update({name: block})
    )
    appkit = SimpleNamespace(
        NSWorkspace=SimpleNamespace(
            sharedWorkspace=lambda: SimpleNamespace(notificationCenter=lambda: center),
        ),
        NSWorkspaceWillSleepNotification="sleep",
        NSWorkspaceDidWakeNotification="wake",
        NSWorkspaceWillPowerOffNotification="off",
    )
    monkeypatch.setitem(sys.modules, "AppKit", appkit)
    monkeypatch.setattr(ws.QTimer, "singleShot", lambda ms, fn: later.append((ms, fn)))
    ws.MacSessionWatcher(lambda: calls.append("leaving"), lambda: calls.append("resumed")).start()
    observers["sleep"](None)
    observers["wake"](None)
    observers["off"](None)
    assert calls == ["leaving", "resumed", "leaving"]
    # Still running after a power off means it was cancelled.
    assert later[0][0] == ws.CANCELLED_SHUTDOWN_GRACE * 1000
    later[0][1]()
    assert calls[-1] == "resumed"


@pytest.mark.parametrize(
    ("platform", "kind"),
    [
        ("win32", "WindowsSessionWatcher"),
        ("darwin", "MacSessionWatcher"),
        ("linux", "LogindSessionWatcher"),
    ],
)
def test_each_system_gets_its_watcher(qapp, monkeypatch, platform, kind):
    monkeypatch.setattr(ws.sys, "platform", platform)
    monkeypatch.setattr(getattr(ws, kind), "start", lambda self: None)
    assert type(ws.create_session_watcher(lambda: None, lambda: None)).__name__ == kind


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS notifications")
def test_real_mac_notifications(qapp):
    import AppKit

    calls = []
    watcher = ws.MacSessionWatcher(lambda: calls.append("leaving"), lambda: calls.append("resumed"))
    watcher.start()
    center = AppKit.NSWorkspace.sharedWorkspace().notificationCenter()
    try:
        center.postNotificationName_object_(AppKit.NSWorkspaceWillSleepNotification, None)
        center.postNotificationName_object_(AppKit.NSWorkspaceDidWakeNotification, None)
        assert calls == ["leaving", "resumed"]
        assert len(watcher._observers) == 3
    finally:
        for observer in watcher._observers:
            center.removeObserver_(observer)
