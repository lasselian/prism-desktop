"""Moving the dashboard: what a drag saves, and what it holds back meanwhile."""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QPoint  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

from ui import window_placement  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def dashboard(app):
    from ui.dashboard import Dashboard

    dash = Dashboard({"appearance": {"tray_position": "bottom", window_placement.ENABLED_KEY: True}})
    dash.show()
    QTest.qWait(700)
    dash.refresh_tray_anchor(move_now=True)
    dash.notice_center.dashboard_shown()
    yield dash
    dash.hide()
    app.removeEventFilter(dash)
    dash.deleteLater()


@pytest.fixture
def manual_move(dashboard, monkeypatch):
    """Use the fallback path: an OS move loop can't be driven from a test."""
    monkeypatch.setattr(dashboard, "windowHandle", lambda: None)
    monkeypatch.setattr(dashboard, "grabMouse", lambda: None)
    monkeypatch.setattr(dashboard, "releaseMouse", lambda: None)

    def move(to):
        grab = dashboard.geometry().bottomRight()
        dashboard._start_window_move(grab)
        dashboard._manual_move_to(grab + to - dashboard.pos())
        assert dashboard._end_manual_move()
        assert not dashboard._user_moving

    return move


def test_drag_saves_the_top_right_corner(dashboard, manual_move):
    manual_move(QPoint(60, 20))
    assert dashboard.pos() == QPoint(60, 20)
    assert window_placement.saved_anchor(dashboard.config) == QPoint(60 + dashboard.width(), 20)


def test_click_without_drag_keeps_the_window_on_the_tray(dashboard, manual_move):
    manual_move(dashboard.pos())
    assert window_placement.saved_anchor(dashboard.config) is None
    assert not dashboard._is_free_positioned()


def test_notices_are_held_while_dragging(dashboard, monkeypatch):
    monkeypatch.setattr(dashboard, "windowHandle", lambda: None)
    monkeypatch.setattr(dashboard, "grabMouse", lambda: None)
    monkeypatch.setattr(dashboard, "releaseMouse", lambda: None)
    dashboard._start_window_move(dashboard.geometry().bottomRight())
    assert dashboard.notice_center._held
    dashboard._end_manual_move()
    assert not dashboard.notice_center._held


def test_a_new_drag_keeps_ignoring_focus_loss(dashboard, manual_move, monkeypatch):
    manual_move(QPoint(60, 20))
    assert dashboard._ignore_focus_loss
    monkeypatch.setattr(dashboard, "grabMouse", lambda: None)
    dashboard._start_window_move(dashboard.geometry().bottomRight())
    QTest.qWait(400)  # longer than the previous move's focus guard
    assert dashboard._ignore_focus_loss
    dashboard._end_manual_move()
