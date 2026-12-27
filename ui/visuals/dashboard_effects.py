"""
Visual Effects module for Dashboard.
Contains the light around the edge of the window, tiles and cards, and background capture logic.
"""

import math
from bisect import bisect
from functools import lru_cache, partial

from PyQt6.QtGui import QColor, QPainter, QPen, QBrush, QConicalGradient
from PyQt6.QtCore import Qt, QRectF, QPoint, QPointF
from PyQt6.QtWidgets import QApplication

# A ring of colours that turns: how often around the window, how often on tiles and cards, and the colours
_TURNING = {
    'Rainbow': (1.5, 1.5, ["#4285F4", "#EA4335", "#FBBC05", "#34A853", "#4285F4"]),
    'Aurora Borealis': (1.0, 1.5, ["#00C896", "#0078FF", "#8C00FF", "#0078FF", "#00C896"]),
    'Prism Shard': (0.9, 0.9, ["#26C6DA", "#EC407A", "#FFCA28", "#CFD8DC", "#26C6DA"]),
    'Liquid Mercury': (1.2, 1.2, ["#37474F", "#78909C", "#CFD8DC", "#ECEFF1", "#CFD8DC", "#78909C", "#37474F"]),
}


# The other effects say how much there is of each of their colours at one place at one moment. way is the way along
# the edge from the point that was pressed, clockwise, 0 to 1; p is the time, 0 to 1. At p = 1 nothing may be left.


def _bell(x: float) -> float:
    return math.exp(-x * x)


def _breath(p: float) -> float:
    """Quickly in, so that a press is answered at once, and slowly out."""
    return math.sin(math.pi * p**0.35)


def _shooting_star(way, p):
    """One light that goes around once, back to where it started; its tail grows and is drawn in again."""
    behind = (p - way) % 1
    tail = 0.02 + min(0.45, p, 1 - p)
    light = max(max(0, 1 - behind / tail) ** 1.7, _bell((1 - behind) / 0.02)) * min(1, (1 - p) / 0.1)
    white = 1 if behind > 0.5 else max(0, 1 - 2 * behind / tail)
    return light * (1 - white), light * white


def _silver_thread(way, p):
    """A line that draws itself both ways until its ends meet, and then lets go in the same order."""
    far = 1 - abs(2 * way - 1)
    head, end = p / 0.55, (p - 0.45) / 0.55
    line = min(1, max(0, 1 + (head - far) / 0.04)) * min(1, max(0, 1 + (far - end) / 0.04)) * min(1, (1 - p) / 0.03)
    white = _bell((head - far) / 0.1)
    return line * (1 - white), line * white


def _lunar_halo(way, p):
    """The whole edge glows once, brightest where it was pressed. Nothing travels."""
    spot = _bell(min(way, 1 - way) / 0.1)
    light = _breath(p) * (0.6 + 0.4 * spot)
    return light * (1 - spot), light * spot


def _fire_opal(way, p):
    """Three soft colours that drift past each other, each at its own speed."""
    drift = ((0.05, 0.5), (0.38, -0.35), (0.72, 0.65))
    return [_breath(p) * _bell(((way - start - speed * p + 0.5) % 1 - 0.5) / 0.13) for start, speed in drift]


# How strongly the light spills over the surface, and the colours on a dark and on a light one. No accent blue on a
# light one: there it says that something is on. The ones on a dark one can be seen in front of a light wallpaper too.
_LIGHTS = {
    'Shooting Star': (_shooting_star, 1, ('#5aa9e6', '#ffffff'), ('#90a4ae', '#263238')),
    'Silver Thread': (_silver_thread, 0, ('#90a4ae', '#ffffff'), ('#78909c', '#37474f')),
    'Lunar Halo': (_lunar_halo, 1.2, ('#9db8d6', '#ffffff'), ('#90a4ae', '#455a64')),
    'Fire Opal': (_fire_opal, 1.2, ('#7fd4ff', '#ff86b4', '#ffc07a'), ('#2a9fd6', '#e0558f', '#e8952e')),
}

BORDER_EFFECTS = (*_TURNING, *_LIGHTS)

# Classic turns a name it doesn't know into Rainbow and saves that, so the newer effects have a key of their own.
_NEWER_KEY = 'new_border_effect'


def chosen_border(appearance: dict) -> str:
    newer = appearance.get(_NEWER_KEY)
    return newer if newer in _LIGHTS else appearance.get('border_effect', 'Rainbow')


def store_border(appearance: dict, effect: str):
    if effect in _LIGHTS:
        appearance[_NEWER_KEY] = effect
        appearance.setdefault('border_effect', 'Liquid Mercury')
    else:
        appearance.pop(_NEWER_KEY, None)
        appearance['border_effect'] = effect


@lru_cache(maxsize=32)
def _edge_angles(width: float, height: float, radius: float) -> list[float]:
    """Points at equal steps along a rounded rectangle, from the middle of the right side counterclockwise, as parts
    of a full turn. With these a conical gradient, which goes by angle, keeps its speed on long sides and corners."""
    steps, bend = 24, math.pi * radius / 2
    flat_x, flat_y = width / 2 - radius, height / 2 - radius
    quarter = []
    for i in range(steps):
        way = i / steps * (flat_x + bend + flat_y)
        turn = min(max(0, way - flat_y), bend) / radius
        x = flat_x + radius * math.cos(turn) - max(0, way - flat_y - bend)
        y = min(way, flat_y) + radius * math.sin(turn)
        quarter.append(math.atan2(y, x) / math.tau)
    half = [*quarter, 0.25, *(0.5 - angle for angle in reversed(quarter[1:]))]
    return [*half, *(0.5 + angle for angle in half), 1.0]


def _light_brush(light, colors, rect: QRectF, radius: float, p: float, origin: QPointF) -> QBrush:
    angles, center = _edge_angles(rect.width(), rect.height(), radius), rect.center()
    steps = len(angles) - 1
    toward = math.atan2(center.y() - origin.y(), origin.x() - center.x()) / math.tau % 1
    start = bisect(angles, toward) / steps
    colors = [QColor(color).getRgbF()[:3] for color in colors]
    stops = []
    for i, angle in enumerate(angles):
        parts = light((start - i / steps) % 1, p)
        total = sum(parts) or 1
        mixed = (sum(part * color[k] for part, color in zip(parts, colors, strict=True)) / total for k in range(3))
        stops.append((angle, QColor.fromRgbF(*mixed, min(1, sum(parts)))))
    gradient = QConicalGradient(center, 0)
    gradient.setStops(stops)
    return QBrush(gradient)


def draw_border(painter, effect, rect, progress, radius=12, window=False, origin=None, light=False):
    """Draw one moment of a border effect; one that isn't known (or "None") draws nothing.

    rect and radius are those of the middle of the line. The window's line is wider and spills outward, because the
    window covers what is inside; on tiles and cards it spills inward, because they can't draw outside themselves.
    origin is where the light starts (without one: the bottom), light whether the surface is light.
    """
    if not painter.isActive():
        painter.begin(painter.device())
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    width = 3 if window else 2

    if effect in _TURNING:
        colors = _TURNING[effect][2]
        painter.setOpacity(1.0 if progress <= 0.8 else (1.0 - progress) / 0.2)
        gradient = QConicalGradient(QPointF(rect.center()), progress * 360.0 * _TURNING[effect][not window])
        for i, color in enumerate(colors):
            gradient.setColorAt(i / (len(colors) - 1), QColor(color))
        painter.setPen(QPen(QBrush(gradient), width))
        painter.drawRoundedRect(rect, radius, radius)
    elif effect in _LIGHTS and 0 < progress < 1:
        formula, spill, *colors = _LIGHTS[effect]
        rect = QRectF(rect)
        if not window:  # one pixel of the tile stays outside: white at the very edge of a tile eats into its shape
            rect.adjust(1, 1, -1, -1)
            radius = min(radius + 1, 10)
        if origin is None:
            origin = QPointF(rect.center().x(), rect.bottom())
        brush = _light_brush(formula, colors[bool(light)], rect, radius, progress, origin)
        painter.setPen(QPen(brush, width))
        painter.drawRoundedRect(rect, radius, radius)
        if not spill:
            return
        opacity = painter.opacity()
        painter.setPen(QPen(brush, 1.5))
        for i in range(5):  # rings that get fainter; side by side and not on top of each other, because area is slow
            inward = (width / 2 + 1.5 * (i + 0.5)) * (-1 if window else 1)
            painter.setOpacity(opacity * spill * 0.2 * (0.9 - 0.2 * i) ** 1.5)
            painter.drawRoundedRect(rect.adjusted(inward, inward, -inward, -inward), radius - inward, radius - inward)
        painter.setOpacity(opacity)


def _around_window(effect, painter, rect, progress):
    draw_border(painter, effect, rect, progress, window=True)


# The Classic dashboard imports these.
draw_aurora_border = partial(_around_window, 'Aurora Borealis')
draw_rainbow_border = partial(_around_window, 'Rainbow')
draw_prism_shard_border = partial(_around_window, 'Prism Shard')
draw_liquid_mercury_border = partial(_around_window, 'Liquid Mercury')


def capture_glass_background(target_widget):
    """Capture and blur the desktop area behind the window for frosted glass."""
    screen = QApplication.primaryScreen()
    if not screen:
        return None, None

    c_x = target_widget.container.x()
    c_w = target_widget.container.width()

    screen_geo = screen.geometry()

    # Capture the entire vertical column for this window to avoid needing
    # to recapture when animating height changes
    grab_x = target_widget.x() + c_x
    grab_y = screen_geo.y()
    grab_w = c_w
    grab_h = screen_geo.height()

    # Safety: ensure valid dimensions
    if grab_w <= 0:
        grab_w = target_widget.width() - 20
    if grab_w <= 0:
        grab_w = 100  # Fallback
    if grab_h <= 0:
        grab_h = 1080  # Fallback

    # Grab the screen region
    desktop_pixmap = screen.grabWindow(0, int(grab_x), int(grab_y), int(grab_w), int(grab_h))

    if desktop_pixmap.isNull():
        return None, None

    # Apply downscale -> upscale blur
    blur_factor = 0.06  # Very heavy blur
    small = desktop_pixmap.scaled(
        max(1, int(grab_w * blur_factor)),
        max(1, int(grab_h * blur_factor)),
        Qt.AspectRatioMode.IgnoreAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )
    blurred = small.scaled(
        int(grab_w), int(grab_h), Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation
    )

    return blurred, QPoint(int(grab_x), int(grab_y))
