import asyncio
import logging

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer
from PyQt6.QtCore import QBuffer, QByteArray, QIODevice, QSize
from PyQt6.QtGui import QColor, QImage, QPixmap
from PyQt6.QtWidgets import QApplication

import services.camera_pip as cp
from core.ha_client import HAClient

TOKEN = "tok-pip"


def jpeg_bytes(w=320, h=180, color="#cc3344") -> bytes:
    img = QImage(w, h, QImage.Format.Format_RGB32)
    img.fill(QColor(color))
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "JPEG")
    return bytes(ba)


def part(img: bytes) -> bytes:
    return (
        b"--frameboundary\r\nContent-Type: image/jpeg\r\nContent-Length: "
        + str(len(img)).encode()
        + b"\r\n\r\n"
        + img
        + b"\r\n"
    )


class FakeHA:
    def __init__(self):
        self.hits: dict[str, int] = {}
        self.auth: list[str] = []
        self.cancelled = asyncio.Event()

    def app(self):
        app = web.Application()
        app.router.add_get("/api/camera_proxy_stream/{entity}", self.stream)
        return app

    async def stream(self, request):
        entity = request.match_info["entity"]
        self.hits[entity] = self.hits.get(entity, 0) + 1
        self.auth.append(request.headers.get("Authorization", ""))
        if entity == "camera.missing":
            raise web.HTTPNotFound()
        if entity == "camera.locked":
            raise web.HTTPUnauthorized()
        resp = web.StreamResponse(headers={"Content-Type": "multipart/x-mixed-replace;boundary=--frameboundary"})
        await resp.prepare(request)
        if entity == "camera.dies":
            return resp  # ends before any frame
        frame = jpeg_bytes(400, 300) if entity == "camera.square" else jpeg_bytes()
        await resp.write(part(frame) + part(frame))
        try:
            # camera.quiet goes silent like a static picture; the rest hold
            # the stream open the same way until the client goes away.
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            self.cancelled.set()
            raise
        return resp


@pytest.fixture
async def ha(monkeypatch):
    monkeypatch.setattr(cp, "READ_TIMEOUT", 0.4)
    monkeypatch.setattr(cp, "BACKOFF", (0.05,))
    # Status checks compare translation keys, whatever language another test loaded.
    monkeypatch.setattr(cp, "t", lambda key, **kw: key)
    fake = FakeHA()
    server = TestServer(fake.app(), host="127.0.0.1")
    await server.start_server()
    client = HAClient(f"http://127.0.0.1:{server.port}", TOKEN)
    yield fake, client
    await client.close()
    await server.close()


@pytest.fixture
def manager(ha, qapp):
    _, client = ha
    config = {}
    saves = []
    cache = {}
    mgr = cp.CameraPipManager(client, lambda: config, lambda: saves.append(1), cached_pixmap=lambda e: cache.get(e))
    mgr.test_config, mgr.test_saves, mgr.test_cache = config, saves, cache
    yield mgr
    mgr.close_all()


async def until(cond, timeout=5.0):
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    while not cond():
        if loop.time() > end:
            raise AssertionError("condition not met in time")
        QApplication.processEvents()
        await asyncio.sleep(0.02)


async def test_stream_frames_reach_the_window(ha, manager):
    fake, _ = ha
    win = manager.open("camera.front", "Front")
    assert win._status == "camera_pip.connecting"
    await until(win.has_frame)
    assert win._status is None
    assert fake.auth[0] == f"Bearer {TOKEN}"


async def test_opening_twice_reuses_the_window(ha, manager):
    a = manager.open("camera.front", "Front")
    b = manager.open("camera.front", "Front")
    assert a is b


@pytest.mark.parametrize("bad", ["light.kitchen", "camera.a/../x", ""])
async def test_non_camera_ids_are_refused(manager, bad):
    assert manager.open(bad, "x") is None
    assert not manager.is_open(bad)


async def test_new_aspect_from_the_stream(ha, manager):
    win = manager.open("camera.square", "Square")
    await until(win.has_frame)
    assert abs(win.aspect - 4 / 3) < 0.02


async def test_http_404_shows_not_found_and_keeps_trying(ha, manager, monkeypatch):
    fake, _ = ha
    win = manager.open("camera.missing", "Gone")
    await until(lambda: win._status == "camera_pip.not_found")


async def test_http_401_shows_unauthorized(ha, manager):
    win = manager.open("camera.locked", "Locked")
    await until(lambda: win._status == "camera_pip.unauthorized")


async def test_stream_ending_before_a_frame_is_a_failure_with_backoff(ha, manager):
    fake, _ = ha
    win = manager.open("camera.dies", "Dies")
    await until(lambda: win._status == "camera_pip.unavailable")
    await until(lambda: fake.hits.get("camera.dies", 0) >= 3)


async def test_silent_static_camera_reconnects_quietly(ha, manager):
    fake, _ = ha
    win = manager.open("camera.quiet", "Quiet")
    await until(win.has_frame)
    statuses = []
    orig = win.set_status
    win.set_status = lambda s: (statuses.append(s), orig(s))
    await until(lambda: fake.hits.get("camera.quiet", 0) >= 3, timeout=5)
    assert all(s is None for s in statuses), statuses
    assert win._status is None


async def test_close_stops_the_stream(ha, manager):
    fake, _ = ha
    win = manager.open("camera.front", "Front")
    await until(win.has_frame)
    manager.close("camera.front")
    assert not manager.is_open("camera.front")
    await asyncio.wait_for(fake.cancelled.wait(), 5)


async def test_geometry_is_saved_per_camera_and_restored(ha, manager):
    win = manager.open("camera.front", "Front")
    screen = QApplication.primaryScreen().availableGeometry()
    win.setGeometry(screen.left() + 20, screen.top() + 30, 300, 169)
    win.geometry_committed.emit()
    saved = manager.test_config["camera_pip"]["positions"]["camera.front"]
    assert saved == {"x": screen.left() + 20, "y": screen.top() + 30, "w": 300}
    assert manager.test_saves
    manager.close("camera.front")
    again = manager.open("camera.front", "Front")
    assert again.geometry().topLeft() == win.geometry().topLeft()


async def test_saving_survives_a_config_swap(ha, manager):
    # A settings save replaces the config dict; the manager must write to
    # the current one, not a copy it held on to.
    win = manager.open("camera.front", "Front")
    new = {"appearance": {}}
    manager._get_config = lambda: new
    win.geometry_committed.emit()
    assert "camera.front" in new["camera_pip"]["positions"]


async def test_cached_snapshot_seeds_the_window(ha, manager):
    img = QImage(400, 300, QImage.Format.Format_RGB32)
    img.fill(QColor("#224466"))
    manager.test_cache["camera.front"] = QPixmap.fromImage(img)
    win = manager.open("camera.front", "Front")
    assert win.has_frame() and win._status is None
    assert abs(win.aspect - 4 / 3) < 0.02


def test_decode_shrinks_big_frames(qapp):
    data = jpeg_bytes(1600, 1200)
    img = cp.decode_frame(data, QSize(400, 300))
    assert img is not None and img.width() < 1600 and img.width() >= 400
    full = cp.decode_frame(data, QSize(4000, 3000))
    assert full.width() == 1600
    assert cp.decode_frame(b"not an image", QSize(10, 10)) is None


async def test_reconnect_all_restarts_streams_after_a_session_swap(ha, manager):
    # Closing the session does not wake a reader mid-stream; reconnect_all must.
    fake, client = ha
    win = manager.open("camera.front", "Front")
    await until(win.has_frame)
    first_task = manager._tasks["camera.front"]
    await client.close()
    client.configure(client.url, TOKEN)
    manager.reconnect_all()
    await until(lambda: fake.hits.get("camera.front", 0) >= 2)
    await until(lambda: manager._tasks.get("camera.front") not in (None, first_task))
    assert first_task.cancelled() or first_task.done()
    assert manager.is_open("camera.front") and win._status is None


# -- push commands -------------------------------------------------------------


def open_cmd(**data):
    return cp.parse_camera_pip_command("command_camera_pip", {"entity_id": "camera.front", **data})


def test_command_constants():
    assert cp.CAMERA_PIP_COMMANDS == {"command_camera_pip", "command_camera_pip_close"}
    assert cp.MAX_AUTO_CLOSE_SECONDS == 86400.0


def test_parse_open_command():
    assert open_cmd() == cp.CameraPipCommand("open", "camera.front", None, "")
    assert open_cmd(duration=30, title="  Front door ") == cp.CameraPipCommand(
        "open", "camera.front", 30.0, "Front door"
    )


@pytest.mark.parametrize("command", ["command_camera_pip", "  COMMAND_Camera_PiP \n"])
def test_parse_normalizes_command_and_strips_entity_id(command):
    cmd = cp.parse_camera_pip_command(command, {"entity_id": "  camera.front  "})
    assert cmd == cp.CameraPipCommand("open", "camera.front")


@pytest.mark.parametrize("title", [None, 5, ["x"], "   "])
def test_parse_open_ignores_unusable_titles(title):
    assert open_cmd(title=title).title == ""


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("30", 30.0),
        (" 2.5 ", 2.5),
        (30, 30.0),
        (0.5, 0.5),
        (0, None),
        (0.0, None),
        ("0", None),
        ("", None),
        ("   ", None),
        (None, None),
        (86400, 86400.0),
        (86401, 86400.0),
        ("1e12", 86400.0),
        (10**30, 86400.0),
    ],
)
def test_parse_duration(raw, expected, caplog):
    with caplog.at_level(logging.WARNING, logger=cp.__name__):
        cmd = open_cmd(duration=raw)
    assert cmd.action == "open" and cmd.duration == expected
    assert not caplog.records


@pytest.mark.parametrize(
    "raw",
    [
        True,
        False,
        -1,
        -0.5,
        "-3",
        float("nan"),
        float("inf"),
        float("-inf"),
        "nan",
        "inf",
        "soon",
        [30],
        {"s": 30},
        10**400,
    ],
)
def test_parse_invalid_duration_opens_without_auto_close(raw, caplog):
    with caplog.at_level(logging.WARNING, logger=cp.__name__):
        cmd = open_cmd(duration=raw)
    assert cmd.action == "open" and cmd.duration is None
    assert "invalid duration" in caplog.text


BAD_ENTITY_IDS = ["light.kitchen", "camera.", "camera.a/../x", "Camera.Front", "camera.a b", 5, ["camera.front"]]


@pytest.mark.parametrize(
    "data", [{}, {"entity_id": None}, {"entity_id": ""}] + [{"entity_id": bad} for bad in BAD_ENTITY_IDS]
)
def test_parse_open_rejects_missing_or_invalid_entity(data, caplog):
    with caplog.at_level(logging.WARNING, logger=cp.__name__):
        assert cp.parse_camera_pip_command("command_camera_pip", data) is None
    assert caplog.records


@pytest.mark.parametrize("data", [{}, {"entity_id": None}, {"entity_id": ""}, {"entity_id": "  "}, None, "x", 7])
def test_parse_close_all(data):
    cmd = cp.parse_camera_pip_command("command_camera_pip_close", data)
    assert cmd == cp.CameraPipCommand("close", None)


def test_parse_close_one():
    cmd = cp.parse_camera_pip_command(" COMMAND_CAMERA_PIP_CLOSE ", {"entity_id": " camera.front "})
    assert cmd == cp.CameraPipCommand("close", "camera.front")


@pytest.mark.parametrize("bad", BAD_ENTITY_IDS)
def test_parse_close_rejects_invalid_entity(bad, caplog):
    # A bad entity_id must not fall back to closing everything.
    with caplog.at_level(logging.WARNING, logger=cp.__name__):
        assert cp.parse_camera_pip_command("command_camera_pip_close", {"entity_id": bad}) is None
    assert caplog.records


@pytest.mark.parametrize("data", [None, "camera.front", ["camera.front"]])
def test_parse_open_with_non_dict_data(data):
    assert cp.parse_camera_pip_command("command_camera_pip", data) is None


@pytest.mark.parametrize("command", ["command_shutdown", "camera_pip", "", None, 3, ["command_camera_pip"]])
def test_parse_ignores_unrelated_commands(command):
    assert cp.parse_camera_pip_command(command, {"entity_id": "camera.front"}) is None


# -- auto-close and remote windows ---------------------------------------------


async def test_auto_close_closes_the_window_and_stops_the_stream(ha, manager):
    fake, _ = ha
    win = manager.open("camera.front", "Front", duration=0.5, remote=True)
    assert manager.has_auto_close("camera.front") and manager.is_remote("camera.front")
    await until(win.has_frame)
    await until(lambda: not manager.is_open("camera.front"))
    await asyncio.wait_for(fake.cancelled.wait(), 5)
    assert not manager.has_auto_close("camera.front") and not manager.is_remote("camera.front")
    assert "camera.front" not in manager._tasks


async def test_plain_open_is_neither_timed_nor_remote(manager):
    manager.open("camera.front", "Front")
    assert not manager.has_auto_close("camera.front") and not manager.is_remote("camera.front")


@pytest.mark.parametrize("duration", [None, 0, -1, True, float("nan"), float("inf"), "30"])
async def test_open_ignores_unusable_durations(manager, duration):
    manager.open("camera.front", duration=duration)
    assert manager.is_open("camera.front") and not manager.has_auto_close("camera.front")


async def test_open_caps_the_duration(manager):
    manager.open("camera.front", duration=10**12)
    assert manager._auto_close_timers["camera.front"].interval() == 86_400_000


async def test_repeat_timed_trigger_extends_the_lifetime(manager):
    win = manager.open("camera.front", duration=0.3, remote=True)
    first = manager._auto_close_timers["camera.front"]
    assert manager.open("camera.front", duration=60, remote=True) is win
    second = manager._auto_close_timers["camera.front"]
    assert second is not first and second.interval() == 60_000
    assert not first.isActive()
    # Outlive the first countdown.
    deadline = asyncio.get_running_loop().time() + 0.6
    await until(lambda: asyncio.get_running_loop().time() > deadline)
    assert manager.is_open("camera.front") and manager.is_remote("camera.front")


async def test_timed_trigger_leaves_a_persistent_window_alone(manager):
    win = manager.open("camera.front", "Front")
    assert manager.open("camera.front", "Doorbell", duration=30, remote=True) is win
    assert not manager.has_auto_close("camera.front")
    # Still the tile's window, so removing the tile still closes it.
    assert not manager.is_remote("camera.front")
    assert win.windowTitle() == "Doorbell - Prism"


async def test_reopening_without_a_title_keeps_the_old_one(manager):
    win = manager.open("camera.front", "Front")
    manager.open("camera.front")
    assert win.windowTitle() == "Front - Prism"


async def test_remote_open_without_duration_makes_a_timed_window_persistent(manager):
    manager.open("camera.front", duration=30, remote=True)
    manager.open("camera.front", remote=True)
    assert not manager.has_auto_close("camera.front") and manager.is_remote("camera.front")


async def test_manual_open_cancels_auto_close_and_takes_ownership(manager):
    manager.open("camera.front", duration=30, remote=True)
    manager.open("camera.front", "Front")
    assert not manager.has_auto_close("camera.front") and not manager.is_remote("camera.front")


async def test_close_cancels_the_timer_so_a_reopen_stays_open(manager):
    manager.open("camera.front", duration=0.2, remote=True)
    timer = manager._auto_close_timers["camera.front"]
    manager.close("camera.front")
    assert not timer.isActive()
    assert not manager.has_auto_close("camera.front") and not manager.is_remote("camera.front")
    manager.open("camera.front")
    deadline = asyncio.get_running_loop().time() + 0.5
    await until(lambda: asyncio.get_running_loop().time() > deadline)
    assert manager.is_open("camera.front")


async def test_close_all_clears_timers_and_remote_state(manager):
    manager.open("camera.front", duration=30, remote=True)
    manager.open("camera.square", remote=True)
    timers = list(manager._auto_close_timers.values())
    manager.close_all()
    assert manager.open_entities() == []
    assert manager._auto_close_timers == {} and manager._remote_entities == set()
    assert not any(timer.isActive() for timer in timers)
