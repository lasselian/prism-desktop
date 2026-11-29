"""
Camera picture-in-picture: one floating window per camera, each fed by Home
Assistant's MJPEG stream.

The stream reconnects on its own. HA's still stream only sends a frame when
the picture changes, so a static camera goes quiet for long stretches; a read
timeout after frames have arrived is therefore a quiet reconnect, not an
error. Real failures (HTTP errors, no route to HA, a stream that ends before
any frame) show a status line over the last frame and back off.

JPEG decoding runs on a worker thread and only the newest frame is decoded,
so a fast native-MJPEG camera can't flood the GUI thread.

Home Assistant can also open and close these windows with `command_camera_pip`
push commands, optionally closing them again after a number of seconds.
"""

from __future__ import annotations

import asyncio
import logging
import math
from dataclasses import dataclass
from typing import Callable, Optional

import aiohttp
from PyQt6.QtCore import QBuffer, QByteArray, QIODevice, QSize, Qt, QTimer
from PyQt6.QtGui import QImage, QImageReader, QPixmap

from core.camera_stream import MjpegError, MjpegParser
from core.ha_client import CAMERA_ENTITY_RE, HAClient
from core.localization_manager import t
from ui.widgets.camera_pip import CameraPipWindow

# Translation key of the status line shown while a feed can't be read
STATUS_UNAVAILABLE = 'camera_pip.unavailable'

logger = logging.getLogger(__name__)

CONFIG_KEY = "camera_pip"
READ_TIMEOUT = 45  # seconds of silence before a quiet reconnect
BACKOFF = (2, 5, 10, 30, 60)

COMMAND_CAMERA_PIP = "command_camera_pip"
COMMAND_CAMERA_PIP_CLOSE = "command_camera_pip_close"
CAMERA_PIP_COMMANDS = frozenset({COMMAND_CAMERA_PIP, COMMAND_CAMERA_PIP_CLOSE})
# 24 hours; keeps the delay well inside QTimer's 32-bit millisecond range.
MAX_AUTO_CLOSE_SECONDS = 86400.0


@dataclass(frozen=True)
class CameraPipCommand:
    """A validated camera PiP push command."""

    action: str  # "open" or "close"
    entity_id: Optional[str] = None  # None on a close: every window
    duration: Optional[float] = None  # seconds until auto-close; None: stay open
    title: str = ""


def _clamp_duration(value: float) -> Optional[float]:
    """An auto-close delay in seconds, or None for anything that isn't a positive finite number."""
    if not 0 < value < math.inf:  # comparisons also reject NaN
        return None
    return min(value, MAX_AUTO_CLOSE_SECONDS)


def _parse_duration(raw: object) -> Optional[float]:
    """The optional `duration` of a push command; invalid values mean no auto-close."""
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None
    value = None
    if isinstance(raw, (int, float, str)) and not isinstance(raw, bool):
        try:
            value = float(raw)
        except (ValueError, OverflowError):
            pass
    if value is None or not math.isfinite(value) or value < 0:
        logger.warning("Camera PiP: ignoring invalid duration")
        return None
    return _clamp_duration(value)


def _parse_entity_id(raw: object) -> Optional[str]:
    if not isinstance(raw, str):
        return None
    entity_id = raw.strip()
    return entity_id if CAMERA_ENTITY_RE.fullmatch(entity_id) else None


def _parse_open(data: dict) -> Optional[CameraPipCommand]:
    entity_id = _parse_entity_id(data.get("entity_id"))
    if entity_id is None:
        logger.warning("Camera PiP: command needs a camera entity_id")
        return None
    title = data.get("title")
    return CameraPipCommand(
        action="open",
        entity_id=entity_id,
        duration=_parse_duration(data.get("duration")),
        title=title.strip() if isinstance(title, str) else "",
    )


def _parse_close(data: dict) -> Optional[CameraPipCommand]:
    raw = data.get("entity_id")
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return CameraPipCommand(action="close")  # close all
    entity_id = _parse_entity_id(raw)
    if entity_id is None:
        logger.warning("Camera PiP: close command has an invalid entity_id")
        return None
    return CameraPipCommand(action="close", entity_id=entity_id)


def parse_camera_pip_command(command: object, data: object = None) -> Optional[CameraPipCommand]:
    """Validate a mobile_app push command; None if it isn't a usable camera PiP command."""
    if not isinstance(command, str):
        return None
    cmd = command.strip().lower()
    if cmd not in CAMERA_PIP_COMMANDS:
        return None
    payload = data if isinstance(data, dict) else {}
    if cmd == COMMAND_CAMERA_PIP:
        return _parse_open(payload)
    return _parse_close(payload)


class _HttpStatus(Exception):
    def __init__(self, status: int):
        super().__init__(status)
        self.status = status


# Failures a stream attempt recovers from by reconnecting; anything else stops the feed.
_STREAM_FAILURES = (_HttpStatus, aiohttp.ClientError, OSError, ValueError, MjpegError)


class _StreamAttempt:
    """One connection attempt; still readable after the stream fails."""

    __slots__ = ("got_frame",)

    def __init__(self):
        self.got_frame = False


class _Latest:
    """Single-slot mailbox: a new item replaces one nobody has taken yet."""

    def __init__(self):
        self._item: Optional[bytes] = None
        self._event = asyncio.Event()

    def put(self, item: bytes):
        self._item = item
        self._event.set()

    async def get(self) -> bytes:
        await self._event.wait()
        self._event.clear()
        item, self._item = self._item, None
        return item


def decode_frame(data: bytes, target: QSize) -> Optional[QImage]:
    """Decode a JPEG (or PNG) frame, shrinking it while decoding when it is
    much bigger than `target`. Safe to call from a worker thread."""
    buf = QBuffer()
    buf.setData(QByteArray(data))
    if not buf.open(QIODevice.OpenModeFlag.ReadOnly):
        return None
    reader = QImageReader(buf)
    size = reader.size()
    if size.isValid() and target.isValid() and size.width() > target.width() and size.height() > target.height():
        # libjpeg decodes straight to 1/2, 1/4 or 1/8 size, which is far
        # cheaper than decoding a 4K frame and scaling it afterwards.
        reader.setScaledSize(size.scaled(target, Qt.AspectRatioMode.KeepAspectRatioByExpanding))
    image = reader.read()
    return None if image.isNull() else image


class CameraPipManager:
    def __init__(
        self,
        ha_client: HAClient,
        get_config: Callable[[], dict],
        save_config: Callable[[], None],
        cached_pixmap: Callable[[str], Optional[QPixmap]] = lambda _e: None,
    ):
        self._ha = ha_client
        self._get_config = get_config
        self._save_config = save_config
        self._cached_pixmap = cached_pixmap
        self._windows: dict[str, CameraPipWindow] = {}
        self._tasks: dict[str, asyncio.Task] = {}
        self._auto_close_timers: dict[str, QTimer] = {}
        self._remote_entities: set[str] = set()  # windows no tile owns (Home Assistant, quick search)

    # -- public ------------------------------------------------------------------

    def is_open(self, entity_id: str) -> bool:
        return entity_id in self._windows

    def open_entities(self) -> list[str]:
        """The cameras that have a window open (a copy, safe to close() while looping)."""
        return list(self._windows)

    def is_remote(self, entity_id: str) -> bool:
        """Whether the open window belongs to no tile (opened by Home Assistant or
        quick search, and not since opened from a tile)."""
        return entity_id in self._remote_entities

    def has_auto_close(self, entity_id: str) -> bool:
        return entity_id in self._auto_close_timers

    def open(
        self, entity_id: str, title: str = "", *, duration: Optional[float] = None, remote: bool = False
    ) -> Optional[CameraPipWindow]:
        """Open a PiP window for a camera, or bring back the one already open.

        `duration` closes the window after that many seconds. On a window that
        is already open it only restarts a running countdown: a window without
        one stays open, and opening without a duration cancels it. `remote`
        marks a new window as not belonging to a tile; reopening with it keeps
        a window's current owner.
        """
        if not isinstance(entity_id, str) or not CAMERA_ENTITY_RE.fullmatch(entity_id):
            logger.warning("Camera PiP: not a camera entity")
            return None
        if isinstance(duration, (int, float)) and not isinstance(duration, bool):
            duration = _clamp_duration(duration)
        else:
            duration = None
        win = self._windows.get(entity_id)
        if win is not None:
            self._reopen(entity_id, win, title, duration, remote)
            return win

        seed = self._cached_pixmap(entity_id)
        if seed is not None and seed.isNull():
            seed = None
        aspect = seed.width() / max(1, seed.height()) if seed is not None else 16 / 9
        win = CameraPipWindow(title or entity_id, aspect)
        if seed is not None:
            win.set_frame(seed.toImage())
        else:
            win.set_status(t("camera_pip.connecting"))

        saved = self._positions().get(entity_id)
        if not (isinstance(saved, dict) and win.restore(saved)):
            win.place_default(offset=32 * len(self._windows))

        win.close_requested.connect(lambda e=entity_id: self.close(e))
        win.geometry_committed.connect(lambda e=entity_id: self._remember_geometry(e))
        self._windows[entity_id] = win
        win.show()
        self._start(entity_id, win)
        if remote:
            self._remote_entities.add(entity_id)
        if duration is not None:
            self._arm_auto_close(entity_id, duration)
        return win

    def reconnect_all(self):
        """Restart every stream. Call after the HA URL or token changed:
        closing the HTTP session does not wake a reader in the middle of a
        streaming response, so the old streams would hang on their last frame."""
        for entity_id, win in self._windows.items():
            task = self._tasks.pop(entity_id, None)
            if task is not None:
                task.cancel()
            self._start(entity_id, win)

    def close(self, entity_id: str):
        self._cancel_auto_close(entity_id)
        self._remote_entities.discard(entity_id)
        task = self._tasks.pop(entity_id, None)
        if task is not None:
            task.cancel()
        win = self._windows.pop(entity_id, None)
        if win is not None:
            win.hide()
            win.deleteLater()

    def close_all(self):
        while self._windows:  # close() removes each window
            self.close(next(iter(self._windows)))

    # -- lifetime ----------------------------------------------------------------

    def _reopen(self, entity_id: str, win: CameraPipWindow, title: str, duration: Optional[float], remote: bool):
        if title:
            win.set_title(title)
        if not remote:
            self._remote_entities.discard(entity_id)  # opened from a tile: the tile owns it now
        if duration is None:
            self._cancel_auto_close(entity_id)
        elif entity_id in self._auto_close_timers:
            self._arm_auto_close(entity_id, duration)
        # else: never put a countdown on a window that was meant to stay.
        win.show()
        win.raise_()

    def _arm_auto_close(self, entity_id: str, duration: float):
        self._cancel_auto_close(entity_id)
        timer = QTimer()
        timer.setSingleShot(True)
        timer.timeout.connect(lambda e=entity_id: self.close(e))
        self._auto_close_timers[entity_id] = timer
        timer.start(max(1, round(duration * 1000)))

    def _cancel_auto_close(self, entity_id: str):
        timer = self._auto_close_timers.pop(entity_id, None)
        if timer is not None:
            timer.stop()
            timer.deleteLater()

    # -- geometry ----------------------------------------------------------------

    def _positions(self) -> dict:
        section = self._get_config().get(CONFIG_KEY)
        positions = section.get("positions") if isinstance(section, dict) else None
        return positions if isinstance(positions, dict) else {}

    def _remember_geometry(self, entity_id: str):
        win = self._windows.get(entity_id)
        if win is None:
            return
        # Read the config at save time: a settings save swaps the dict out.
        config = self._get_config()
        section = config.get(CONFIG_KEY)
        if not isinstance(section, dict):
            section = config[CONFIG_KEY] = {}
        positions = section.get("positions")
        if not isinstance(positions, dict):
            positions = section["positions"] = {}
        positions[entity_id] = win.saved_geometry()
        self._save_config()

    # -- feed --------------------------------------------------------------------

    def _start(self, entity_id: str, win: CameraPipWindow):
        # Started on the next loop turn: opens come from Qt slots, and
        # creating tasks from inside a qasync callback can re-enter it.
        def start():
            if self._windows.get(entity_id) is win and entity_id not in self._tasks:
                self._tasks[entity_id] = asyncio.ensure_future(self._run(entity_id, win))

        QTimer.singleShot(0, start)

    async def _run(self, entity_id: str, win: CameraPipWindow):
        box = _Latest()
        decoder = asyncio.ensure_future(self._decode_loop(entity_id, win, box))
        try:
            await self._read_loop(entity_id, win, box)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Camera PiP feed stopped")
            if self._alive(entity_id, win):
                win.set_status(t(STATUS_UNAVAILABLE))
        finally:
            decoder.cancel()

    async def _read_loop(self, entity_id: str, win: CameraPipWindow, box: _Latest):
        failures = 0
        while True:
            got_frame, status, delay = await self._stream_once(entity_id, win, box)
            if got_frame:
                failures = 0
            if delay is None:
                delay = BACKOFF[min(failures, len(BACKOFF) - 1)]
            if status is not None:
                failures += 1
                if self._alive(entity_id, win):
                    win.set_status(status)
            await asyncio.sleep(delay)

    async def _stream_once(self, entity_id: str, win: CameraPipWindow, box: _Latest):
        """Read one stream to its end; return (got a frame, status line or None, retry delay or None)."""
        attempt = _StreamAttempt()
        try:
            await self._pump_stream(entity_id, win, box, attempt)
        except _STREAM_FAILURES as exc:
            return (attempt.got_frame, *self._failure_status(exc, attempt.got_frame))
        # HA ended the stream (it does when the camera returns no image).
        if attempt.got_frame:
            return True, None, 1
        return False, t(STATUS_UNAVAILABLE), None

    async def _pump_stream(self, entity_id: str, win: CameraPipWindow, box: _Latest, attempt: _StreamAttempt):
        """Read one stream until it ends, handing the newest frame to the decoder."""
        async with self._ha.camera_stream(entity_id, read_timeout=READ_TIMEOUT) as resp:
            if resp.status != 200:
                raise _HttpStatus(resp.status)
            parser = MjpegParser()
            async for chunk in resp.content.iter_any():
                frames = parser.feed(chunk)
                if not frames:
                    continue
                box.put(frames[-1])
                if not attempt.got_frame:
                    attempt.got_frame = True
                    if self._alive(entity_id, win):
                        win.set_status(None)

    @staticmethod
    def _failure_status(exc: Exception, got_frame: bool) -> tuple[Optional[str], Optional[float]]:
        """Status line and retry delay for a failed attempt (None delay: use the backoff)."""
        if isinstance(exc, _HttpStatus):
            logger.info("Camera PiP: HTTP %s", exc.status)
            if exc.status in (401, 403):
                return t("camera_pip.unauthorized"), 30
            if exc.status == 404:
                return t("camera_pip.not_found"), 60
            return t(STATUS_UNAVAILABLE), None
        if isinstance(exc, aiohttp.ConnectionTimeoutError):
            return t("camera_pip.no_connection"), None
        if isinstance(exc, TimeoutError):
            # A read timeout (aiohttp's ServerTimeoutError). After frames
            # this is a static picture, not a fault: reconnect at once.
            return (None, 0) if got_frame else (t("camera_pip.not_responding"), None)
        if isinstance(exc, ValueError):
            return t("camera_pip.not_configured"), 30
        if isinstance(exc, MjpegError):
            logger.info("Camera PiP: %s", exc)
            return t(STATUS_UNAVAILABLE), None
        # aiohttp.ClientError or OSError. Never log the URL; only the kind of failure.
        logger.info("Camera PiP: connection failed (%s)", type(exc).__name__)
        return t("camera_pip.no_connection"), None

    async def _decode_loop(self, entity_id: str, win: CameraPipWindow, box: _Latest):
        loop = asyncio.get_running_loop()
        while True:
            data = await box.get()
            if not self._alive(entity_id, win):
                return
            dpr = win.devicePixelRatioF()
            # Some headroom so a window that grows a little stays sharp.
            target = QSize(round(win.width() * dpr * 1.5), round(win.height() * dpr * 1.5))
            try:
                image = await loop.run_in_executor(None, decode_frame, data, target)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.debug("Camera PiP: frame decode failed", exc_info=True)
                continue
            # The window may have been closed while the frame was decoding.
            if image is not None and self._alive(entity_id, win):
                win.set_frame(image)

    def _alive(self, entity_id: str, win: CameraPipWindow) -> bool:
        return self._windows.get(entity_id) is win
