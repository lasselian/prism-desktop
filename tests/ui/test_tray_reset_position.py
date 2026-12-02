"""The tray menu's "Reset window position" entry follows the movable window option."""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication  # noqa: E402

from core.localization_manager import t  # noqa: E402
from ui.tray_manager import TrayManager  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def tray(app):
    manager = TrayManager(on_left_click=lambda: None, on_quit=lambda: None)
    manager.start()
    yield manager
    manager.stop()


def texts(manager):
    return [action.text() for action in manager._menu.actions()]


def test_menu_has_no_reset_entry_by_default(tray):
    assert t("tray.reset_position") not in texts(tray)
    assert len(tray._menu.actions()) == 3  # show, separator, quit


def test_reset_entry_comes_and_goes_with_the_option(tray):
    tray.set_reset_position_visible(True)
    assert texts(tray)[1] == t("tray.reset_position")
    tray.set_reset_position_visible(False)
    assert t("tray.reset_position") not in texts(tray)


def test_reset_entry_emits_its_signal(tray):
    fired = []
    tray.signals.reset_position_clicked.connect(lambda: fired.append(True))
    tray.set_reset_position_visible(True)
    tray._menu.actions()[1].trigger()
    assert fired == [True]
