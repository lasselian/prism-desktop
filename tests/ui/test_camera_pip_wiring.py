"""Tile menu and camera overlay -> Dashboard.camera_pip_requested."""

import pytest
from PyQt6.QtCore import QPoint, QRect
from PyQt6.QtWidgets import QMenu

from core.localization_manager import t
from ui.dashboard import Dashboard
from ui.theme_manager import ThemeManager
from ui.widgets import overlays as ov

CFGS = [
    {'type': 'camera', 'entity_id': 'camera.front', 'label': 'Front', 'row': 0, 'col': 0},
    {'type': 'camera', 'entity_id': 'image.snap', 'label': 'Snap', 'row': 0, 'col': 1},
    {
        'type': '3d_printer',
        'entity_id': 'sensor.p',
        'printer_camera_entity': 'camera.printer',
        'label': 'Printer',
        'row': 1,
        'col': 0,
    },
    {'type': 'switch', 'entity_id': 'light.a', 'label': 'A', 'row': 1, 'col': 1},
]


@pytest.fixture(autouse=True)
def fast_overlays(monkeypatch):
    for name in ('MORPH_OPEN_DURATION', 'MORPH_CLOSE_DURATION', 'CONTENT_FADE_DURATION'):
        monkeypatch.setattr(ov, name, 20)


@pytest.fixture
def dash(qtbot):
    d = Dashboard({'appearance': {}}, ThemeManager(), None, "1.0", rows=2, cols=4)
    qtbot.addWidget(d)
    import copy

    d.set_buttons(copy.deepcopy(CFGS), {'pages': 1})
    d.show()
    return d


@pytest.fixture
def requests(dash):
    calls = []
    dash.camera_pip_requested.connect(lambda e, title: calls.append((e, title)))
    return calls


def button_for(dash, entity):
    return next(b for b in dash.buttons if (b.config or {}).get('entity_id') == entity)


@pytest.fixture
def menu_spy(monkeypatch):
    """Replace QMenu.exec: record the item texts, trigger one by text."""
    seen = {"texts": [], "pick": None}

    def fake_exec(self, *args, **kwargs):
        seen["texts"] = [a.text() for a in self.actions()]
        for a in self.actions():
            if a.text() == seen["pick"]:
                a.trigger()
        return None

    monkeypatch.setattr(QMenu, "exec", fake_exec)
    return seen


@pytest.mark.parametrize(
    "entity,expected",
    [
        ('camera.front', ('camera.front', 'Front')),
        ('sensor.p', ('camera.printer', 'Printer')),
    ],
)
def test_tile_menu_opens_pip(dash, requests, menu_spy, entity, expected):
    menu_spy["pick"] = t("context_menu.picture_in_picture")
    button_for(dash, entity).show_context_menu(QPoint(5, 5))
    assert requests == [expected]


@pytest.mark.parametrize("entity", ['image.snap', 'light.a'])
def test_tile_menu_has_no_pip_without_a_camera(dash, requests, menu_spy, entity):
    button_for(dash, entity).show_context_menu(QPoint(5, 5))
    assert t("context_menu.picture_in_picture") not in menu_spy["texts"]
    assert t("context_menu.edit") in menu_spy["texts"]
    assert requests == []


def test_overlay_button_opens_pip_and_closes_overlay(dash, requests, qtbot):
    btn = button_for(dash, 'camera.front')
    rect = QRect(btn.mapToGlobal(QPoint(0, 0)), btn.size())
    om = dash.overlay_manager
    om.start_camera(btn.slot, rect, btn.config)
    qtbot.waitUntil(lambda: om.camera_overlay.isVisible())
    assert om.camera_overlay._pip_available
    om.camera_overlay.pip_requested.emit()
    assert requests == [('camera.front', 'Front')]
    assert om.camera_overlay._is_closing
    # A second press while it closes does nothing.
    om.camera_overlay.pip_requested.emit()
    assert len(requests) == 1


def test_overlay_for_image_entity_has_no_pip_button(dash, qtbot):
    btn = button_for(dash, 'image.snap')
    rect = QRect(btn.mapToGlobal(QPoint(0, 0)), btn.size())
    dash.overlay_manager.start_camera(btn.slot, rect, btn.config)
    qtbot.waitUntil(lambda: dash.overlay_manager.camera_overlay.isVisible())
    assert not dash.overlay_manager.camera_overlay._pip_available


def test_quick_search_camera_opens_a_pip_no_tile_owns(dash):
    tile, detached = [], []
    dash.camera_pip_requested.connect(lambda e, title: tile.append(e))
    dash.detached_camera_pip_requested.connect(lambda e, title: detached.append((e, title)))
    dash.quick_search.camera_requested.emit('camera.garage', 'Garage')
    assert detached == [('camera.garage', 'Garage')] and tile == []
