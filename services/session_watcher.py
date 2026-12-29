"""Tells Prism when the PC is about to shut down or sleep, and when it is back.

Each system has its own way of saying so:

* Windows sends window messages to every top-level window.
* Linux: systemd-logind emits D-Bus signals, and waits for whoever holds a
  "delay" inhibitor lock.
* macOS posts notifications on NSWorkspace's notification centre.

on_leaving runs inside the system's own handler, which waits a few seconds for
it to return before carrying on, so it has to do its work synchronously, and it
must not raise.
"""

import asyncio
import ctypes.wintypes
import logging
import os
import sys
from typing import Callable

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QWidget

from core.utils import keep_task

logger = logging.getLogger(__name__)

WM_ENDSESSION = 0x0016
WM_POWERBROADCAST = 0x0218
PBT_APMSUSPEND = 0x0004
PBT_APMRESUMEAUTOMATIC = 0x0012  # sent on every wake-up, with or without a user present
DEVICE_NOTIFY_WINDOW_HANDLE = 0

LOGIND_NAME = "org.freedesktop.login1"
LOGIND_PATH = "/org/freedesktop/login1"
LOGIND_MANAGER = "org.freedesktop.login1.Manager"

# macOS announces a shutdown before the apps have agreed to it. If Prism is still
# running this long afterwards, the shutdown was cancelled.
CANCELLED_SHUTDOWN_GRACE = 180  # seconds


class WindowsSessionWatcher(QWidget):
    """A widget that is never shown: being a top-level window is enough."""

    def __init__(self, on_leaving: Callable[[], None], on_resumed: Callable[[], None]):
        super().__init__()
        self._on_leaving = on_leaving
        self._on_resumed = on_resumed
        self._asleep = False
        self._registration = None

    def start(self):
        window = int(self.winId())  # creates the native window without showing it
        # PCs with Modern Standby only tell windows that asked about sleep.
        register = ctypes.WinDLL("user32", use_last_error=True).RegisterSuspendResumeNotification
        register.argtypes = [ctypes.wintypes.HANDLE, ctypes.wintypes.DWORD]
        register.restype = ctypes.wintypes.HANDLE
        self._registration = register(window, DEVICE_NOTIFY_WINDOW_HANDLE)
        if not self._registration:
            logger.warning(f"[Session] No sleep notifications: error {ctypes.get_last_error()}")

    def nativeEvent(self, event_type, message):
        msg = ctypes.wintypes.MSG.from_address(int(message))
        self.handle_message(msg.message, msg.wParam)
        return False, 0  # leave the message to Qt

    def handle_message(self, message: int, wparam: int):
        # WM_ENDSESSION with a false wParam means the shutdown was cancelled.
        if message == WM_ENDSESSION and wparam:
            self._on_leaving()
        elif message == WM_POWERBROADCAST and wparam in (PBT_APMSUSPEND, PBT_APMRESUMEAUTOMATIC):
            asleep = wparam == PBT_APMSUSPEND
            if asleep == self._asleep:
                return  # can come twice: as a broadcast and because start() asked for it
            self._asleep = asleep
            (self._on_leaving if asleep else self._on_resumed)()


class LogindSessionWatcher:
    """Linux with systemd-logind. Without it, nothing is reported."""

    def __init__(self, on_leaving: Callable[[], None], on_resumed: Callable[[], None]):
        self._on_leaving = on_leaving
        self._on_resumed = on_resumed
        self._bus = None
        self._lock_fds = []

    def start(self):
        # Deferred: the event loop is not running yet.
        QTimer.singleShot(0, lambda: keep_task(asyncio.create_task(self._connect())))

    async def _connect(self):
        try:
            from dbus_next import BusType
            from dbus_next.aio import MessageBus

            self._bus = await MessageBus(bus_type=BusType.SYSTEM, negotiate_unix_fd=True).connect()
            self._bus.add_message_handler(self.handle_signal)
            rule = f"type='signal',sender='{LOGIND_NAME}',interface='{LOGIND_MANAGER}',path='{LOGIND_PATH}'"
            await self._call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "AddMatch", rule)
            await self._take_delay_locks()
        except Exception as e:
            logger.warning(f"[Session] Shutdown and sleep will not be reported, logind is unreachable: {e}")

    async def _call(self, destination: str, path: str, interface: str, member: str, *args: str):
        from dbus_next import Message

        return await self._bus.call(
            Message(
                destination=destination,
                path=path,
                interface=interface,
                member=member,
                signature="s" * len(args),
                body=list(args),
            )
        )

    async def _take_delay_locks(self):
        """Ask logind to wait for us before it shuts down or suspends."""
        self._release_delay_locks()
        # One lock each: logind refuses "sleep:shutdown" to anyone but root.
        for what in ("sleep", "shutdown"):
            reply = await self._call(
                LOGIND_NAME,
                LOGIND_PATH,
                LOGIND_MANAGER,
                "Inhibit",
                what,
                "Prism Desktop",
                "Tell Home Assistant that this PC is going away",
                "delay",
            )
            if reply.unix_fds:
                fd = reply.unix_fds[reply.body[0]]
                os.set_inheritable(fd, False)  # or a browser opened by Prism would keep the lock
                self._lock_fds.append(fd)
            else:
                reason = reply.body or reply.error_name
                logger.warning(
                    f"[Session] No {what} lock from logind, the PC may leave before it is reported: {reason}"
                )

    def _release_delay_locks(self):
        while self._lock_fds:
            os.close(self._lock_fds.pop())

    def handle_signal(self, msg):
        if msg.interface != LOGIND_MANAGER or msg.member not in ("PrepareForSleep", "PrepareForShutdown"):
            return
        if msg.body[0]:
            try:
                self._on_leaving()
            finally:
                self._release_delay_locks()  # logind carries on once they are closed
        else:
            self._on_resumed()
            keep_task(asyncio.ensure_future(self._take_delay_locks()))


class MacSessionWatcher:
    def __init__(self, on_leaving: Callable[[], None], on_resumed: Callable[[], None]):
        self._on_leaving = on_leaving
        self._on_resumed = on_resumed
        self._observers = []
        self._cancelled_timer = QTimer()
        self._cancelled_timer.setSingleShot(True)
        self._cancelled_timer.setInterval(CANCELLED_SHUTDOWN_GRACE * 1000)
        self._cancelled_timer.timeout.connect(self._on_resumed)

    def start(self):
        try:
            import AppKit

            center = AppKit.NSWorkspace.sharedWorkspace().notificationCenter()
            for name, handler in (
                (AppKit.NSWorkspaceWillSleepNotification, lambda _: self._sleep()),
                (AppKit.NSWorkspaceDidWakeNotification, lambda _: self._on_resumed()),
                (AppKit.NSWorkspaceWillPowerOffNotification, lambda _: self._power_off()),
            ):
                self._observers.append(center.addObserverForName_object_queue_usingBlock_(name, None, None, handler))
        except Exception as e:
            logger.warning(f"[Session] Shutdown and sleep will not be reported: {e}")

    def _sleep(self):
        self._cancelled_timer.stop()  # waking up reports the PC as back
        self._on_leaving()

    def _power_off(self):
        """The user is shutting down or logging out."""
        self._on_leaving()
        self._cancelled_timer.start()  # starts over if an earlier shutdown was cancelled


def create_session_watcher(on_leaving: Callable[[], None], on_resumed: Callable[[], None]):
    """The started watcher for this system, or None if there is none for it."""
    if sys.platform == "win32":
        watcher = WindowsSessionWatcher(on_leaving, on_resumed)
    elif sys.platform == "darwin":
        watcher = MacSessionWatcher(on_leaving, on_resumed)
    elif sys.platform.startswith("linux"):
        watcher = LogindSessionWatcher(on_leaving, on_resumed)
    else:
        return None
    watcher.start()
    return watcher
