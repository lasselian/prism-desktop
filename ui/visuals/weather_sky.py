"""The weather on a large weather tile, as a small picture."""

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QPainterPath, QPen, QPolygonF

from core.localization_manager import is_rtl

# Home Assistant's condition: what is in the sky, from back to front.
SKIES = {
    'sunny': 'sun',
    'clear-night': 'stars moon',
    'partlycloudy': 'sun cloud',
    'cloudy': 'far_cloud cloud',
    'fog': 'fog',
    'windy': 'wind',
    'windy-variant': 'cloud gust',
    'rainy': 'cloud rain',
    'pouring': 'far_cloud cloud rain',
    'snowy': 'cloud snow',
    'snowy-rainy': 'cloud sleet',
    'hail': 'cloud hail',
    'lightning': 'far_cloud bolt cloud',
    'lightning-rainy': 'side_rain bolt cloud',
}
# Softer than the sun tile's dot and the icons, because these areas are larger. Both show on dark and light tiles.
_YELLOW = QColor('#e6b83f')
_GREY = QColor('#909090')


def draw_sky(painter, rect: QRectF, condition: str, ink: QColor):
    """In the upper corner across from the text, which "-12°C" doesn't reach. Greys on the tile's own background,
    but for the sun and lightning: a tile that is all coloured is one that is on."""
    painter.save()
    painter.translate(rect.left() if is_rtl() else rect.right(), rect.top())
    unit = rect.height() / 118
    painter.scale(-unit if is_rtl() else unit, unit)
    painter.translate(-98, 1)
    for part in SKIES[condition].split():
        painter.save()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(ink)
        _PARTS[part](painter, ink)
        painter.restore()
    painter.restore()


def _faint(ink: QColor, alpha: float) -> QColor:
    color = QColor(ink)
    color.setAlphaF(alpha)
    return color


def _sun(painter, ink):
    painter.setBrush(_YELLOW)
    painter.drawEllipse(QPointF(73, 29), 15, 15)


def _moon(painter, ink):
    disc, shadow = QPainterPath(), QPainterPath()
    disc.addEllipse(QPointF(72, 30), 16, 16)
    shadow.addEllipse(QPointF(79, 25), 14, 14)
    painter.drawPath(disc.subtracted(shadow))


def _stars(painter, ink):
    painter.setBrush(_faint(ink, 0.6))
    for x, y, radius in ((38, 32, 1.2), (47, 12, 1.5), (91, 55, 1.3), (54, 53, 1.1)):
        painter.drawEllipse(QPointF(x, y), radius, radius)


def _draw_cloud(painter, x: float, y: float, width: float):
    path = QPainterPath()
    path.setFillRule(Qt.FillRule.WindingFill)
    path.addRoundedRect(QRectF(0, 0.34, 1, 0.28), 0.14, 0.14)
    for cx, cy, radius in ((0.27, 0.36, 0.17), (0.52, 0.27, 0.25), (0.78, 0.40, 0.16)):
        path.addEllipse(QPointF(cx, cy), radius, radius)
    painter.translate(x, y)
    painter.scale(width, width)
    painter.drawPath(path)


def _cloud(painter, ink):
    painter.setBrush(_GREY)
    _draw_cloud(painter, 36, 23, 54)


def _far_cloud(painter, ink):
    painter.setBrush(_faint(_GREY, 0.45))
    _draw_cloud(painter, 55, 12, 36)


def _rain(painter, ink, drops=((49, 62), (59, 66), (69, 62), (79, 66))):
    painter.setPen(QPen(_faint(ink, 0.7), 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    for x, y in drops:
        painter.drawLine(QPointF(x, y), QPointF(x - 3, y + 8))


def _snow(painter, ink, flakes=((44, 65), (54, 74), (64, 65), (74, 74), (84, 65)), radius=1.7):
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(_faint(ink, 0.8))
    for x, y in flakes:
        painter.drawEllipse(QPointF(x, y), radius, radius)


def _hail(painter, ink):
    _snow(painter, ink, ((49, 66), (59, 76), (69, 66), (79, 76)), 3)


def _sleet(painter, ink):
    _rain(painter, ink, ((49, 62), (69, 62)))
    _snow(painter, ink, ((57, 70), (77, 70)))


def _bolt(painter, ink):
    painter.setBrush(_YELLOW)
    points = ((63, 48), (54, 66), (62, 66), (57, 82), (73, 61), (64, 61), (70, 48))
    painter.drawPolygon(QPolygonF([QPointF(*point) for point in points]))


def _fog(painter, ink):
    for x, y, width, alpha in ((34, 18, 50, 0.5), (48, 29, 42, 0.9), (26, 40, 62, 0.7), (52, 51, 38, 0.45)):
        painter.setBrush(_faint(ink, alpha))
        painter.drawRoundedRect(QRectF(x, y, width, 5), 2.5, 2.5)


def _side_rain(painter, ink):
    _rain(painter, ink, ((47, 62), (83, 62)))


def _wind(painter, ink, lines=((36, 32, 70, 7), (28, 41, 82, 8), (42, 50, 64, 6))):
    painter.setPen(QPen(ink, 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    for x, y, end, radius in lines:
        path = QPainterPath(QPointF(x, y))
        path.lineTo(end, y)
        up = y < 50  # the lowest one curls down
        box = QRectF(end - radius, y - 2 * radius if up else y, 2 * radius, 2 * radius)
        path.arcTo(box, -90 if up else 90, 220 if up else -220)
        painter.drawPath(path)


def _gust(painter, ink):
    _wind(painter, ink, ((42, 65, 78, 6),))


_PARTS = {
    'sun': _sun,
    'moon': _moon,
    'stars': _stars,
    'cloud': _cloud,
    'far_cloud': _far_cloud,
    'rain': _rain,
    'side_rain': _side_rain,
    'snow': _snow,
    'sleet': _sleet,
    'hail': _hail,
    'bolt': _bolt,
    'fog': _fog,
    'wind': _wind,
    'gust': _gust,
}
