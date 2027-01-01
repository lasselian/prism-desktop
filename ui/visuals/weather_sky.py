"""The weather as a small picture: on a large weather tile, and as an icon on the weather card."""

import math
from functools import partial

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QPainterPath, QPen, QPolygonF, QRadialGradient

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
    'rainy': 'rain cloud',
    'pouring': 'far_cloud rain cloud',
    'snowy': 'snow cloud',
    'snowy-rainy': 'sleet cloud',
    'hail': 'hail cloud',
    'lightning': 'far_cloud bolt cloud',
    'lightning-rainy': 'side_rain bolt cloud',
    'exceptional': 'warning',
}
# Softer than the sun tile's dot and the icons, because these areas are larger. Both show on dark and light tiles.
_YELLOW = QColor('#e6b83f')
_GREY = QColor('#909090')


def draw_sky(painter, rect: QRectF, condition: str, ink: QColor, phase: float):
    """In the upper corner across from the text, which "-12°C" doesn't reach. Greys on the tile's own background,
    but for the sun, lightning and a warning: a tile that is all coloured is one that is on.

    From phase 0 to 1 it moves a little; at both ends it is the still picture, so everything goes round a whole
    number of times."""
    painter.save()
    painter.translate(rect.left() if is_rtl() else rect.right(), rect.top())
    unit = rect.height() / 118
    painter.scale(-unit if is_rtl() else unit, unit)
    painter.translate(-98, 1)
    _draw_parts(painter, _PARTS, SKIES[condition], ink, phase)
    painter.restore()


def draw_sky_icon(painter, rect: QRectF, condition: str, ink: QColor):
    """The same picture as an icon in the middle of rect. It is drawn, because emoji differ from system to system."""
    if condition not in SKIES:
        condition = 'cloudy'
    x, y, height = _ICON_VIEWS[condition]
    painter.save()
    painter.translate(rect.center())
    painter.scale(rect.height() / height, rect.height() / height)
    painter.translate(-x, -y)
    _draw_parts(painter, _ICON_PARTS, SKIES[condition], ink, 0)
    painter.restore()


def _draw_parts(painter, parts: dict, sky: str, ink: QColor, phase: float):
    for part in sky.split():
        painter.save()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(ink)
        parts[part](painter, ink, phase)
        painter.restore()


def _faint(ink: QColor, alpha: float) -> QColor:
    color = QColor(ink)
    color.setAlphaF(alpha)
    return color


def _drift(phase: float, which: int = 0) -> float:
    """To and fro between -1 and 1; neighbours go opposite ways."""
    return math.sin(math.tau * phase) * (-1) ** which


def _swell(phase: float, start: float = 0.0, length: float = 1.0) -> float:
    """From 0 to 1 and back during one part of the time."""
    at = (phase - start) / length
    return math.sin(math.pi * at) ** 2 if 0 < at < 1 else 0.0


def _falling(painter, spots, phase: float, times: int):
    """Where each drop is and how far that is below its spot. They fade in and out, and no two next to each other
    fall equally fast."""
    opacity = painter.opacity()  # a card fades in
    for i, (x, y) in enumerate(spots):
        spot = (0.3, 0.65, 0.4, 0.7, 0.35)[i]
        at = (spot + phase * (times + i % 3)) % 1
        painter.setOpacity(opacity * min(1, 4 * at, 4 * (1 - at)))
        fallen = 16 * (at - spot)
        yield x, y + fallen, fallen
    painter.setOpacity(opacity)  # sleet draws rain and then snow


def _glow(painter, x: float, y: float, strength: float):
    """A soft yellow light."""
    light = QRadialGradient(x, y, 26)
    light.setColorAt(0, _faint(_YELLOW, 0.5 * strength))
    light.setColorAt(1, _faint(_YELLOW, 0))
    painter.setBrush(light)
    painter.drawEllipse(QPointF(x, y), 26, 26)


def _sun(painter, ink, phase):
    _glow(painter, 73, 29, _swell(phase))
    painter.setBrush(_YELLOW)
    painter.drawEllipse(QPointF(73, 29), 15, 15)


def _moon(painter, ink, phase):
    disc, shadow = QPainterPath(), QPainterPath()
    disc.addEllipse(QPointF(72, 30), 16, 16)
    shadow.addEllipse(QPointF(79, 25), 14, 14)
    painter.drawPath(disc.subtracted(shadow))


def _stars(painter, ink, phase, stars=((38, 32, 1.2), (47, 12, 1.5), (91, 55, 1.3), (54, 53, 1.1))):
    for i, (x, y, radius) in enumerate(stars):
        twinkle = _swell(phase, i / 4, 1 / 4)  # one star at a time
        painter.setBrush(_faint(ink, 0.6 + 0.4 * twinkle))
        radius += 0.6 * twinkle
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


def _cloud(painter, ink, phase):
    painter.setBrush(_GREY)
    _draw_cloud(painter, 36 + 2.5 * _drift(phase), 23, 54)


def _far_cloud(painter, ink, phase):
    painter.setBrush(_faint(_GREY, 0.45))
    _draw_cloud(painter, 55 + 2 * _drift(phase, 1), 12, 36)


def _rain(painter, ink, phase, drops=((49, 62), (59, 66), (69, 62), (79, 66)), thick=2):
    painter.setPen(QPen(_faint(ink, 0.7), thick, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    for x, y, fallen in _falling(painter, drops, phase, 4):
        x -= fallen * 3 / 8
        painter.drawLine(QPointF(x, y), QPointF(x - 3, y + 8))


def _snow(painter, ink, phase, flakes=((44, 65), (54, 74), (64, 65), (74, 74), (84, 65)), radius=1.7, times=1):
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(_faint(ink, 0.8))
    for x, y, fallen in _falling(painter, flakes, phase, times):
        painter.drawEllipse(QPointF(x + math.sin(fallen / 3), y), radius, radius)


def _hail(painter, ink, phase):
    _snow(painter, ink, phase, ((49, 66), (59, 76), (69, 66), (79, 76)), 3, 4)


def _sleet(painter, ink, phase):
    _rain(painter, ink, phase, ((49, 62), (69, 62)))
    _snow(painter, ink, phase, ((57, 70), (77, 70)))


def _bolt(painter, ink, phase):
    _glow(painter, 64, 65, 0.6 * _swell(phase, 0.3, 0.4))
    painter.setBrush(_YELLOW)
    points = ((63, 48), (54, 66), (62, 66), (57, 82), (73, 61), (64, 61), (70, 48))
    painter.drawPolygon(QPolygonF([QPointF(*point) for point in points]))


def _warning(painter, ink, phase):
    _glow(painter, 70, 31, _swell(phase))
    painter.setBrush(_YELLOW)
    painter.setPen(QPen(_YELLOW, 8, join=Qt.PenJoinStyle.RoundJoin))  # round corners
    painter.drawPolygon(QPolygonF([QPointF(70, 17), QPointF(84, 41), QPointF(56, 41)]))
    painter.setPen(QPen(QColor('#1e1e1e'), 4.5, cap=Qt.PenCapStyle.RoundCap))
    painter.drawLine(QPointF(70, 23), QPointF(70, 30.5))
    painter.drawPoint(QPointF(70, 38.5))


def _fog(painter, ink, phase):
    lines = ((34, 18, 50, 0.5), (48, 29, 42, 0.9), (26, 40, 62, 0.7), (52, 51, 38, 0.45))
    for i, (x, y, width, alpha) in enumerate(lines):
        painter.setBrush(_faint(ink, alpha))
        painter.drawRoundedRect(QRectF(x + 3 * _drift(phase, i), y, width, 5), 2.5, 2.5)


def _side_rain(painter, ink, phase):
    _rain(painter, ink, phase, ((47, 62), (83, 62)))


def _wind(painter, ink, phase, lines=((36, 32, 70, 7), (28, 41, 82, 8), (42, 50, 64, 6)), thick=3):
    painter.setPen(QPen(ink, thick, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    for i, (x, y, end, radius) in enumerate(lines):
        x, end = x + 3 * _drift(phase, i), end + 3 * _drift(phase, i)
        path = QPainterPath(QPointF(x, y))
        path.lineTo(end, y)
        up = y < 50  # the lowest one curls down
        box = QRectF(end - radius, y - 2 * radius if up else y, 2 * radius, 2 * radius)
        path.arcTo(box, -90 if up else 90, 220 if up else -220)
        painter.drawPath(path)


def _gust(painter, ink, phase):
    _wind(painter, ink, phase, ((42, 65, 78, 6),))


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
    'warning': _warning,
    'fog': _fog,
    'wind': _wind,
    'gust': _gust,
}


def _icon_sleet(painter, ink, phase):
    _rain(painter, ink, phase, ((51, 62), (78, 62)), 4)
    _snow(painter, ink, phase, ((63, 68),), 3.2)


# An icon has fewer and larger drops: those of the tile would be less than a pixel.
_ICON_PARTS = {
    **_PARTS,
    'stars': partial(_stars, stars=((46, 21, 2.5), (53, 45, 2))),
    'rain': partial(_rain, drops=((51, 62), (65, 62), (79, 62)), thick=4),
    'side_rain': partial(_rain, drops=((46, 62), (86, 62)), thick=4),
    'snow': partial(_snow, flakes=((49, 64), (63, 70), (77, 64)), radius=3.2),
    'sleet': _icon_sleet,
    'hail': partial(_snow, flakes=((49, 65), (63, 71), (77, 65)), radius=4.5),
    'wind': partial(_wind, thick=4),
    'gust': partial(_wind, lines=((42, 65, 78, 6),), thick=4),
}
# The part of the picture that the icon shows: its middle and its height. All clouds are equally large.
_ICON_VIEWS = {
    'sunny': (73, 29, 44),
    'clear-night': (66, 31, 48),
    'partlycloudy': (63, 35, 72),
    'cloudy': (63, 35, 72),
    'fog': (58, 37, 72),
    'windy': (59, 40, 72),
    'windy-variant': (63, 50, 72),
    'rainy': (63, 48, 72),
    'pouring': (63, 43, 72),
    'snowy': (63, 48, 72),
    'snowy-rainy': (63, 48, 72),
    'hail': (63, 49, 72),
    'lightning': (63, 47, 72),
    'lightning-rainy': (63, 52, 72),
    'exceptional': (70, 29, 44),
}
