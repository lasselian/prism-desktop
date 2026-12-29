import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from PyQt6.QtCore import QCoreApplication, QEvent, QRect, QSize, Qt
from PyQt6.QtGui import QPlatformSurfaceEvent, QRegion
from PyQt6.QtWidgets import QApplication, QWidget

from ui.utils import wayland_blur as wb
from ui.utils.wayland_stage import WaylandStageWindow

ROOT = Path(__file__).resolve().parents[2]

# Taken at import, before tests/ui/conftest.py stubs the probe out.
REAL_PROBE = wb.probe_wayland_blur_support


@pytest.fixture
def real_probe(monkeypatch):
    monkeypatch.setattr(wb, "probe_wayland_blur_support", REAL_PROBE)
    wb.clear_probe_cache()
    yield
    wb.clear_probe_cache()


@pytest.fixture
def gnome(monkeypatch):
    monkeypatch.setattr(wb.sys, "platform", "linux")
    monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "GNOME")
    monkeypatch.setattr(wb, "probe_wayland_blur_support", lambda: True)


# -- region geometry -----------------------------------------------------------


@pytest.mark.parametrize("width, height", [(0, 10), (10, 0), (-5, 10), (10, -5)])
def test_strips_of_an_empty_rect(width, height):
    assert wb.rounded_rect_strips(0, 0, width, height, 4) == []


@pytest.mark.parametrize("radius", [0, -3])
def test_strips_without_radius_are_the_rect(radius):
    assert wb.rounded_rect_strips(3, 4, 50, 20, radius) == [(3, 4, 50, 20)]


def pixels(strips):
    covered = [(px, py) for x, y, w, h in strips for px in range(x, x + w) for py in range(y, y + h)]
    assert len(covered) == len(set(covered)), "strips overlap"
    return set(covered)


@pytest.mark.parametrize(
    "x, y, width, height, radius",
    [(10, 10, 408, 226, 12), (10, 2, 340, 92, 8), (0, 0, 24, 24, 12), (5, 7, 31, 15, 99), (0, 0, 1, 1, 5)],
)
def test_strips_stay_inside_the_rounded_corners(x, y, width, height, radius):
    covered = pixels(wb.rounded_rect_strips(x, y, width, height, radius))
    r = max(0, min(radius, width // 2, height // 2))

    def inside(px, py):
        cx, cy = px + 0.5, py + 0.5
        if not (x <= cx <= x + width and y <= cy <= y + height):
            return False
        dx = max(x + r - cx, cx - (x + width - r), 0)
        dy = max(y + r - cy, cy - (y + height - r), 0)
        return dx * dx + dy * dy <= r * r

    assert all(inside(px, py) for px, py in covered)
    # Nothing but the antialiased rim is left out.
    solid = {
        (px, py)
        for px in range(x, x + width)
        for py in range(y, y + height)
        if all(inside(px + ox, py + oy) for ox in (-1, 0, 1) for oy in (-1, 0, 1))
    }
    assert solid <= covered


def test_strips_are_symmetric_and_merged():
    strips = wb.rounded_rect_strips(0, 0, 100, 60, 12)
    covered = pixels(strips)
    assert covered == {(99 - px, py) for px, py in covered} == {(px, 59 - py) for px, py in covered}
    assert (0, 12, 100, 36) in strips
    assert (0, 0) not in covered and (50, 0) in covered and (0, 30) in covered
    assert len(strips) < 2 * 12 + 1


# -- detection -----------------------------------------------------------------


@pytest.mark.parametrize(
    "platform, session, desktop, expected",
    [
        ("linux", "wayland", "GNOME", True),
        ("linux", "wayland", "ubuntu:GNOME", True),
        ("linux", "wayland", "gnome", True),
        ("linux", "wayland", "KDE", False),
        ("linux", "wayland", "", False),
        ("linux", "x11", "GNOME", False),
        ("win32", "wayland", "GNOME", False),
    ],
)
def test_is_gnome_wayland_session(monkeypatch, platform, session, desktop, expected):
    monkeypatch.setattr(wb.sys, "platform", platform)
    monkeypatch.setenv("XDG_SESSION_TYPE", session)
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", desktop)
    assert wb.is_gnome_wayland_session() is expected


@pytest.mark.parametrize("platform", ["win32", "darwin"])
def test_glass_ui_is_always_offered_off_linux(monkeypatch, platform):
    monkeypatch.setattr(wb.sys, "platform", platform)
    assert wb.is_glass_ui_supported() is True
    assert wb.is_native_wayland_blur_active() is False


@pytest.mark.parametrize(
    "desktop, blur, expected", [("GNOME", True, True), ("GNOME", False, False), ("KDE", True, False)]
)
def test_glass_ui_on_linux_needs_a_blurring_gnome(gnome, monkeypatch, desktop, blur, expected):
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", desktop)
    monkeypatch.setattr(wb, "probe_wayland_blur_support", lambda: blur)
    assert wb.is_glass_ui_supported() is expected


@pytest.mark.parametrize(
    "qt_platform, expected", [("wayland", True), ("wayland-egl", True), ("xcb", False), ("offscreen", False)]
)
def test_native_blur_needs_qt_on_wayland(qapp, gnome, monkeypatch, qt_platform, expected):
    from PyQt6.QtGui import QGuiApplication

    monkeypatch.setattr(QGuiApplication, "platformName", staticmethod(lambda: qt_platform))
    assert wb.is_native_wayland_blur_active() is expected


@pytest.mark.parametrize(
    "env",
    [{"XDG_SESSION_TYPE": "x11", "WAYLAND_DISPLAY": "wayland-0"}, {"XDG_SESSION_TYPE": "wayland"}],
)
def test_probe_returns_false_without_connecting(real_probe, monkeypatch, env):
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(wb, "_wayland", lambda: pytest.fail("tried to connect"))
    assert wb.probe_wayland_blur_support() is False


def test_probe_survives_a_missing_library_and_is_cached(real_probe, monkeypatch):
    calls = []

    def missing():
        calls.append(1)
        raise OSError("libwayland-client.so.0: cannot open")

    monkeypatch.setattr(wb.sys, "platform", "linux")
    monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
    monkeypatch.setattr(wb, "_wayland", missing)
    assert wb.probe_wayland_blur_support() is False
    assert wb.probe_wayland_blur_support() is False
    assert calls == [1]
    wb.clear_probe_cache()
    wb.probe_wayland_blur_support()
    assert calls == [1, 1]


@pytest.mark.parametrize(
    "content, expected",
    [
        (json.dumps({"appearance": {"glass_ui": True}}), True),
        (json.dumps({"appearance": {"glass_ui": False}}), False),
        (json.dumps({"appearance": {}}), False),
        (json.dumps({}), False),
        (json.dumps({"appearance": None}), False),
        (json.dumps([1]), False),
        ("{broken", False),
        (None, False),
    ],
)
def test_should_use_native_wayland_follows_the_setting(gnome, tmp_path, content, expected):
    path = tmp_path / "config.json"
    if content is not None:
        path.write_text(content, encoding="utf-8")
    assert wb.should_use_native_wayland(path) is expected


def test_should_use_native_wayland_reads_the_app_config(gnome, monkeypatch, tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"appearance": {"glass_ui": True}}), encoding="utf-8")
    monkeypatch.setattr(wb.utils, "get_config_path", lambda filename="config.json": path)
    assert wb.should_use_native_wayland() is True


def test_should_use_native_wayland_needs_support(gnome, monkeypatch, tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"appearance": {"glass_ui": True}}), encoding="utf-8")
    monkeypatch.setattr(wb, "probe_wayland_blur_support", lambda: False)
    assert wb.should_use_native_wayland(path) is False


# -- backend selection in main.py ----------------------------------------------

BACKEND_DRIVER = """
import importlib.util, os, sys
from pathlib import Path
import core.utils
core.utils.get_config_path = lambda filename="config.json": Path(sys.argv[1]) / filename
from ui.utils import wayland_blur
wayland_blur.should_use_native_wayland = lambda: sys.argv[2] == "native"
spec = importlib.util.spec_from_file_location("prism_main_under_test", "main.py")
spec.loader.exec_module(importlib.util.module_from_spec(spec))
print("PLATFORM:" + os.environ.get("QT_QPA_PLATFORM", "<unset>"))
"""


@pytest.mark.parametrize(
    "session, preset, choice, expected",
    [
        ("wayland", None, "native", "wayland;xcb"),
        ("wayland", None, "xwayland", "xcb;wayland"),
        # A restart inherits the previous run's value, which must not stick.
        ("wayland", "xcb;wayland", "native", "wayland;xcb"),
        ("wayland", "wayland;xcb", "xwayland", "xcb;wayland"),
        ("wayland", "offscreen", "native", "offscreen"),
        ("x11", None, "native", "<unset>"),
    ],
)
def test_main_picks_the_qt_platform(tmp_path, session, preset, choice, expected):
    env = dict(os.environ, XDG_SESSION_TYPE=session, PYTHONDONTWRITEBYTECODE="1")
    env.pop("QT_QPA_PLATFORM", None)
    if preset:
        env["QT_QPA_PLATFORM"] = preset
    proc = subprocess.run(
        [sys.executable, "-c", BACKEND_DRIVER, str(tmp_path), choice],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert f"PLATFORM:{expected}" in proc.stdout.splitlines(), proc.stderr[-2000:]


# -- per-window handle ---------------------------------------------------------


class FakeSession:
    """Stands in for the Wayland connection and records every request."""

    def __init__(self):
        self.live = True
        self.surface = 0x100
        self.log = []
        self.effects = 0
        self.on_surface_destroyed = []

    def alive(self):
        return self.live

    def surface_of(self, window):
        return self.surface

    def watch_surface(self, window, on_destroyed):
        self.on_surface_destroyed.append(on_destroyed)
        return True

    def create_effect(self, surface):
        self.effects += 1
        self.log.append(("create", surface, self.effects))
        return self.effects

    def set_blur_region(self, effect, strips):
        self.log.append(("region", effect, None if strips is None else list(strips)))

    def destroy_effect(self, effect):
        self.log.append(("destroy", effect))

    def flush(self):
        pass

    def names(self):
        return [entry[0] for entry in self.log]


def region_of(widget):
    return lambda: (10, 10, widget.width() - 20, widget.height() - 20, 12)


@pytest.fixture
def blurred(qtbot):
    widget = QWidget()
    qtbot.addWidget(widget)
    widget.resize(300, 200)
    session = FakeSession()
    handle = wb.WaylandBlurHandle(session, widget, region_of(widget))
    handle.install()
    return widget, session, handle


def surface_event(widget, kind):
    event = QPlatformSurfaceEvent(getattr(QPlatformSurfaceEvent.SurfaceEventType, kind))
    QCoreApplication.sendEvent(widget, event)


def test_nothing_is_requested_before_the_widget_is_shown(blurred):
    widget, session, handle = blurred
    handle.sync()
    widget.winId()
    handle.sync()
    assert session.log == []


def test_showing_creates_one_effect_with_the_rounded_region(qtbot, blurred):
    widget, session, handle = blurred
    widget.show()
    qtbot.waitUntil(lambda: bool(session.log))
    handle.sync()
    handle.sync()
    assert session.names() == ["create", "region"]
    assert session.log[1][2] == wb.rounded_rect_strips(10, 10, 280, 180, 12)


def test_resizing_updates_the_region_on_the_same_effect(qtbot, blurred):
    widget, session, handle = blurred
    widget.show()
    qtbot.waitUntil(lambda: bool(session.log))
    widget.resize(400, 260)
    qtbot.waitUntil(lambda: len(session.log) == 3)
    assert session.names() == ["create", "region", "region"] and session.log[-1][1] == 1
    assert session.log[-1][2] == wb.rounded_rect_strips(10, 10, 380, 240, 12)


def test_disabling_removes_the_region_and_enabling_starts_over(qtbot, blurred):
    widget, session, handle = blurred
    widget.show()
    qtbot.waitUntil(lambda: bool(session.log))
    session.log.clear()
    handle.set_enabled(False)
    handle.set_enabled(False)
    assert session.log == [("region", 1, None), ("destroy", 1)]
    session.log.clear()
    handle.set_enabled(True)
    assert session.names() == ["create", "region"] and session.log[0][2] == 2


def test_hiding_drops_the_effect_and_showing_makes_a_new_one(qtbot, blurred):
    widget, session, handle = blurred
    widget.show()
    qtbot.waitUntil(lambda: bool(session.log))
    session.log.clear()
    widget.hide()
    handle.sync()
    qtbot.wait(20)
    assert session.log == [("destroy", 1)]
    widget.show()
    qtbot.waitUntil(lambda: "region" in session.names())
    assert session.names() == ["destroy", "create", "region"]


def test_effect_is_dropped_before_qt_destroys_the_surface(qtbot, blurred):
    widget, session, handle = blurred
    widget.show()
    qtbot.waitUntil(lambda: bool(session.log))
    session.log.clear()
    surface_event(widget, "SurfaceAboutToBeDestroyed")
    assert session.log == [("destroy", 1)]
    assert handle._effect_ptr is None and handle._surface_ptr is None
    session.surface = 0x200
    surface_event(widget, "SurfaceCreated")
    qtbot.waitUntil(lambda: "region" in session.names())
    assert session.log[1] == ("create", 0x200, 2)
    # The new platform window gets its destruction signal hooked up again.
    assert len(session.on_surface_destroyed) == 2


def test_real_window_recreation_never_reuses_an_effect(qtbot, blurred):
    widget, session, handle = blurred
    widget.show()
    qtbot.waitUntil(lambda: bool(session.log))
    session.log.clear()
    widget.windowHandle().destroy()
    assert session.log == [("destroy", 1)]
    widget.show()
    qtbot.waitUntil(lambda: "region" in session.names())
    assert session.names() == ["destroy", "create", "region"]


def test_surface_destroyed_signal_releases_the_effect(qtbot, blurred):
    widget, session, handle = blurred
    widget.show()
    qtbot.waitUntil(lambda: bool(session.log))
    session.log.clear()
    session.on_surface_destroyed[0]()
    assert session.log == [("destroy", 1)]


@pytest.mark.parametrize("enabled", [True, False])
def test_a_replaced_surface_is_never_given_the_old_effect(qtbot, blurred, enabled):
    widget, session, handle = blurred
    widget.show()
    qtbot.waitUntil(lambda: bool(session.log))
    session.log.clear()
    session.surface = 0x200
    handle.set_enabled(enabled)
    expected = [("destroy", 1)] + ([("create", 0x200, 2)] if enabled else [])
    assert [e for e in session.log if e[0] != "region"] == expected
    assert all(e[1] != 1 for e in session.log if e[0] == "region")


def test_dead_session_gets_no_requests(qtbot, blurred):
    widget, session, handle = blurred
    widget.show()
    qtbot.waitUntil(lambda: bool(session.log))
    session.log.clear()
    session.live = False
    handle.set_enabled(False)
    handle.release()
    assert session.log == [] and handle._effect_ptr is None


def test_session_errors_do_not_escape(qtbot, blurred):
    widget, session, handle = blurred

    def boom(*_):
        raise OSError("gone")

    session.create_effect = session.destroy_effect = boom
    widget.show()
    handle.sync()
    handle._effect_ptr = 9
    handle.release()
    assert handle._effect_ptr is None


def test_deleting_the_widget_releases_the_effect(qtbot):
    from PyQt6 import sip

    widget = QWidget()
    session = FakeSession()
    handle = wb.WaylandBlurHandle(session, widget, region_of(widget))
    handle.install()
    widget.show()
    qtbot.waitUntil(lambda: bool(session.log))
    session.log.clear()
    sip.delete(widget)
    handle.sync()
    assert session.log == [("destroy", 1)]


def test_attach_is_unavailable_without_native_wayland(host):
    assert wb.attach_wayland_blur(host, region_of(host)) is None


def test_attach_reuses_the_widgets_handle(host, monkeypatch):
    session = FakeSession()
    monkeypatch.setattr(wb, "is_native_wayland_blur_active", lambda: True)
    monkeypatch.setattr(wb, "_qt_session", lambda: session)
    first = wb.attach_wayland_blur(host, region_of(host))
    region = lambda: (0, 0, 5, 5, 0)  # noqa: E731
    second = wb.attach_wayland_blur(host, region, enabled=False)
    assert first is second and second.region_fn is region and second.enabled is False


def test_attach_without_a_session(host, monkeypatch):
    monkeypatch.setattr(wb, "is_native_wayland_blur_active", lambda: True)
    monkeypatch.setattr(wb, "_qt_session", lambda: None)
    assert wb.attach_wayland_blur(host, region_of(host)) is None


# -- live compositor -----------------------------------------------------------


@pytest.mark.linux
def test_live_probe_against_this_compositor(real_probe):
    if os.environ.get("XDG_SESSION_TYPE") != "wayland" or not os.environ.get("WAYLAND_DISPLAY"):
        pytest.skip("not in a Wayland session")
    if not wb.probe_wayland_blur_support():
        pytest.skip("this compositor offers no background blur")
    wb.clear_probe_cache()
    assert wb.probe_wayland_blur_support() is True


# -- stage window --------------------------------------------------------------


class StageChild(QWidget):
    def __init__(self):
        super().__init__()
        self._entity_states = {"light.kitchen": "on"}
        self.activations = 0
        self.stage_resizes = 0

    def on_stage_resized(self):
        self.stage_resizes += 1

    def changeEvent(self, event):
        if event.type() == QEvent.Type.ActivationChange:
            self.activations += 1
        super().changeEvent(event)


@pytest.fixture
def stage(qtbot, monkeypatch):
    session = FakeSession()
    monkeypatch.setattr(wb, "is_native_wayland_blur_active", lambda: True)
    monkeypatch.setattr(wb, "_qt_session", lambda: session)
    child = StageChild()
    window = WaylandStageWindow(child)
    qtbot.addWidget(window)
    child.setGeometry(20, 30, 200, 100)

    def region():
        geo = child.geometry()
        return geo.x(), geo.y(), geo.width(), geo.height(), 12

    wb.attach_wayland_blur(window, region)
    return window, child, session


def last_region(session):
    return next(entry[2] for entry in reversed(session.log) if entry[0] == "region")


def test_stage_hosts_the_child_in_a_see_through_window(stage):
    window, child, _ = stage
    assert child.parentWidget() is window and not child.isWindow()
    assert window.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    assert window.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    assert window.windowFlags() & Qt.WindowType.FramelessWindowHint


def test_stage_forwards_unknown_attributes_to_the_child(stage):
    window, child, _ = stage
    grandchild = QWidget(child)
    assert grandchild.window() is window
    assert grandchild.window()._entity_states is child._entity_states
    assert not hasattr(window, "nothing_has_this")
    with pytest.raises(AttributeError):
        _ = window.__nothing_has_this__


def test_stage_lookups_before_it_has_a_child_do_not_recurse():
    with pytest.raises(AttributeError):
        WaylandStageWindow.__new__(WaylandStageWindow).__getattr__("_dashboard")


def test_stage_takes_input_and_blurs_only_where_the_child_is(qtbot, stage):
    window, child, session = stage
    window.present()
    child.show()
    qtbot.waitUntil(lambda: "region" in session.names())
    assert window.mask() == QRegion(20, 30, 200, 100)
    child.move(40, 50)
    assert window.mask() == QRegion(40, 50, 200, 100)
    assert last_region(session) == wb.rounded_rect_strips(40, 50, 200, 100, 12)
    child.resize(250, 120)
    assert window.mask() == QRegion(40, 50, 250, 120)
    assert last_region(session) == wb.rounded_rect_strips(40, 50, 250, 120, 12)


def test_hiding_the_child_closes_the_stage_and_releases_the_blur(qtbot, stage):
    window, child, session = stage
    window.present()
    qtbot.waitUntil(lambda: "region" in session.names())
    session.log.clear()
    child.hide()
    assert not window.isVisible() and window.mask().isEmpty()
    assert session.names() == ["destroy"]
    window.present()
    child.show()
    qtbot.waitUntil(lambda: "region" in session.names())
    assert window.mask() == QRegion(child.geometry())


def test_hiding_only_the_stage_leaves_the_child_shown(stage):
    window, child, _ = stage
    window.present()
    window.hide()
    assert not child.isHidden() and window.mask() == QRegion(child.geometry())


def test_stage_presizes_to_the_screen_before_opening(stage, monkeypatch):
    window, _, _ = stage
    screen = QApplication.primaryScreen()
    sizes = []
    monkeypatch.setattr(window, "showMaximized", lambda: sizes.append(window.size()))
    window.present(screen)
    assert sizes == [screen.availableGeometry().size()]


def test_closed_stage_remembers_the_room_it_was_given(stage):
    window, _, _ = stage
    screen = QApplication.primaryScreen()
    assert window.bounds(screen) == screen.availableGeometry().size()
    window.present(screen)
    window.resize(700, 450)  # the compositor's answer, smaller than availableGeometry()
    assert window.bounds(screen) == QSize(700, 450)
    window.hide()
    assert window.bounds(screen) == QSize(700, 450)

    class OtherScreen:
        def name(self):
            return "elsewhere"

        def availableGeometry(self):
            return QRect(0, 0, 1000, 900)

    assert window.bounds(OtherScreen()) == QSize(1000, 900)


def test_open_stage_too_small_for_the_child_falls_back_to_the_screen(stage):
    window, _, _ = stage
    screen = QApplication.primaryScreen()
    window.present()
    window.resize(50, 50)
    assert window.bounds(screen) == screen.availableGeometry().size()


def test_stage_resize_is_reported_to_the_child(qtbot, stage):
    window, child, _ = stage
    window.present()
    before = child.stage_resizes
    window.resize(640, 400)
    qtbot.waitUntil(lambda: child.stage_resizes > before)


def test_stage_passes_activation_changes_on_once(stage):
    window, child, _ = stage
    window.present()
    child.activations = 0
    QCoreApplication.sendEvent(window, QEvent(QEvent.Type.ActivationChange))
    assert child.activations == 1
    child.hide()
    child.activations = 0
    QCoreApplication.sendEvent(window, QEvent(QEvent.Type.ActivationChange))
    assert child.activations == 0


def test_sync_attached_blur_without_a_handle(host):
    wb.sync_attached_blur(host)


def test_stage_goes_with_its_child(qtbot):
    from PyQt6 import sip

    # Not handed to qtbot, which would try to close the stage after it is gone.
    child = StageChild()
    window = WaylandStageWindow(child)
    window.present()
    sip.delete(child)
    # Events can still reach the stage before it is deleted in turn.
    QCoreApplication.sendEvent(window, QEvent(QEvent.Type.ActivationChange))
    window.sync_child_region()
    window.resize(500, 300)
    assert window.bounds() == window.size()
    qtbot.waitUntil(lambda: sip.isdeleted(window))


def test_clear_toplevel_app_id_noop_without_native_wayland(host):
    host.winId()
    assert wb.clear_wayland_toplevel_app_id(host) is False


def test_clear_toplevel_app_id_watches_role_once_and_clears_on_creation(host, monkeypatch):
    host.winId()
    callbacks = []
    clears = []

    class RoleSession:
        live = True

        def alive(self):
            return self.live

        def watch_surface_role(self, window, on_created):
            callbacks.append((window, on_created))
            return True

        def clear_toplevel_app_id(self, window):
            clears.append(window)
            return True

    session = RoleSession()
    monkeypatch.setattr(wb, "is_native_wayland_blur_active", lambda: True)
    monkeypatch.setattr(wb, "_qt_session", lambda: session)

    assert wb.clear_wayland_toplevel_app_id(host) is True
    assert wb.clear_wayland_toplevel_app_id(host) is True
    assert len(callbacks) == 1
    assert len(clears) == 2

    callbacks[0][1]()
    assert len(clears) == 3

    session.live = False
    callbacks[0][1]()
    assert len(clears) == 3


def test_stage_present_clears_app_id_before_maximizing(stage, monkeypatch):
    import ui.utils.wayland_stage as ws

    window, _, _ = stage
    order = []
    monkeypatch.setattr(
        ws, "clear_wayland_toplevel_app_id", lambda w: order.append(("clear", w.windowHandle() is not None))
    )
    monkeypatch.setattr(window, "showMaximized", lambda: order.append(("maximize", True)))
    window.present()
    assert order[-1] == ("maximize", True)
    assert order[:-1] and all(item == ("clear", True) for item in order[:-1])


def test_stage_fade_in_waits_for_map_then_shows_child_and_blur(qtbot, stage, monkeypatch):
    window, child, session = stage
    window.MAP_SETTLE_MS = 10
    monkeypatch.setattr("ui.motion.OPEN", 20)
    finished = []

    window.present_fade_in(blur_enabled=True, on_finished=lambda: finished.append(True))
    assert window.isVisible()
    assert window.is_showing()
    assert child.isHidden()
    assert not window._fade_pixmap
    assert session.log == []  # blur stays off while GNOME finishes its map sweep

    qtbot.waitUntil(lambda: bool(finished), timeout=1000)
    assert child.isVisible()
    assert window.is_showing()
    assert window._fade_pixmap is None
    assert "region" in session.names()


def test_stage_fade_out_disables_blur_before_hiding_stage(qtbot, stage, monkeypatch):
    window, child, session = stage
    window.MAP_SETTLE_MS = 10
    monkeypatch.setattr("ui.motion.OPEN", 20)
    monkeypatch.setattr("ui.motion.CHANGE", 20)
    window.HIDE_COMMIT_MS = 15

    done = []
    window.present_fade_in(blur_enabled=True, on_finished=lambda: done.append(True))
    qtbot.waitUntil(lambda: bool(done), timeout=1000)
    session.log.clear()

    window.fade_out_and_hide()
    assert not window.is_showing()
    assert child.isHidden()
    assert window.mask().isEmpty()

    qtbot.waitUntil(lambda: not window.isVisible(), timeout=1000)
    assert ("destroy", 1) in session.log or any(entry[0] == "destroy" for entry in session.log)


def test_stage_fade_in_can_interrupt_fade_out_without_remapping(qtbot, stage, monkeypatch):
    window, child, _ = stage
    window.MAP_SETTLE_MS = 10
    monkeypatch.setattr("ui.motion.OPEN", 20)
    monkeypatch.setattr("ui.motion.CHANGE", 120)
    window.HIDE_COMMIT_MS = 20

    opened = []
    window.present_fade_in(blur_enabled=True, on_finished=lambda: opened.append(1))
    qtbot.waitUntil(lambda: len(opened) == 1, timeout=1000)

    window.fade_out_and_hide()
    assert window._fade_phase == "fading_out"
    window.present_fade_in(blur_enabled=True, on_finished=lambda: opened.append(2))
    assert window._fade_phase == "fading_in"
    qtbot.waitUntil(lambda: len(opened) == 2, timeout=1000)
    assert child.isVisible()
