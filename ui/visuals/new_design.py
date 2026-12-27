"""A few tiles of the new design, for the offer to try it. They are drawn here because Classic can't show real ones:
only one of the two designs is loaded."""

from PyQt6.QtCore import QEasingCurve, QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QLinearGradient, QPen, QPolygonF

from core.localization_manager import is_rtl
from core.utils import SYSTEM_FONT
from ui import motion
from ui.icons import get_icon, get_mdi_font
from ui.visuals.weather_sky import draw_sky

HEIGHT = 84
GAP = 8
_DAY = (0.35, 0.3, 0.32, 0.6, 0.45, 0.5, 0.95, 0.7, 0.62, 0.78)  # a sensor's last 24 hours
# (colour: None = grey, two = album art; icon: None = the weather, "" = the line; text)
_TILES = (
    (("#0078d4",), "lightbulb", "80%"),
    (None, None, "17°"),
    (("#a84b00",), "thermometer", "21.5°"),
    (None, "", "742 W"),
    (("#5b2a86", "#d5487a"), "music", ""),
    (("#0a6c8f",), "snowflake", "22°"),
)
_POP = QEasingCurve(QEasingCurve.Type.OutBack)


def draw_new_design(painter, rect: QRectF, phase: float, dark: bool):
    """As many tiles as fit in rect. From phase 0 to 1 they appear one by one, and then the weather moves."""
    count = max(3, min(len(_TILES), round(rect.width() / (HEIGHT + GAP))))
    width = (rect.width() - GAP * (count - 1)) / count
    for i, (colors, icon, text) in enumerate(_TILES[:count]):
        shown = min(1.0, max(0.0, (phase * motion.SKY - 130 * i) / 420))
        column = count - 1 - i if is_rtl() else i
        box = QRectF(rect.left() + column * (width + GAP), rect.top(), width, rect.height())
        painter.save()
        painter.setLayoutDirection(Qt.LayoutDirection.LeftToRight)  # or Hebrew and Arabic get "W 742"
        painter.setOpacity(shown)
        size = 0.7 + 0.3 * _POP.valueForProgress(shown)
        painter.translate(box.center())
        painter.scale(size, size)
        painter.translate(-box.center())
        _draw_tile(painter, box, colors, icon, text, phase, dark)
        painter.restore()


def _draw_tile(painter, box: QRectF, colors, icon, text: str, phase: float, dark: bool):
    ink = QColor("#ffffff" if dark or colors else "#1f1f1f")
    fill = QLinearGradient(box.topLeft(), box.bottomRight())
    for at, color in enumerate(colors or ("#3a3a3c" if dark else "#e6e6e8",)):
        fill.setColorAt(at, QColor(color))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(fill)
    painter.drawRoundedRect(box, 10, 10)

    inside = box.adjusted(10, 8, -10, -8)
    side = Qt.AlignmentFlag.AlignRight if is_rtl() else Qt.AlignmentFlag.AlignLeft
    if icon is None:
        draw_sky(painter, box, "partlycloudy", ink, phase)
    elif icon:
        font = QFont(get_mdi_font())
        font.setPixelSize(24)
        painter.setFont(font)
        painter.setPen(ink)
        painter.drawText(inside, side | Qt.AlignmentFlag.AlignTop, get_icon(icon))
    else:
        step, high = inside.width() / (len(_DAY) - 1), inside.height() * 0.5
        line = QPolygonF([QPointF(inside.left() + step * x, inside.top() + high * (1 - y)) for x, y in enumerate(_DAY)])
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor("#4aa3f0" if dark else "#0078d4"), 2, join=Qt.PenJoinStyle.RoundJoin))
        painter.drawPolyline(line)
    font = QFont(SYSTEM_FONT)
    font.setPixelSize(17)
    font.setWeight(QFont.Weight.DemiBold)
    painter.setFont(font)
    painter.setPen(ink)
    painter.drawText(inside, side | Qt.AlignmentFlag.AlignBottom, text)
