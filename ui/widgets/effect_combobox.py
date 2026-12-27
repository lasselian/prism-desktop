"""
The drop-down list of Settings and the tile editor, and one that shows the animated border effects.
"""

from PyQt6.QtWidgets import QComboBox
from PyQt6.QtCore import Qt, pyqtProperty, QPropertyAnimation, QEasingCurve, QRect, QRectF
from PyQt6.QtGui import QPainter, QPalette
from ui import motion
from ui.icons import get_icon, get_mdi_font
from ui.visuals.dashboard_effects import BORDER_EFFECTS, draw_border


class ComboBox(QComboBox):
    """Draws its own arrow: styled, Qt draws none, and unstyled it puts a grey strip behind it."""

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        group = QPalette.ColorGroup.Active if self.isEnabled() else QPalette.ColorGroup.Disabled
        painter.setPen(self.palette().color(group, QPalette.ColorRole.Text))
        painter.setFont(get_mdi_font(18))
        x = 5 if self.layoutDirection() == Qt.LayoutDirection.RightToLeft else self.width() - 5 - 20
        painter.drawText(QRect(x, 0, 20, self.height()), Qt.AlignmentFlag.AlignCenter, get_icon('chevron-down'))


class EffectComboBox(ComboBox):
    """Plays the chosen effect once, as it will be on a tile."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._effect = "None"
        self._border_progress = 0.0
        self.anim = QPropertyAnimation(self, b"border_progress")
        self.anim.setDuration(motion.GLOW)
        self.anim.setEasingCurve(QEasingCurve.Type.InOutQuad)
        self.anim.setStartValue(0.0)
        self.anim.setEndValue(1.0)

    def get_border_progress(self):
        return self._border_progress

    def set_border_progress(self, val):
        self._border_progress = val
        self.update()  # Trigger repaint

    border_progress = pyqtProperty(float, get_border_progress, set_border_progress)

    def set_effect(self, effect_name: str, animate: bool = True):
        """Set the active border effect."""
        self._effect = effect_name
        self.anim.stop()
        if animate and effect_name in BORDER_EFFECTS:
            self.anim.start()
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.anim.state() != QPropertyAnimation.State.Running:
            return
        painter = QPainter(self)
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        light = self.palette().color(QPalette.ColorRole.Text).lightness() < 128  # dark text
        draw_border(painter, self._effect, rect, self._border_progress, radius=9, light=light)
