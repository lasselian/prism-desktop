import pytest
from PyQt6.QtCore import QCoreApplication, QEvent, Qt
from PyQt6.QtWidgets import QWidget

from ui.utils import kwin_blur as kb
from ui.utils import wayland_blur as wb


class FakeXcb:
    def __init__(self):
        self.calls = []

    def set_blur_region(self, wid, strips):
        self.calls.append(("set", wid, list(strips)))

    def clear_blur_region(self, wid):
        self.calls.append(("clear", wid))

    def flush(self):
        self.calls.append(("flush",))

    def writes(self):
        return [c for c in self.calls if c[0] != "flush"]


@pytest.fixture
def host(qapp):
    w = QWidget()
    w.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool)
    w.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    w.resize(300, 200)
    yield w
    w.close()
    w.deleteLater()


@pytest.fixture
def kwin(monkeypatch):
    fake = FakeXcb()
    monkeypatch.setattr(kb, "is_kwin_blur_available", lambda: True)
    monkeypatch.setattr(kb, "_xcb", lambda: fake)
    return fake


def test_device_strips_scale_to_device_pixels():
    assert kb.device_strips((10, 10, 100, 50, 0), 1.0) == [(10, 10, 100, 50)]
    assert kb.device_strips((10, 10, 100, 50, 0), 1.5) == [(15, 15, 150, 75)]
    assert kb.device_strips((1, 1, 3, 3, 0), 1.25) == [(1, 1, 4, 4)]  # floor origin, ceil size
    assert kb.device_strips((0, 0, 100, 60, 12), 2.0) == wb.rounded_rect_strips(0, 0, 200, 120, 24)


@pytest.mark.parametrize("platform", ["win32", "darwin"])
def test_not_available_off_linux(monkeypatch, platform):
    monkeypatch.setattr(kb.sys, "platform", platform)
    assert kb.is_kwin_blur_available() is False


def test_not_available_off_xcb(qapp, monkeypatch):
    monkeypatch.setattr(kb.sys, "platform", "linux")
    monkeypatch.setattr(kb, "_probe", lambda: True)
    assert qapp.platformName() != "xcb"
    assert kb.is_kwin_blur_available() is False


def test_attach_without_kwin(host):
    assert kb.attach_kwin_blur(host, lambda: (0, 0, 10, 10, 0)) is None


def test_handle_writes_updates_and_clears(host, kwin):
    region = [10, 10, 280, 180, 0]
    handle = kb.attach_kwin_blur(host, lambda: tuple(region))
    host.show()
    QCoreApplication.processEvents()
    handle.sync()
    wid = int(host.windowHandle().winId())
    ratio = host.windowHandle().devicePixelRatio()
    assert kwin.writes() == [("set", wid, kb.device_strips(tuple(region), ratio))]

    handle.sync()  # unchanged: nothing sent
    assert len(kwin.writes()) == 1

    region[2] = 100
    handle.sync()
    assert kwin.writes()[-1] == ("set", wid, kb.device_strips(tuple(region), ratio))

    handle.set_enabled(False)
    assert kwin.writes()[-1] == ("clear", wid)
    handle.set_enabled(False)
    assert kwin.writes()[-1] == ("clear", wid) and len(kwin.writes()) == 3

    assert kb.attach_kwin_blur(host, lambda: tuple(region), enabled=True) is handle
    assert kwin.writes()[-1][0] == "set"


def test_empty_region_deletes_instead_of_blurring_the_whole_window(host, kwin):
    region = [0, 0, 50, 50, 0]
    handle = kb.attach_kwin_blur(host, lambda: tuple(region))
    host.show()
    handle.sync()
    region[2] = 0
    handle.sync()
    assert kwin.writes()[-1][0] == "clear"
    assert not any(c[0] == "set" and not c[2] for c in kwin.writes())


def test_disabled_before_show_never_writes(host, kwin):
    handle = kb.attach_kwin_blur(host, lambda: (0, 0, 50, 50, 0), enabled=False)
    host.show()
    handle.sync()
    assert kwin.calls == []


def test_update_request_syncs(host, kwin):
    region = [0, 0, 50, 50, 0]
    handle = kb.attach_kwin_blur(host, lambda: tuple(region))
    host.show()
    handle.sync()
    region[2] = 40
    QCoreApplication.sendEvent(host.windowHandle(), QEvent(QEvent.Type.UpdateRequest))
    assert kwin.writes()[-1][2][0][2] == 40


def test_glass_ui_offered_on_kwin(monkeypatch):
    monkeypatch.setattr(wb.sys, "platform", "linux")
    monkeypatch.setattr(wb, "is_gnome_glass_supported", lambda: False)
    monkeypatch.setattr(kb, "is_kwin_blur_available", lambda: True)
    assert wb.is_glass_ui_supported() is True
    assert wb.is_compositor_blur_active() is True
    monkeypatch.setattr(kb, "is_kwin_blur_available", lambda: False)
    assert wb.is_glass_ui_supported() is False
    assert wb.is_compositor_blur_active() is False


def test_kwin_never_switches_qt_to_native_wayland(monkeypatch, tmp_path):
    path = tmp_path / "config.json"
    path.write_text('{"appearance": {"glass_ui": true}}')
    monkeypatch.setattr(wb.sys, "platform", "linux")
    monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "KDE")
    monkeypatch.setattr(wb, "probe_wayland_blur_support", lambda: True)  # KWin offers ext-background-effect too
    assert wb.should_use_native_wayland(path) is False
