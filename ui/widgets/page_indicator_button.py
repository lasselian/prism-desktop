from PyQt6.QtCore import QEasingCurve, QPointF, QPropertyAnimation, Qt, pyqtProperty, pyqtSignal
from PyQt6.QtGui import QPainter

from ui import motion
from ui.constants import FOOTER_HEIGHT, PAGE_INDICATOR_WIDTH
from ui.widgets.footer_button import FooterButton


class PageIndicatorButton(FooterButton):
    """Footer button showing page indicator dots. Scroll or click to change page."""

    page_scrolled = pyqtSignal(int)  # delta: +1 / -1
    page_jumped = pyqtSignal(int)  # absolute page index from click

    # Dot appearance
    ACTIVE_DIAMETER = 8
    INACTIVE_DIAMETER = 6
    DOT_SPACING = 14  # center-to-center
    ACTIVE_OPACITY = 255
    INACTIVE_OPACITY = 90  # ~35%

    def __init__(self, page_count: int = 3, current_page: int = 0, parent=None):
        super().__init__(parent)
        self._page_count = page_count
        self._current_page = current_page
        self._dot_offset = 0.0

        self.setFixedSize(PAGE_INDICATOR_WIDTH, FOOTER_HEIGHT)
        self.setText("")
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        # The new page's dot drops into place
        self._settle_anim = QPropertyAnimation(self, b"dot_offset", self)
        self._settle_anim.setDuration(motion.CHANGE)
        self._settle_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._settle_anim.setStartValue(-3.5)
        self._settle_anim.setEndValue(0.0)

    # ── Dot property ─────────────────────────────────────────────────

    def get_dot_offset(self) -> float:
        return self._dot_offset

    def set_dot_offset(self, val: float) -> None:
        self._dot_offset = val
        self.update()

    dot_offset = pyqtProperty(float, get_dot_offset, set_dot_offset)

    # ── Public API ───────────────────────────────────────────────────

    def set_page(self, index: int) -> None:
        self._current_page = index
        self._settle_anim.stop()
        self._settle_anim.start()

    def set_page_count(self, n: int) -> None:
        self._page_count = n
        self.update()

    # ── Painting ─────────────────────────────────────────────────────

    def paintEvent(self, event):
        super().paintEvent(event)  # the button itself, like its neighbours
        if self._page_count < 1:
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        color = self.palette().buttonText().color()

        start_x = (self.width() - (self._page_count - 1) * self.DOT_SPACING) / 2
        for i in range(self._page_count):
            is_active = i == self._current_page
            radius = (self.ACTIVE_DIAMETER if is_active else self.INACTIVE_DIAMETER) / 2
            color.setAlpha(self.ACTIVE_OPACITY if is_active else self.INACTIVE_OPACITY)
            painter.setBrush(color)
            y = self.height() / 2 + (self._dot_offset if is_active else 0.0)
            painter.drawEllipse(QPointF(start_x + i * self.DOT_SPACING, y), radius, radius)
        painter.end()

    # ── Hit testing ──────────────────────────────────────────────────

    def _dot_index_at(self, x: float) -> int:
        """Return the dot index at position x, or -1 if none."""
        if self._page_count < 1:
            return -1
        total_span = (self._page_count - 1) * self.DOT_SPACING
        start_x = (self.width() - total_span) / 2
        hit_radius = self.DOT_SPACING / 2
        for i in range(self._page_count):
            cx = start_x + i * self.DOT_SPACING
            if abs(x - cx) <= hit_radius:
                return i
        return -1

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            idx = self._dot_index_at(event.position().x())
            if idx >= 0 and idx != self._current_page:
                self.page_jumped.emit(idx)
                event.accept()
                return
        super().mousePressEvent(event)

    def wheelEvent(self, event):
        delta = event.angleDelta().y()
        if delta > 0:
            self.page_scrolled.emit(-1)
        elif delta < 0:
            self.page_scrolled.emit(1)
        event.accept()

    def keyPressEvent(self, event):
        step = {Qt.Key.Key_Left: -1, Qt.Key.Key_Right: 1}.get(event.key())
        if step:
            self.page_scrolled.emit(step)
        else:
            super().keyPressEvent(event)
