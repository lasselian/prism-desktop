"""The sky on a large weather tile: a small picture of the weather."""

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QLinearGradient, QPainterPath, QPen, QPolygonF, QRadialGradient

from core.localization_manager import is_rtl

# Home Assistant's condition: (colour at the top, at the bottom, what is in the sky from back to front).
# White text stands on the lower half, so that is the darker one. Muted, so that tiles that are on stand out more.
SKIES = {
    'sunny': ('#3a6e9f', '#224e7c', 'sun'),
    'clear-night': ('#313b63', '#1e2236', 'stars moon'),
    'partlycloudy': ('#406a90', '#2a4d72', 'sun cloud'),
    'cloudy': ('#586574', '#3d4856', 'far_cloud cloud'),
    'fog': ('#5e666d', '#424951', 'fog'),
    'windy': ('#466a7c', '#2e5062', 'wind'),
    'windy-variant': ('#4b6270', '#334856', 'far_cloud wind'),
    'rainy': ('#4a5b6b', '#2f3d4b', 'cloud rain'),
    'pouring': ('#404f5d', '#293542', 'far_cloud cloud rain'),
    'snowy': ('#5f7184', '#3e5266', 'cloud snow'),
    'snowy-rainy': ('#536575', '#374858', 'cloud sleet'),
    'hail': ('#4a5b6b', '#2f3d4b', 'cloud snow'),
    'lightning': ('#474661', '#2b2b3c', 'far_cloud bolt cloud'),
    'lightning-rainy': ('#40415a', '#292a3a', 'rain bolt cloud'),
}


def draw_sky(painter, rect: QRectF, condition: str):
    """The scene is in the upper corner across from the text, which "-12°C" doesn't reach; only the sky is wider."""
    top, bottom, scene = SKIES[condition]
    painter.fillRect(rect, _fade(rect.top(), rect.bottom(), top, bottom))
    painter.save()
    painter.translate(rect.left() if is_rtl() else rect.right(), rect.top())
    unit = rect.height() / 118
    painter.scale(-unit if is_rtl() else unit, unit)
    painter.translate(-98, 6)
    painter.setPen(Qt.PenStyle.NoPen)
    for part in scene.split():
        painter.save()
        _PARTS[part](painter)
        painter.restore()
    painter.restore()


def _white(alpha: int) -> QColor:
    return QColor(255, 255, 255, alpha)


def _fade(top: float, bottom: float, first, last) -> QLinearGradient:
    gradient = QLinearGradient(0, top, 0, bottom)
    gradient.setColorAt(0, QColor(first))
    gradient.setColorAt(1, QColor(last))
    return gradient


def _glow(painter, centre: QPointF, radius: float, color: QColor):
    glow = QRadialGradient(centre, radius)
    glow.setColorAt(0, color)
    glow.setColorAt(1, QColor(color.red(), color.green(), color.blue(), 0))
    painter.setBrush(glow)
    painter.drawEllipse(centre, radius, radius)


def _sun(painter):
    centre = QPointF(73, 29)
    _glow(painter, centre, 44, _white(50))
    painter.setBrush(_fade(13, 45, '#f2d793', '#dfae5c'))
    painter.drawEllipse(centre, 16, 16)


def _moon(painter):
    _glow(painter, QPointF(72, 30), 40, QColor(210, 220, 255, 35))
    disc, shadow = QPainterPath(), QPainterPath()
    disc.addEllipse(QPointF(72, 30), 15, 15)
    shadow.addEllipse(QPointF(79, 25), 13, 13)
    painter.setBrush(QColor('#e2ddc9'))
    painter.drawPath(disc.subtracted(shadow))


def _stars(painter):
    for x, y, radius in ((14, 16, 0.9), (33, 31, 0.7), (47, 12, 1.1), (91, 55, 0.9), (4, 40, 0.7), (50, 50, 0.8)):
        painter.setBrush(_white(150))
        painter.drawEllipse(QPointF(x, y), radius, radius)


def _draw_cloud(painter, x: float, y: float, width: float, top: QColor, bottom: QColor):
    path = QPainterPath()
    path.setFillRule(Qt.FillRule.WindingFill)
    path.addRoundedRect(QRectF(0, 0.34, 1, 0.28), 0.14, 0.14)
    for cx, cy, radius in ((0.27, 0.36, 0.17), (0.52, 0.27, 0.25), (0.78, 0.40, 0.16)):
        path.addEllipse(QPointF(cx, cy), radius, radius)
    painter.translate(x, y)
    painter.scale(width, width)
    painter.setBrush(_fade(0, 0.62, top, bottom))
    painter.drawPath(path)


def _cloud(painter):
    _draw_cloud(painter, 36, 23, 54, QColor('#dfe5eb'), QColor('#b3bfcb'))


def _far_cloud(painter):
    _draw_cloud(painter, 62, 11, 44, _white(75), _white(45))


def _rain(painter, drops=((49, 62), (59, 66), (69, 62), (79, 66))):
    painter.setPen(QPen(_white(130), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    for x, y in drops:
        painter.drawLine(QPointF(x, y), QPointF(x - 3, y + 8))


def _snow(painter, flakes=((44, 65), (54, 74), (64, 65), (74, 74), (84, 65))):
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(_white(180))
    for x, y in flakes:
        painter.drawEllipse(QPointF(x, y), 1.7, 1.7)


def _sleet(painter):
    _rain(painter, ((49, 62), (69, 62)))
    _snow(painter, ((57, 70), (77, 70)))


def _bolt(painter):
    painter.setBrush(QColor('#e3c067'))
    points = ((63, 48), (54, 66), (62, 66), (57, 82), (73, 61), (64, 61), (70, 48))
    painter.drawPolygon(QPolygonF([QPointF(*point) for point in points]))


def _fog(painter):
    for x, y, width, alpha in ((34, 18, 50, 55), (48, 29, 60, 80), (26, 40, 62, 70), (52, 51, 40, 50)):
        painter.setBrush(_white(alpha))
        painter.drawRoundedRect(QRectF(x, y, width, 5), 2.5, 2.5)


def _wind(painter):
    painter.setPen(QPen(_white(150), 2.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    for x, y, end, radius in ((36, 32, 70, 7), (28, 41, 82, 8), (42, 50, 64, 6)):
        path = QPainterPath(QPointF(x, y))
        path.lineTo(end, y)
        up = y < 50  # the lowest one curls down
        box = QRectF(end - radius, y - 2 * radius if up else y, 2 * radius, 2 * radius)
        path.arcTo(box, -90 if up else 90, 220 if up else -220)
        painter.drawPath(path)


_PARTS = {
    'sun': _sun,
    'moon': _moon,
    'stars': _stars,
    'cloud': _cloud,
    'far_cloud': _far_cloud,
    'rain': _rain,
    'snow': _snow,
    'sleet': _sleet,
    'bolt': _bolt,
    'fog': _fog,
    'wind': _wind,
}
