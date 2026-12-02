"""
Drag-to-move for the frameless dashboard.

Grab the window by the edges the user can't resize from: the right edge, and
the top or bottom edge opposite the resize one.

The move itself is handed to the OS (QWindow.startSystemMove) so it follows
the cursor across monitors with different scaling. When it ends, the window's
top-right corner is saved and reused on every show and on the next start.
Tray menu → "Reset window position" goes back to the tray-anchored behaviour.
It is an option, off by default: Settings > Appearance > "Movable window".

Lives in its own mixin so ui/dashboard.py only needs a few hooks. The pure
geometry (where the window goes, on which screen) is in ui/window_placement.py.
"""

import logging

from PyQt6.QtCore import QPoint, QTimer, Qt
from PyQt6.QtWidgets import QApplication

from ui import window_placement
from ui.constants import RESIZE_MARGIN

logger = logging.getLogger(__name__)

# The OS move loop doesn't always hand the mouse release back to Qt, so the
# end of a move is detected as "no movement for this long and button up".
MOVE_SETTLE_MS = 350
# How long focus loss is still ignored after a move ends (the OS may hand
# focus around while it lets go of the window).
FOCUS_GUARD_MS = 300


class WindowMoveMixin:
    """Mixed into Dashboard. Expects self.config, self.save_config_requested,
    self._uses_glass_capture() / self._glass_refresh_timer and the resize state fields."""

    def _init_window_move(self):
        self._user_moving = False
        self._manual_move_offset: QPoint | None = None
        self._move_start_pos: QPoint | None = None
        self._move_settle_timer = QTimer(self)
        self._move_settle_timer.setSingleShot(True)
        self._move_settle_timer.setInterval(MOVE_SETTLE_MS)
        self._move_settle_timer.timeout.connect(self._on_move_settled)
        # One reusable timer, so a new move cancels the previous move's
        # pending reset of _ignore_focus_loss.
        self._focus_guard_timer = QTimer(self)
        self._focus_guard_timer.setSingleShot(True)
        self._focus_guard_timer.setInterval(FOCUS_GUARD_MS)
        self._focus_guard_timer.timeout.connect(self._end_focus_guard)

    # ── State ────────────────────────────────────────────────────────────

    def window_move_available(self) -> bool:
        """True when the option is on in Settings, except on the native Wayland
        Glass UI stage, which places the dashboard itself inside a full-screen surface."""
        return window_placement.is_enabled(self.config) and getattr(self, '_wayland_stage', None) is None

    def _is_free_positioned(self) -> bool:
        """True once the user has dragged the window away from the tray."""
        return self.window_move_available() and window_placement.saved_anchor(self.config) is not None

    def _free_target_pos(self) -> QPoint | None:
        """Where the window belongs in free mode, clamped to a connected screen.
        None if not in free mode or the saved screen is gone (tray fallback)."""
        if not self.window_move_available():
            return None
        anchor = window_placement.saved_anchor(self.config)
        if anchor is None:
            return None
        screens = [s.availableGeometry() for s in QApplication.screens()]
        return window_placement.place(anchor, self.width(), self.height(), screens)

    def _clamp_free_position(self):
        """Keep a free-positioned window on screen after it changed size."""
        if self._user_moving or not self.isVisible():
            return
        pos = self._free_target_pos()
        if pos is not None and pos != self.pos():
            self._target_pos = pos
            self.move(pos)

    def reset_window_position(self):
        """Forget the dragged position and snap back next to the tray."""
        # The drawer may have to open on the other side after this.
        self.notice_center.set_held(True)
        if window_placement.clear_anchor(self.config):
            logger.info("Window position reset to the tray")
            self.save_config_requested.emit()
        self.refresh_tray_anchor(move_now=True)
        self.notice_center.set_held(False)

    # ── Grabbing ─────────────────────────────────────────────────────────

    def _in_move_zone(self, x: float, y: float) -> bool:
        """Edges that don't resize: right, plus top or bottom (whichever the
        resize handle isn't on)."""
        if not self.window_move_available():
            return False
        if x > self.width() - RESIZE_MARGIN:
            return True
        if self._is_top_anchored():
            return y < RESIZE_MARGIN
        return y > self.height() - RESIZE_MARGIN

    def _start_window_move(self, global_pos: QPoint):
        # Put any notice away first: the drawer must not resize the window mid-move,
        # and the saved corner must be that of the window without it.
        self.notice_center.set_held(True)
        if getattr(self, 'overlay_manager', None):
            self.overlay_manager.close_all_overlays()
        self._focus_guard_timer.stop()
        self._ignore_focus_loss = True
        self._user_moving = True
        self._move_start_pos = self.pos()
        self._glass_refresh_timer.stop()

        handle = self.windowHandle()
        if handle is not None and handle.startSystemMove():
            # In case the user clicks without moving at all.
            self._move_settle_timer.start()
            return
        # Platform without system move support: drag it ourselves.
        self._manual_move_offset = global_pos - self.pos()
        self.grabMouse()

    def _manual_move_to(self, global_pos: QPoint):
        if self._manual_move_offset is not None:
            self.move(global_pos - self._manual_move_offset)

    def _end_manual_move(self):
        if self._manual_move_offset is None:
            return False
        self._manual_move_offset = None
        self.releaseMouse()
        self._on_move_settled()
        return True

    # ── End of a move ────────────────────────────────────────────────────

    def moveEvent(self, event):
        super().moveEvent(event)
        if self._user_moving and self._manual_move_offset is None:
            self._move_settle_timer.start()

    def _on_move_settled(self):
        if self._manual_move_offset is not None:
            return
        if QApplication.mouseButtons() & Qt.MouseButton.LeftButton:
            # Still holding the window, just not moving it right now.
            self._move_settle_timer.start()
            return
        if not self._user_moving:
            return
        self._user_moving = False
        start_pos, self._move_start_pos = self._move_start_pos, None

        # A click on a move edge without dragging leaves the window where it
        # was: don't save it, or a tray-anchored window would turn free.
        if self.pos() != start_pos:
            window_placement.save_anchor(self.config, self.geometry())
            self._target_pos = self.pos()
            # Slightly off-screen drops get pulled back in, then saved where they land.
            self._clamp_free_position()
            window_placement.save_anchor(self.config, self.geometry())
            logger.info(f"Window moved; saved position {self.config['appearance'][window_placement.CONFIG_KEY]}")
            self.save_config_requested.emit()
        self.notice_center.set_held(False)

        if self._uses_glass_capture() and self.isVisible():
            self._refresh_glass_background()
            self._glass_refresh_timer.start()

        self.raise_()
        self.activateWindow()
        self._focus_guard_timer.start()

    def _end_focus_guard(self):
        if not self._user_moving:
            self._ignore_focus_loss = False
