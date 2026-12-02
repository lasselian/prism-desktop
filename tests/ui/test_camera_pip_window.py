import pytest
from PyQt6.QtCore import QPoint, QPointF, QRect, Qt, QEvent
from PyQt6.QtGui import QColor, QEnterEvent, QGuiApplication, QImage
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from ui.widgets.camera_pip import WINDOW_ROLE, CameraPipWindow

L = Qt.MouseButton.LeftButton
NM = Qt.KeyboardModifier.NoModifier


def image(w, h):
    img = QImage(w, h, QImage.Format.Format_RGB32)
    img.fill(QColor("#336699"))
    return img


@pytest.fixture
def win(qtbot):
    w = CameraPipWindow("Front door")
    qtbot.addWidget(w)
    area = QGuiApplication.primaryScreen().availableGeometry()
    w.setGeometry(area.center().x() - 160, area.center().y() - 90, 320, 180)
    w.show()
    qtbot.waitExposed(w)
    return w


def area():
    return QGuiApplication.primaryScreen().availableGeometry()


def drag(w, local_from, delta):
    QTest.mousePress(w, L, NM, local_from)
    target = w.mapFromGlobal(w.mapToGlobal(local_from) + delta)
    QTest.mouseMove(w, target)
    QTest.mouseRelease(w, L, NM, w.mapFromGlobal(w.mapToGlobal(local_from) + delta))


def corner(geo: QRect, name):
    return {
        "tl": QPoint(geo.left(), geo.top()),
        "tr": QPoint(geo.right() + 1, geo.top()),
        "bl": QPoint(geo.left(), geo.bottom() + 1),
        "br": QPoint(geo.right() + 1, geo.bottom() + 1),
    }[name]


def test_window_flags_and_role(win):
    flags = win.windowFlags()
    for f in (
        Qt.WindowType.Tool,
        Qt.WindowType.FramelessWindowHint,
        Qt.WindowType.WindowStaysOnTopHint,
        Qt.WindowType.WindowDoesNotAcceptFocus,
    ):
        assert flags & f
    assert win.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    assert win.parent() is None
    assert win.windowRole() == WINDOW_ROLE


def test_move_keeps_size_and_commits(win, qtbot):
    start = win.geometry()
    with qtbot.waitSignal(win.geometry_committed):
        drag(win, win.rect().center(), QPoint(-60, -40))
    assert win.size() == start.size()
    assert win.pos() == start.topLeft() + QPoint(-60, -40)


def test_move_snaps_to_screen_edge(win):
    a = area()
    dx = (a.left() + 5) - win.geometry().left()
    drag(win, win.rect().center(), QPoint(dx, 0))
    assert win.geometry().left() == a.left()


@pytest.mark.parametrize(
    "name,delta,opposite",
    [
        ("br", QPoint(80, 30), "tl"),
        ("tl", QPoint(-50, -50), "br"),
        ("tr", QPoint(40, -10), "bl"),
        ("bl", QPoint(-20, 60), "tr"),
        ("br", QPoint(-400, -400), "tl"),
    ],
)
def test_corner_resize_keeps_aspect_and_opposite_corner(win, name, delta, opposite):
    before = corner(win.geometry(), opposite)
    local = {
        "tl": QPoint(3, 3),
        "tr": QPoint(win.width() - 3, win.GRIP - 2),
        "bl": QPoint(3, win.height() - 3),
        "br": QPoint(win.width() - 3, win.height() - 3),
    }[name]
    assert win._corner_at(local) == name
    drag(win, local, delta)
    g = win.geometry()
    assert abs(g.width() / g.height() - win.aspect) < 0.02
    assert corner(g, opposite) == before
    assert min(g.width(), g.height()) >= win.MIN_SHORT - 1


def test_new_aspect_refits_and_keeps_the_parked_corner(win):
    a = area()
    # Park it bottom-right.
    win.setGeometry(a.right() + 1 - 320 - 24, a.bottom() + 1 - 180 - 24, 320, 180)
    br = win.geometry().bottomRight()
    win.set_frame(image(400, 300))  # 4:3
    g = win.geometry()
    assert abs(win.aspect - 4 / 3) < 0.01
    assert g.width() == 320 and abs(g.height() - 240) <= 1
    assert g.bottomRight() == br


def test_portrait_camera_fits_on_screen(win):
    win.set_frame(image(300, 2000))
    g = win.geometry()
    assert a_contains(area(), g)
    assert abs(g.width() / g.height() - 300 / 2000) < 0.02


def a_contains(a: QRect, g: QRect) -> bool:
    return a.contains(g.topLeft()) and a.contains(g.bottomRight())


def test_same_aspect_frame_does_not_move_window(win):
    geo = win.geometry()
    win.set_frame(image(1920, 1080))
    assert win.geometry() == geo and win.has_frame()


def test_restore_and_save_round_trip(win):
    a = area()
    saved = {"x": a.left() + 30, "y": a.top() + 40, "w": 300}
    assert win.restore(saved)
    assert win.saved_geometry()["x"] == a.left() + 30
    assert win.saved_geometry()["w"] == 300


@pytest.mark.parametrize(
    "saved",
    [
        {"x": -50000, "y": -50000, "w": 300},
        {"x": "a", "y": 0, "w": 300},
        {"y": 0, "w": 300},
        {"x": 0, "y": 0, "w": 0},
    ],
)
def test_restore_refuses_bad_or_offscreen_positions(win, saved):
    assert not win.restore(saved)


def test_restore_clamps_a_window_hanging_off_the_edge(win):
    a = area()
    assert win.restore({"x": a.right() - 50, "y": a.top() + 10, "w": 300})
    assert win.geometry().right() <= a.right()


def test_default_place_is_bottom_right(win):
    win.place_default()
    a = area()
    g = win.geometry()
    assert g.right() + 1 == a.right() + 1 - win.MARGIN
    assert g.bottom() + 1 == a.bottom() + 1 - win.MARGIN


def test_close_button_emits_close_requested(win, qtbot):
    QApplication.sendEvent(win, QEnterEvent(QPointF(5, 5), QPointF(5, 5), QPointF(win.mapToGlobal(QPoint(5, 5)))))
    with qtbot.waitSignal(win.close_requested):
        QTest.mouseClick(win, L, NM, win._close_rect().center())


def test_hover_and_status_paint(win):
    QApplication.sendEvent(win, QEnterEvent(QPointF(50, 50), QPointF(50, 50), QPointF(win.mapToGlobal(QPoint(50, 50)))))
    win.set_status("Connecting…")
    assert not win.grab().isNull()
    win.set_frame(image(640, 360))
    win.set_status("Reconnecting")
    assert not win.grab().isNull()
    QApplication.sendEvent(win, QEvent(QEvent.Type.Leave))
    assert not win._hover


def test_wayland_drag_and_corner_resize_use_system_move_and_resize(win, monkeypatch):
    import ui.widgets.camera_pip as cp

    calls = []
    monkeypatch.setattr(cp, "_is_wayland", lambda: True)
    wh = win.windowHandle()
    monkeypatch.setattr(wh, "startSystemMove", lambda: calls.append(("move", None)) or True)
    monkeypatch.setattr(wh, "startSystemResize", lambda edges: calls.append(("resize", edges)) or True)

    QTest.mousePress(win, L, NM, win.rect().center())
    QTest.mousePress(win, L, NM, QPoint(win.width() - 3, win.height() - 3))

    assert calls == [
        ("move", None),
        ("resize", Qt.Edge.BottomEdge | Qt.Edge.RightEdge),
    ]


def test_wayland_resize_keeps_refitting_after_a_pause(win, monkeypatch):
    import ui.widgets.camera_pip as cp

    monkeypatch.setattr(cp, "_is_wayland", lambda: True)
    monkeypatch.setattr(win.windowHandle(), "startSystemResize", lambda edges: True)
    commits = []
    win.geometry_committed.connect(lambda: commits.append(win.size()))
    QTest.mousePress(win, L, NM, QPoint(win.width() - 3, win.height() - 3))

    win.resize(500, 200)  # the compositor's size, ignoring the aspect
    win._wayland_aspect_timer.timeout.emit()  # the user pauses mid-drag
    assert win._wayland_resizing and abs(win.width() / win.height() - win.aspect) < 0.02
    win.resize(620, 200)  # and keeps dragging
    assert win._wayland_aspect_timer.isActive()
    win._wayland_aspect_timer.timeout.emit()
    assert win.width() == 620 and abs(win.width() / win.height() - win.aspect) < 0.02
    assert commits[-1].width() == 620
    win._wayland_aspect_timer.timeout.emit()  # nothing changed: no second save
    assert len(commits) == 2
