"""Regression tests for the Settings → BUTTON SHORTCUTS list.

Two bugs this locks down:

1. Deleting a shortcut called ``Dashboard.show_confirm_banner()``, which does
   not exist. The AttributeError was raised inside a Qt slot, so PyQt aborted
   the process — the delete button crashed the app.

2. Entering Settings widens the window to >= 6 columns. Opening the button
   editor from the shortcut list inherits that width, and Save/Cancel there
   returns to the grid without going through ``hide_settings()``, so the grid
   stayed stuck at the settings width.
"""

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication

from core.localization_manager import init_localization
from ui.constants import calculate_width
from ui.dashboard import Dashboard
from ui.theme_manager import ThemeManager

init_localization("en")
_app = QApplication.instance() or QApplication([])

# Dashboards are kept alive for the whole run: letting one be garbage collected
# tears down child QTimers that its own hideEvent still pokes at.
_KEEP_ALIVE = []

GRID_COLS = 4


def make_dashboard(buttons=None):
    config = {"appearance": {"rows": 2, "cols": GRID_COLS}, "buttons": buttons or []}
    dash = Dashboard(config, theme_manager=ThemeManager(), input_manager=None, version="test", rows=2, cols=GRID_COLS)
    _KEEP_ALIVE.append(dash)
    dash.set_ignore_focus_loss(True)  # it would hide 100 ms after the next one opens
    dash.show()
    _app.processEvents()
    dash._init_settings_widget(config, input_manager=None)
    _app.processEvents()
    return dash, config


def shortcut_button(row=0, col=0, **extra):
    cfg = {"row": row, "col": col, "page": 0, "custom_shortcut": {"enabled": True, "value": "Ctrl+Alt+K"}}
    cfg.update(extra)
    return cfg


class DeleteShortcutTests(unittest.TestCase):
    """The delete button must ask first (and not raise an AttributeError)."""

    def _open_delete_confirm(self, btn):
        dash, config = make_dashboard([btn])
        self.addCleanup(dash.hide)  # or it catches the mouse in a later test
        dash.show_settings()
        _app.processEvents()
        dash.settings_widget._on_delete_shortcut(btn)
        _app.processEvents()
        notice = dash.notice_center.current
        self.assertIsNotNone(notice, "delete raised no question")
        self.assertTrue(notice.is_confirm)
        self.assertTrue(notice.destructive)
        return dash, config, dash.notice_center.pill

    def test_confirm_clears_the_shortcut(self):
        btn = shortcut_button(label="Kitchen light")
        dash, config, pill = self._open_delete_confirm(btn)
        pill.confirm_button.click()
        _app.processEvents()
        self.assertEqual(config["buttons"][0]["custom_shortcut"], {"enabled": False, "value": ""})
        self.assertIsNone(dash.notice_center.current, "question outlived the answer")

    def test_reject_keeps_the_shortcut(self):
        btn = shortcut_button(label="Kitchen light")
        dash, config, pill = self._open_delete_confirm(btn)
        pill.cancel_button.click()
        _app.processEvents()
        self.assertTrue(config["buttons"][0]["custom_shortcut"]["enabled"])

    def test_message_names_the_button(self):
        _, _, pill = self._open_delete_confirm(shortcut_button(label="Kitchen light"))
        self.assertIn("Kitchen light", pill.label.text())

    def test_message_falls_back_to_entity_id(self):
        btn = shortcut_button(col=1, entity_id="light.kitchen")
        _, _, pill = self._open_delete_confirm(btn)
        self.assertIn("light.kitchen", pill.label.text())

    def test_unnamed_button_gets_generic_message(self):
        _, _, pill = self._open_delete_confirm(shortcut_button(col=2))
        text = pill.label.text()
        self.assertTrue(text and not text.startswith("notifications."), f"untranslated or empty message: {text!r}")


class GridWidthRestoreTests(unittest.TestCase):
    """Every path back to the grid restores the grid's own width."""

    def setUp(self):
        self.grid_width = calculate_width(GRID_COLS)
        self.dash, _ = make_dashboard([shortcut_button(label="Kitchen light")])
        self.addCleanup(self.dash.hide)

    def _to_settings(self):
        self.dash.show_settings()
        _app.processEvents()
        self.assertGreater(self.dash._fixed_width, self.grid_width, "settings did not widen the window; test is moot")

    def test_cancel_from_editor_opened_via_settings(self):
        self._to_settings()
        self.dash.show_edit_button(0, {}, [])
        _app.processEvents()
        self.dash._on_edit_cancelled()
        _app.processEvents()
        self.assertEqual(self.dash._current_view, "grid")
        self.assertEqual(self.dash._fixed_width, self.grid_width)

    def test_save_from_editor_opened_via_settings(self):
        self._to_settings()
        self.dash.show_edit_button(0, {}, [])
        _app.processEvents()
        self.dash._on_edit_saved({})
        _app.processEvents()
        self.assertEqual(self.dash._fixed_width, self.grid_width)

    def test_settings_back_button_still_restores_width(self):
        self._to_settings()
        self.dash.hide_settings()
        _app.processEvents()
        self.assertEqual(self.dash._fixed_width, self.grid_width)

    def test_editor_opened_from_grid_keeps_grid_width(self):
        self.dash.show_edit_button(0, {}, [])
        _app.processEvents()
        self.assertEqual(self.dash._fixed_width, self.grid_width)
        self.dash._on_edit_cancelled()
        _app.processEvents()
        self.assertEqual(self.dash._fixed_width, self.grid_width)

    def test_returning_to_grid_clears_the_settings_height_lock(self):
        self._to_settings()
        self.dash.show_edit_button(0, {}, [])
        _app.processEvents()
        self.dash._on_edit_cancelled()
        _app.processEvents()
        self.assertIsNone(self.dash._settings_locked_height)


if __name__ == "__main__":
    unittest.main()
