"""The logind watcher against a real D-Bus daemon, with a stand-in logind that hands out real locks."""

import asyncio
import os
import shutil
import subprocess
import sys

import pytest

from services import session_watcher as ws

pytestmark = pytest.mark.skipif(
    not sys.platform.startswith("linux") or not shutil.which("dbus-daemon"),
    reason="needs Linux and dbus-daemon",
)


@pytest.fixture
def bus_address(monkeypatch):
    daemon = subprocess.Popen(
        ["dbus-daemon", "--session", "--nofork", "--print-address=1"], stdout=subprocess.PIPE, text=True
    )
    try:
        address = daemon.stdout.readline().strip()
        monkeypatch.setenv("DBUS_SYSTEM_BUS_ADDRESS", address)
        yield address
    finally:
        daemon.terminate()
        daemon.wait(timeout=10)


class FakeLogind:
    """Answers Inhibit with the write end of a pipe, and keeps the read end."""

    def __init__(self):
        self.locks = []  # (read end, write end) of each lock handed out
        self.requests = []
        self.bus = None

    async def start(self, address):
        from dbus_next.aio import MessageBus

        self.bus = await MessageBus(bus_address=address, negotiate_unix_fd=True).connect()
        self.bus.add_message_handler(self._handle)
        await self.bus.request_name(ws.LOGIND_NAME)

    def _handle(self, msg):
        from dbus_next import Message

        if msg.interface != ws.LOGIND_MANAGER or msg.member != "Inhibit":
            return None
        read_end, write_end = os.pipe()
        os.set_blocking(read_end, False)
        self.locks.append((read_end, write_end))
        self.requests.append(msg.body)
        return Message.new_method_return(msg, "h", [0], [write_end])

    async def emit(self, member, going):
        from dbus_next import Message

        await self.bus.send(Message.new_signal(ws.LOGIND_PATH, ws.LOGIND_MANAGER, member, "b", [going]))

    def held(self, index):
        """True while anyone still has the write end of that lock open."""
        try:
            return os.read(self.locks[index][0], 1) != b""
        except BlockingIOError:
            return True


async def until(condition):
    for _ in range(200):
        if condition():
            return
        await asyncio.sleep(0.025)
    raise AssertionError("timed out")


@pytest.mark.parametrize("member", ["PrepareForSleep", "PrepareForShutdown"])
async def test_locks_are_held_until_the_report_and_taken_again_after(bus_address, member):
    pytest.importorskip("dbus_next")
    logind = FakeLogind()
    await logind.start(bus_address)
    calls = []
    watcher = ws.LogindSessionWatcher(
        lambda: calls.append(("leaving", logind.held(0) and logind.held(1))), lambda: calls.append(("resumed", None))
    )
    try:
        await watcher._connect()
        assert len(watcher._lock_fds) == 2
        assert not any(os.get_inheritable(fd) for fd in watcher._lock_fds)
        for _, write_end in logind.locks:
            os.close(write_end)  # only the watcher's copies of the locks are left
        assert logind.held(0) and logind.held(1)
        # logind refuses "sleep:shutdown" to a normal user
        assert [(body[0], body[3]) for body in logind.requests] == [("sleep", "delay"), ("shutdown", "delay")]

        await logind.emit(member, True)
        await until(lambda: calls)
        assert calls == [("leaving", True)]
        await until(lambda: not logind.held(0) and not logind.held(1))

        await logind.emit(member, False)
        await until(lambda: len(logind.locks) == 4 and len(watcher._lock_fds) == 2)
        assert calls[-1] == ("resumed", None)
    finally:
        watcher._release_delay_locks()
        if watcher._bus:
            watcher._bus.disconnect()
        logind.bus.disconnect()
