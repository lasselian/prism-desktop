"""How sliders look and move, on the cards and in the tile editor."""

import math
from contextlib import contextmanager

from PyQt6.QtCore import QEasingCurve, QPointF, QPropertyAnimation, QRect, QRectF, Qt, pyqtProperty
from PyQt6.QtGui import QColor, QLinearGradient

from core.localization_manager import is_rtl
from ui import motion

KNOB = 12  # from the end of a slider to the middle of its knob there
_NEAR = 0.35  # of a colour slider's length, on each side of the held knob, turns to the true colours
_COLOUR_STEPS = 48  # colours in a bar; what is between them is mixed


def _mix(one: QColor, other: QColor, part: float) -> QColor:
    return QColor(*(round(a + (b - a) * part) for a, b in zip(one.getRgb()[:3], other.getRgb()[:3], strict=True)))


def _quiet(colour: QColor) -> QColor:
    """The true colours of a light would outshine the rest of the card."""
    saturation = colour.hsvSaturationF()
    return QColor.fromHsvF(max(0.0, colour.hsvHueF()), saturation * 0.4, 0.84 - 0.1 * saturation)


def white_of(kelvin: float) -> QColor:
    """The colour of white light, by Tanner Helland's formula."""
    heat = kelvin / 100
    if heat <= 66:
        red, green = 255, 99.4708 * math.log(heat) - 161.1196
    else:
        red, green = 329.6987 * (heat - 60) ** -0.13320, 288.1222 * (heat - 60) ** -0.07551
    blue = 255 if heat >= 66 else 0 if heat <= 19 else 138.5177 * math.log(heat - 10) - 305.0448
    return QColor(*(max(0, min(255, round(value))) for value in (red, green, blue)))


class SliderMotion:
    """For a widget with one or more sliders, each with a name.

    A slider glides to a new value, except to one under the mouse: that it follows directly. Its knob grows
    while it is held.
    """

    def _init_sliders(self):
        self.sliding = ''  # the slider under the mouse
        self._behind = {}  # how far each slider was from its value when that changed
        self._glide = 0.0  # how much of that is left
        self._glide_anim = QPropertyAnimation(self, b"glide")
        self._gripped = ''  # the slider that is held, or was last
        self._grip = 0.0
        self._grip_anim = QPropertyAnimation(self, b"grip")
        self._held_at = 0.0  # where the mouse has it; the value may only be able to come near that

    def get_glide(self):
        return self._glide

    def set_glide(self, v):
        self._glide = v
        self.update()

    glide = pyqtProperty(float, get_glide, set_glide)

    def get_grip(self):
        return self._grip

    def set_grip(self, v):
        self._grip = v
        self.update()

    grip = pyqtProperty(float, get_grip, set_grip)

    def _slider_parts(self) -> dict:
        """The value of each slider by name, 0 to 1, or None for one without a value."""
        return {}

    def _rest_sliders(self):
        """The card opens for something else: nothing of the last one is still moving."""
        self._glide_anim.stop()
        self._grip_anim.stop()
        self._behind, self._glide, self._gripped, self._grip, self.sliding = {}, 0.0, '', 0.0, ''

    @contextmanager
    def _gliding(self):
        """Sliders move to the values that the with-block sets. Under the mouse they are set without it, to keep up."""
        old = dict(self._slider_parts())
        shown = {name: self._shown_part(name) for name, part in old.items() if part is not None}
        yield
        new = self._slider_parts()
        if new == old:
            return
        self._glide_anim.stop()
        self._behind = {name: shown[name] - part for name, part in new.items() if part is not None and name in shown}
        self._glide = 1.0
        self._animate(self._glide_anim, 1.0, 0.0, motion.OPEN)

    def _hold_slider(self, name: str):
        start = self._grip_of(name)
        self.sliding = self._gripped = name
        self._animate(self._grip_anim, start, 1.0, motion.CHANGE)

    def _let_go(self):
        if self.sliding:
            with self._gliding():
                self.sliding = ''
            self._animate(self._grip_anim, self._grip, 0.0, motion.OPEN, QEasingCurve.Type.OutBack)

    @staticmethod
    def _animate(anim, start: float, end: float, duration: int, curve=QEasingCurve.Type.OutCubic):
        anim.stop()
        anim.setDuration(duration)
        anim.setEasingCurve(curve)
        anim.setStartValue(start)
        anim.setEndValue(end)
        anim.start()

    def _shown_part(self, name: str) -> float:
        return max(0.0, min(1.0, self._slider_parts()[name] + self._behind.get(name, 0.0) * self._glide))

    def _grip_of(self, name: str) -> float:
        """0 to 1 while a slider is taken hold of; it springs back a little below 0."""
        return self._grip if name == self._gripped else 0.0

    @staticmethod
    def _part_at(track: QRect, x: int) -> float:
        """0 to 1: how far along a slider this is, from the side where reading starts."""
        part = (x - track.x() - KNOB) / max(1, track.width() - 2 * KNOB)
        return max(0.0, min(1.0, 1.0 - part if is_rtl() else part))

    def _rest_grip(self, track: QRect) -> float:
        """0 to 1: the size of the knob while it isn't held."""
        return 0.0

    def _held_track(self, name: str, track: QRect) -> tuple[QRectF, float]:
        """The slider as it is drawn, and how much its knob has grown; what reacts to the mouse keeps its size."""
        grip = self._grip_of(name)
        rest = self._rest_grip(track)
        more = 2 * max(0.0, grip)
        return QRectF(track).adjusted(-more, -more, more, more), rest + (1 - rest) * grip

    def _draw_colour_slider(self, painter, name: str, track: QRect, colour_at, knob=True, outline=False):
        """A bar of quiet colours. Around the knob they are as the light will be, for as long as it is held."""
        shape, grown = self._held_track(name, track)
        first, last = QPointF(track.x() + KNOB, 0), QPointF(track.right() - KNOB, 0)
        if is_rtl():
            first, last = last, first
        part = self._shown_part(name) if knob else None
        true = max(0.0, min(1.0, self._grip_of(name))) if knob else 0.0
        gradient = QLinearGradient(first, last)
        for place in sorted({step / _COLOUR_STEPS for step in range(_COLOUR_STEPS + 1)} | {part or 0.0}):
            near = max(0.0, 1 - abs(place - part) / _NEAR) if knob else 0.0
            colour = colour_at(place)
            gradient.setColorAt(place, _mix(_quiet(colour), colour, true * near * near * (3 - 2 * near)))
        # outline is for a white background, which a white end would melt into.
        painter.setPen(QColor(0, 0, 0, round(45 * true)) if outline else Qt.PenStyle.NoPen)
        painter.setBrush(gradient)
        radius = min(10.0, shape.height() / 2)
        painter.drawRoundedRect(shape, radius, radius)
        if not knob:
            return
        handle = QRectF(0, 0, 6 + 16 * grown, track.height() - 6 + 14 * grown)
        handle.moveCenter(QPointF(first.x() + part * (last.x() - first.x()), QRectF(track).center().y()))
        painter.setPen(QColor(0, 0, 0, 110))
        painter.setBrush(QColor('#ffffff'))
        painter.drawRoundedRect(handle, handle.width() / 2, handle.width() / 2)
        inside = handle.adjusted(3, 3, -3, -3)
        if inside.width() > 1:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(colour_at(part))
            painter.drawRoundedRect(inside, inside.width() / 2, inside.width() / 2)
