import math
import re
from contextlib import contextmanager
from datetime import datetime, timezone
from functools import partial

from PyQt6.QtWidgets import QWidget
from PyQt6.QtCore import (
    Qt,
    pyqtSignal,
    QPropertyAnimation,
    QEasingCurve,
    pyqtProperty,
    QRect,
    QPoint,
    QPointF,
    QRectF,
    QTimer,
)
from PyQt6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QPainter,
    QPainterPath,
)
from ui.icons import get_icon, get_icon_for_type, get_mdi_font, Icons
from core.temperature_utils import format_temperature
from core.localization_manager import is_rtl, t
from ui import motion
from ui.styles import SECONDARY_ON_DARK, SECONDARY_ON_LIGHT, hover_fill
from ui.visuals.background_generator import BackgroundGenerator
from ui.visuals.dashboard_effects import draw_border
from ui.visuals.weather_sky import draw_sky_icon
from ui.widgets import appliance, calendar_text, tile_text, timer_text
from ui.widgets.dashboard_button_painter import (
    DashboardButtonPainter,
    cover_crop,
    draw_forecast,
    draw_readings,
    light_seed,
    shade_picture,
)
from ui.widgets.dashboard_button_styles import TONE_COLOURS, readable, state_tone
from ui.widgets.sliders import KNOB, SliderMotion, white_of

# ── Shared Overlay Animation Constants ──────────────────────────────
CONTENT_FROM = 0.9  # the content fades in once an opening card is this far
CLOSE_FADE_EXPONENT = 0.5  # painter opacity = progress ** this
CLOSE_FADE_START = 0.35  # start fading when progress drops below this
OVERLAY_CORNER_RADIUS = 12  # px – rounded rect radius
# ────────────────────────────────────────────────────────────────────


class BaseOverlay(QWidget):
    """
    Shared animation, border drawing, and color logic for all overlays.

    Provides: morph animation, border spin animation, content fade animation,
    luminance-based text color, and common paint helpers.
    Subclasses implement start_morph() and paintEvent().
    """

    finished = pyqtSignal()
    morph_changed = pyqtSignal(float)  # 0.0 – 1.0

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
        self.raise_()
        self.hide()

        self._text = ""
        self._color = QColor("#FFD700")
        self._base_color = QColor("#2d2d2d")

        # ── Morph animation ──
        self._morph_progress = 0.0
        self.anim = QPropertyAnimation(self, b"morph_progress")
        self.anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.anim.finished.connect(self.on_anim_finished)

        # ── Border spin animation ──
        self._border_progress = 0.0
        self.anim_border = QPropertyAnimation(self, b"border_progress")
        self.anim_border.setDuration(motion.GLOW)
        self.anim_border.setEasingCurve(QEasingCurve.Type.InOutQuad)

        # ── Content fade animation ──
        self._content_opacity = 0.0
        self.content_anim = QPropertyAnimation(self, b"content_opacity")
        self.content_anim.setDuration(motion.TOUCH)
        self.content_anim.setStartValue(0.0)
        self.content_anim.setEndValue(1.0)

        self._border_effect = 'Rainbow'
        self._is_closing = False
        self._start_geom = QRect()
        self._target_geom = QRect()

    # ── Color helpers ──

    def _is_light_bg(self):
        c = self._base_color
        lum = 0.2126 * c.red() + 0.7152 * c.green() + 0.0722 * c.blue()
        return lum > 140

    def _fg_color(self, alpha=255):
        if self._is_light_bg():
            return QColor(0, 0, 0, alpha)
        return QColor(255, 255, 255, alpha)

    # ── Qt properties ──

    def get_morph_progress(self):
        return self._morph_progress

    def set_morph_progress(self, val):
        self._morph_progress = val
        self.morph_changed.emit(val)
        current_rect = QRect(
            int(self._start_geom.x() + (self._target_geom.x() - self._start_geom.x()) * val),
            int(self._start_geom.y() + (self._target_geom.y() - self._start_geom.y()) * val),
            int(self._start_geom.width() + (self._target_geom.width() - self._start_geom.width()) * val),
            int(self._start_geom.height() + (self._target_geom.height() - self._start_geom.height()) * val),
        )
        self.setGeometry(current_rect)
        if val >= CONTENT_FROM and not self._is_closing:
            self._show_content()
        self.update()

    morph_progress = pyqtProperty(float, get_morph_progress, set_morph_progress)

    def get_border_progress(self):
        return self._border_progress

    def set_border_progress(self, val):
        self._border_progress = val
        self.update()

    border_progress = pyqtProperty(float, get_border_progress, set_border_progress)

    def get_content_opacity(self):
        return self._content_opacity

    def set_content_opacity(self, val):
        self._content_opacity = val
        self.update()

    content_opacity = pyqtProperty(float, get_content_opacity, set_content_opacity)

    # ── Lifecycle ──

    def _start_morph_animations(self, start_geo: QRect, target_geo: QRect):
        """Start morph + border animations. Call from subclass start_morph()."""
        self._start_geom = start_geo
        self._target_geom = target_geo
        self._is_closing = False
        self._content_opacity = 0.0

        self.content_anim.stop()

        self.setGeometry(start_geo)
        self.show()
        self.raise_()
        self.activateWindow()

        self.anim.stop()
        self.anim.setDuration(motion.OPEN)
        self.anim.setStartValue(0.0)
        self.anim.setEndValue(1.0)
        self.anim.start()

        self.anim_border.stop()
        self.anim_border.setStartValue(0.0)
        self.anim_border.setEndValue(1.0)
        self.anim_border.start()

    def close_morph(self):
        self._is_closing = True
        self.content_anim.stop()
        self._content_opacity = 0.0
        self.update()

        self.anim.stop()
        self.anim.setDuration(motion.CHANGE)
        self.anim.setStartValue(self._morph_progress)
        self.anim.setEndValue(0.0)
        self.anim.start()

    def on_anim_finished(self):
        if self._is_closing:
            self.hide()
            self.finished.emit()
        else:
            self._show_content()

    def _show_content(self):
        if self._content_opacity < 1.0 and self.content_anim.state() != QPropertyAnimation.State.Running:
            self.content_anim.start()

    def go_back(self):
        """Escape: one step back, which for most cards means closing."""
        self.close_morph()

    def take_key(self, event) -> bool:
        """A key typed while the card is open; True when the card used it."""
        return False

    def set_border_effect(self, effect: str):
        self._border_effect = effect
        self.update()

    # ── Paint helpers ──

    def _draw_close_fade(self, painter):
        """Apply closing fade opacity. Call at the top of paintEvent."""
        if self._is_closing and self._morph_progress < CLOSE_FADE_START:
            ratio = self._morph_progress / CLOSE_FADE_START
            painter.setOpacity(ratio**CLOSE_FADE_EXPONENT)

    def _draw_background(self, painter, rect):
        painter.setBrush(self._base_color)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawRoundedRect(rect, OVERLAY_CORNER_RADIUS, OVERLAY_CORNER_RADIUS)

    def _draw_border_animation(self, painter, rect):
        if self.anim_border.state() != QPropertyAnimation.State.Running:
            return
        # The light comes from the tile that the card opened from; the assistant doesn't open from one.
        origin = QPointF(self._start_geom.center() - self.pos()) if self._start_geom.isValid() else None
        line = rect.adjusted(1, 1, -1, -1)
        draw_border(painter, self._border_effect, line, self._border_progress, origin=origin, light=self._is_light_bg())
        painter.setOpacity(1.0)


MARGIN = 16
HEADER_BOTTOM = 58  # where a card's own content starts


class CardOverlay(SliderMotion, BaseOverlay):
    """A card that opens from a tile: the tile's icon, name and state in words, a close button, and controls.

    Everything that can be clicked gets its rect while it is painted. _begin() clears those rects first, so a
    control that isn't shown can't be hit.
    """

    PRESS_SCALE = 0.85
    ROW = 44  # from one row of options to the next

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self._btn_close = QRect()
        self._hot = []  # every rect that reacts to the mouse
        self._hovered = QRect()
        self._press_rect = QRect()
        self._press_scale = 1.0
        self._press_anim = QPropertyAnimation(self, b"press_scale_prop")
        self._press_anim.finished.connect(self._on_press_anim_finished)
        self._scroll = 0.0
        self._scroll_to = 0.0
        self._scroll_end = 0
        self._scroll_anim = QPropertyAnimation(self, b"scroll")
        self._init_sliders()

    # ── Mouse ──

    def get_press_scale(self):
        return self._press_scale

    def set_press_scale(self, v):
        self._press_scale = v
        self.update()

    press_scale_prop = pyqtProperty(float, get_press_scale, set_press_scale)

    def _on_press_anim_finished(self):
        if self._press_scale < 1.0:
            self._press_anim.setDuration(motion.CHANGE)
            self._press_anim.setEasingCurve(QEasingCurve.Type.OutBack)
            self._press_anim.setStartValue(self._press_scale)
            self._press_anim.setEndValue(1.0)
            self._press_anim.start()
        else:
            self._press_rect = QRect()

    def _trigger_press_anim(self, btn_rect: QRect):
        self._press_rect = btn_rect
        self._press_anim.stop()
        self._press_anim.setDuration(motion.TOUCH)
        self._press_anim.setEasingCurve(QEasingCurve.Type.OutQuad)
        self._press_anim.setStartValue(1.0)
        self._press_anim.setEndValue(self.PRESS_SCALE)
        self._press_anim.start()

    # A list that is longer than the card

    def get_scroll(self):
        return self._scroll

    def set_scroll(self, v):
        self._scroll = v
        self.update()

    scroll = pyqtProperty(float, get_scroll, set_scroll)

    def _scroll_by(self, event, step: float):
        """One step for each notch of the wheel."""
        to = self._scroll_to - event.angleDelta().y() / 120 * step
        self._scroll_to = max(0, min(self._scroll_end, to))
        self._animate(self._scroll_anim, self._scroll, self._scroll_to, motion.CHANGE)

    @contextmanager
    def _press_feedback(self, painter: QPainter, btn_rect: QRect):
        """Scale what the with-block draws about btn_rect's centre while it is pressed."""
        if btn_rect != self._press_rect or math.isclose(self._press_scale, 1.0):
            yield
            return
        c = btn_rect.center()
        painter.save()
        try:
            painter.translate(c.x(), c.y())
            painter.scale(self._press_scale, self._press_scale)
            painter.translate(-c.x(), -c.y())
            yield
        finally:
            painter.restore()

    def mousePressEvent(self, event):
        if self._is_closing:
            return
        pos = event.pos()
        pressed = next((rect for rect in self._hot if rect.contains(pos)), None)
        if pressed is not None:
            self._trigger_press_anim(pressed)
        if self._btn_close.contains(pos):
            self.close_morph()
        else:
            self._on_press(pos)

    def _on_press(self, pos: QPoint):
        """A click that isn't on the close button."""

    def mouseMoveEvent(self, event):
        self._hover_at(event.pos())

    def leaveEvent(self, event):
        self._hover_at(QPoint(-1, -1))

    def _hover_at(self, pos: QPoint):
        hovered = next((rect for rect in self._hot if rect.contains(pos)), QRect())
        if hovered != self._hovered:
            self._hovered = hovered
            self.setCursor(Qt.CursorShape.ArrowCursor if hovered.isNull() else Qt.CursorShape.PointingHandCursor)
            self.update()

    # ── Painting ──

    def _clear_rects(self):
        self._btn_close = QRect()
        self._hot = []

    def _begin(self) -> QPainter | None:
        """Draw the empty card. Returns the painter for its content, or None while there is nothing to see of it."""
        self._clear_rects()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        # Each text in its own direction; the places are mirrored by _place().
        painter.setLayoutDirection(Qt.LayoutDirection.LayoutDirectionAuto)
        self._draw_close_fade(painter)
        rect = self.rect()
        self._draw_background(painter, rect)
        DashboardButtonPainter.draw_button_bevel_edge(painter, QRectF(rect), 0.6, is_light=self._is_light_bg())
        self._draw_border_animation(painter, rect)
        shown = self._morph_progress * self._content_opacity
        if shown < 0.04:
            painter.end()
            return None
        painter.setOpacity(min(1.0, shown))
        return painter

    def _place(self, x: float, y: float, w: float, h: float) -> QRect:
        """A rect measured from the side where reading starts."""
        return QRect(int(self.width() - x - w if is_rtl() else x), int(y), int(w), int(h))

    def _muted(self) -> QColor:
        return QColor(SECONDARY_ON_LIGHT if self._is_light_bg() else SECONDARY_ON_DARK)

    def _colour_of(self, tile_type: str, state: str) -> str | None:
        """The colour the tile has in this state, or None for a tile without one."""
        tone = state_tone(tile_type, state)
        return self._color.name() if tone == 'on' else TONE_COLOURS.get(tone)

    def _draw_picture(self, painter, rect: QRect, picture, radius: int, stops=()):
        """A picture that covers rect, darkened from top to bottom by stops."""
        path = QPainterPath()
        path.addRoundedRect(QRectF(rect), radius, radius)
        scaled, x, y = cover_crop(picture, rect.width(), rect.height())
        painter.save()
        painter.setClipPath(path)
        painter.drawPixmap(rect.x(), rect.y(), scaled, x, y, rect.width(), rect.height())
        if stops:
            shade_picture(painter, rect, stops)
        painter.restore()

    def _draw_text(self, painter, rect: QRect, text: str, pixels: int, color: QColor, weight=QFont.Weight.Normal):
        font = tile_text.text_font(pixels, weight)
        painter.setFont(font)
        painter.setPen(color)
        side = Qt.AlignmentFlag.AlignRight if is_rtl() else Qt.AlignmentFlag.AlignLeft
        text = QFontMetrics(font).elidedText(text, Qt.TextElideMode.ElideRight, rect.width())
        painter.drawText(rect, side | Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignAbsolute, text)

    def _draw_icon(self, painter, rect: QRect, icon: str, pixels: int, color: QColor, font: QFont | None = None):
        if font is None:
            font = get_mdi_font(pixels)
        painter.setFont(font)
        painter.setPen(color)
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, icon)

    def _draw_header(
        self,
        painter,
        icon: str,
        name: str,
        states,
        color: str | None = None,
        end: int = 0,
        icon_font=None,
        start=0,
        top=0,
    ):
        """An icon in the tile's colour, its name and the state in words.

        `start`, `end` and `top` are the room that something before, after and above them takes.

        states are from long to short: the longest that fits is shown.
        """
        badge = self._place(start + MARGIN, top + 14, 36, 36)
        fill, ink = self._button_colors(color)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(fill)
        painter.drawEllipse(badge)
        self._draw_icon(painter, badge, icon, 22, ink, icon_font)

        self._btn_close = self._place(self.width() - MARGIN - 28, top + 18, 28, 28)
        self._draw_round(painter, self._btn_close, get_icon('close'), 16)

        x = start + MARGIN + 36 + 10
        width = self.width() - x - MARGIN - 28 - 10 - end
        self._draw_text(painter, self._place(x, top + 13, width, 20), name, 14, self._fg_color(), QFont.Weight.DemiBold)
        state = tile_text.fit(tuple(filter(None, states)), QFontMetrics(tile_text.text_font(13)), width)[0]
        self._draw_text(painter, self._place(x, top + 32, width, 19), state, 13, self._muted())

    def _button_colors(self, color: str | None, strong: bool = False, hovered: bool = False) -> tuple[QColor, QColor]:
        """(fill, text) of a button: a colour, or a grey that is stronger when it is the chosen one."""
        if color:
            shade, dark_text = readable(color)
            shade = QColor(shade)
            return QColor(hover_fill(shade)) if hovered else shade, QColor('#1e1e1e' if dark_text else '#ffffff')
        return self._fg_color((62 if strong else 26) + (18 if hovered else 0)), self._fg_color()

    def _draw_round(self, painter, rect: QRect, icon: str, pixels: int, flat=False, color: str | None = None):
        """A round button; a flat one lies on something that is grey already, and gets its circle under the mouse."""
        self._hot.append(rect)
        fill, ink = self._button_colors(color, hovered=rect == self._hovered)
        if flat and rect != self._hovered:
            fill = Qt.BrushStyle.NoBrush
        with self._press_feedback(painter, rect):
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(fill)
            painter.drawEllipse(rect)
            self._draw_icon(painter, rect, icon, pixels, ink)

    def _draw_button(self, painter, rect: QRect, icon: str, label: str, color: str | None = None, strong=False):
        """An icon with a label, which is below it in a tall button.

        A label that doesn't fit is left out; without an icon it is cut.
        """
        self._hot.append(rect)
        fill, ink = self._button_colors(color, strong, rect == self._hovered)
        with self._press_feedback(painter, rect):
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(fill)
            painter.drawRoundedRect(QRectF(rect), 10, 10)
            tall = rect.height() > _ONE_LINE
            icon_w = _ICON_W if icon and not tall else 0
            room = rect.width() - 8 - icon_w
            for pixels in (13, 12, 11):
                font = tile_text.text_font(pixels, QFont.Weight.DemiBold)
                width = QFontMetrics(font).horizontalAdvance(label)
                if width <= room:
                    break
            if width > room:
                label = '' if icon else QFontMetrics(font).elidedText(label, Qt.TextElideMode.ElideRight, room)
                width = QFontMetrics(font).horizontalAdvance(label)
            if not label:
                self._draw_icon(painter, rect, icon, 20, ink)
                return
            if icon and tall:
                middle = rect.center().y()
                self._draw_icon(painter, QRect(rect.x(), middle - 23, rect.width(), 24), icon, 22, ink)
                icon, rect = '', QRect(rect.x(), middle + 4, rect.width(), 18)
            start = rect.x() + (rect.width() - icon_w - width) / 2
            text_x, icon_x = (start, start + width + _ICON_W - 18) if is_rtl() else (start + icon_w, start)
            if icon:
                self._draw_icon(painter, QRect(int(icon_x), rect.y(), 18, rect.height()), icon, 18, ink)
            painter.setFont(font)
            painter.setPen(ink)
            painter.drawText(
                QRectF(text_x, rect.y(), width + 2, rect.height()),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignAbsolute,
                label,
            )

    def _draw_options(self, painter, area: QRect, options, chosen, color: str | None, word=str) -> list[tuple]:
        """Two columns that scroll with the wheel; a row that is cut off shows that there is more.

        Returns the (rect, option) of those in sight. The first time, that is where the chosen one is.
        """
        gap, height = 8, self.ROW - 8
        used = (len(options) + 1) // 2 * self.ROW - gap
        self._scroll_end = max(0, used - area.height())
        if self._scroll_to is None:
            row = options.index(chosen) // 2 if chosen in options else 0
            self._scroll = self._scroll_to = float(min(self._scroll_end, row * self.ROW))
        top = area.y() + max(0, area.height() - used) - self._scroll
        width = (area.width() - gap) // 2
        shown = []
        painter.save()
        painter.setClipRect(area)
        for i, option in enumerate(options):
            row, column = divmod(i, 2)
            x = area.x() + (column != is_rtl()) * (width + gap)
            rect = QRect(x, round(top + row * self.ROW), width, height)
            if rect.intersects(area):
                self._draw_button(
                    painter, rect, '', word(option), color if option == chosen else None, option == chosen
                )
                shown.append((rect.intersected(area), option))
        painter.restore()
        return shown

    def _draw_progress(self, painter, line: QRectF, part: float, color: str | None, mirrored: bool = False):
        """A slim line. Songs fill it from the left in every language."""
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._fg_color(50))
        painter.drawRoundedRect(line, 2.5, 2.5)
        done = QRectF(line)
        done.setWidth(max(5.0, line.width() * part))
        if mirrored:
            done.moveRight(line.right())
        painter.setBrush(QColor(color) if color else self._muted())
        painter.drawRoundedRect(done, 2.5, 2.5)

    # ── Sliders ──

    def close_morph(self):
        self._let_go()  # Escape, with the mouse still down
        super().close_morph()

    def _rest_grip(self, track: QRect) -> float:
        return 0.2 if self._hovered.contains(track) else 0.0

    def _draw_filled_slider(self, painter, name: str, track: QRect, color: str | None):
        shape, grown = self._held_track(name, track)
        done = QRectF(shape)
        done.setWidth(2 * KNOB + self._shown_part(name) * (shape.width() - 2 * KNOB))
        if is_rtl():
            done.moveRight(shape.right())
        fill, ink = self._button_colors(color, strong=True)
        whole, filled = QPainterPath(), QPainterPath()
        whole.addRoundedRect(shape, 10, 10)
        filled.addRoundedRect(done, 10, 10)
        painter.fillPath(whole, self._button_colors(None)[0])
        painter.fillPath(filled, fill)
        knob = QRectF(0, 0, 4 + 2 * grown, track.height() * (0.45 + 0.2 * grown))
        knob.moveCenter(QPointF(done.left() + KNOB if is_rtl() else done.right() - KNOB, done.center().y()))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(ink)
        painter.drawRoundedRect(knob, knob.width() / 2, knob.width() / 2)

    def _draw_row(self, painter, y: float, height: float, buttons, x: float = MARGIN) -> list[QRect]:
        """Buttons that fill the width from x on; each is (icon, label, colour, chosen). Returns their rects.

        The buttons are equally wide, or wider for wider labels where that doesn't fit. Where the labels don't all
        fit, only the chosen button keeps its own.
        """
        gap = 6 if len(buttons) > 4 else 8
        avail = self.width() - x - MARGIN - gap * (len(buttons) - 1)
        metrics = QFontMetrics(tile_text.text_font(12, QFont.Weight.DemiBold))
        icon_w = 0 if height > _ONE_LINE else _ICON_W
        widths = [metrics.horizontalAdvance(label) + 14 + (icon_w if icon else 0) for icon, label, *_ in buttons]
        if sum(widths) > avail and all(icon for icon, *_ in buttons):
            buttons = [(icon, label if chosen else '', color, chosen) for icon, label, color, chosen in buttons]
            widths = [width if chosen else 34 for width, (*_, chosen) in zip(widths, buttons, strict=True)]
        if sum(widths) > avail:
            widths = [width * avail / sum(widths) for width in widths]
        elif max(widths) * len(widths) <= avail:
            widths = [max(widths)] * len(widths)
        extra = (avail - sum(widths)) / len(widths)
        rects = []
        for width, (icon, label, color, chosen) in zip(widths, buttons, strict=True):
            rects.append(self._place(round(x), y, round(width + extra), height))
            self._draw_button(painter, rects[-1], icon, label, color, chosen)
            x += width + extra + gap
        return rects


_BOLD = QFont.Weight.DemiBold
_ICON_W = 18 + 6  # an icon in a button and the gap to its label
_ONE_LINE = 50  # a button higher than this has its label below the icon


# ─────────────────────────────────────────────────────────────────────────────


# A light says which it has in supported_color_modes; the others are 'onoff', 'brightness', 'color_temp' and 'white'.
_COLOUR_MODES = frozenset({'hs', 'xy', 'rgb', 'rgbw', 'rgbww'})
_WHITE = 0.08  # of the colours is white, for a light that has no warmth to go back to


class DimmerOverlay(CardOverlay):
    """A light's brightness, warmth and colour, a cover's position or a fan's speed.

    Only what the device can do is shown.
    """

    value_changed = pyqtSignal(str, object)  # 'level', 'warmth' or 'hue', and the value as Home Assistant wants it
    power_changed = pyqtSignal(bool)

    # Home Assistant still reports the old value for a moment, or those on the way to the new one.
    KEEP_OWN = 3000  # ms

    def __init__(self, parent=None):
        super().__init__(parent)
        self._text = "Dimmer"
        self._icon = ''
        self._type = 'switch'
        self._color = QColor("#FFD700")
        self._state_obj = {}
        self._on = False
        self._parts = {}  # what it can do: 0 to 1, or None when that isn't what it shows now
        self._kelvins = (2000, 6500)
        self._own = set()  # the parts the user has just set
        self._newer_state = False
        self._own_timer = QTimer(self)
        self._own_timer.setSingleShot(True)
        self._own_timer.setInterval(self.KEEP_OWN)
        self._own_timer.timeout.connect(self._release_own)
        self._tracks = {}
        self._btn_power = QRect()

    def _clear_rects(self):
        super()._clear_rects()
        self._tracks = {}
        self._btn_power = QRect()

    def start_morph(
        self,
        start_geo: QRect,
        target_geo: QRect,
        state: dict,
        text: str,
        tile_type: str = 'switch',
        color: QColor = None,
        base_color: QColor = None,
        icon: str = '',
    ):
        self._own_timer.stop()
        self._own = set()
        self._type = tile_type
        self._text = text
        self._icon = icon
        self._color = color or QColor("#FFD700")
        self._base_color = base_color or QColor("#2d2d2d")
        self._parts = {}
        self._state_obj = state
        self._show_state()
        self._rest_sliders()
        self._start_morph_animations(start_geo, target_geo)

    def _slider_parts(self) -> dict:
        return {**self._parts, self.sliding: self._held_at} if self.sliding else self._parts

    @property
    def _has_power(self) -> bool:
        return self._type != 'curtain'

    # ── State ──

    def update_state(self, state: dict):
        if state:
            self._state_obj, self._newer_state = state, True
            self._show_state()

    def _show_state(self):
        """What Home Assistant reports, except for what the user has just set."""
        parts = self._read(self._state_obj)
        self._own &= parts.keys()  # a device that went offline has none
        if self.sliding not in parts:
            self._let_go()
        with self._gliding():
            self._parts = {name: self._parts.get(name) if name in self._own else part for name, part in parts.items()}
        self._on = self._parts['level'] > 0 if 'level' in self._own else self._state_obj.get('state') == 'on'
        self.update()

    def _release_own(self):
        self._own = {self.sliding} - {''}
        if self._newer_state:  # else a slow device would be set back
            self._show_state()

    def _read(self, state_obj: dict) -> dict:
        state, attrs = state_obj.get('state'), state_obj.get('attributes') or {}
        if state in (None, 'unknown', 'unavailable'):
            return {}
        percent = tile_text.percent(self._type, attrs)
        if self._type == 'curtain':
            return {'level': float(state == 'open') if percent is None else percent / 100}
        if self._type == 'fan':
            return {'level': (percent or 0) / 100 if state == 'on' else 0.0} if 'percentage' in attrs else {}
        modes = set(attrs.get('supported_color_modes') or ('brightness',))
        parts = {}
        if modes != {'onoff'}:
            parts['level'] = (1.0 if percent is None else percent / 100) if state == 'on' else 0.0
        if 'color_temp' in modes:
            low, high = attrs.get('min_color_temp_kelvin') or 2000, attrs.get('max_color_temp_kelvin') or 6500
            self._kelvins = low, max(high, low + 1)
            kelvin = attrs.get('color_temp_kelvin')
            parts['warmth'] = kelvin and max(0.0, min(1.0, (kelvin - low) / (self._kelvins[1] - low)))
        if modes & _COLOUR_MODES:
            hue, saturation = attrs.get('hs_color') or (0, 0)
            white = self._white_part(parts)
            parts['hue'] = (
                (white + hue / 360 * (1 - white) if saturation > 5 else 0.0)
                if (attrs.get('color_mode') in _COLOUR_MODES)
                else None
            )
        return parts

    @staticmethod
    def _white_part(parts: dict) -> float:
        return 0.0 if 'warmth' in parts else _WHITE

    def _value(self, name: str):
        part = self._parts[name]
        if name == 'level':
            return round(part * 100)
        if name == 'warmth':
            low, high = self._kelvins
            return round(low + part * (high - low))
        return self._hue_at(part)

    def _hue_at(self, part: float) -> list:
        """[hue, saturation] as Home Assistant has them."""
        white = self._white_part(self._parts)
        return [round((part - white) / (1 - white) * 360), 100] if part >= white else [0, 0]

    def _hue_colour(self, part: float) -> QColor:
        hue, saturation = self._hue_at(part)
        return QColor.fromHsvF(hue / 360, saturation / 100, 1.0)

    def _warmth_colour(self, part: float) -> QColor:
        low, high = self._kelvins
        return white_of(low + part * (high - low))

    # ── Mouse ──

    def _on_press(self, pos: QPoint):
        if self._btn_power.contains(pos):
            self._own_timer.stop()
            self._own = set()
            self._on = not self._on
            if not self._on and 'level' in self._parts:
                with self._gliding():
                    self._parts = {**self._parts, 'level': 0.0}
            self.update()
            self.power_changed.emit(self._on)
            return
        name = next((name for name, track in self._tracks.items() if track.contains(pos)), None)
        if name:
            with self._gliding():
                self._hold_slider(name)
                self._slide_to(pos.x())

    def mouseMoveEvent(self, event):
        if self.sliding:
            self._slide_to(event.pos().x())
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self.sliding:
            self._let_go()
            self._hover_at(event.pos())

    def _slide_to(self, x: int):
        name = self.sliding
        self._held_at = part = self._part_at(self._tracks[name], x)
        step = (self._state_obj.get('attributes') or {}).get('percentage_step')
        if self._type == 'fan' and step:
            # Rounded down as Home Assistant does it: 67% of a fan with three speeds would be the third.
            part = min(100, int(round(part * 100 / step) * step + 1e-6)) / 100
        self._parts[name] = part
        self._own.add(name)
        other = {'warmth': 'hue', 'hue': 'warmth'}.get(name)
        if other in self._parts:  # a light is either white or coloured
            self._parts[other] = None
            self._own.add(other)
        self._on = self._parts[name] > 0 if name == 'level' else True
        self._newer_state = False
        self._own_timer.start()
        self.update()
        self.value_changed.emit(name, self._value(name))

    # ── Painting ──

    def _states(self) -> tuple:
        """('On · 62%', 'On')"""
        state = self._state_obj.get('state')
        if self._type == 'curtain' and state in ('open', 'closed') and self._parts:
            state = 'open' if self._parts['level'] > 0 else 'closed'
        elif self._has_power and state in ('on', 'off'):
            state = 'on' if self._on else 'off'
        word = tile_text.state_word(state)
        percent = round(self._parts.get('level', 0) * 100)
        return (f"{word} · {percent}%", word) if percent else (word,)

    def paintEvent(self, event):
        painter = self._begin()
        if painter is None:
            return
        power = self._has_power
        color = self._color.name() if power and self._on else None
        top = 0 if self._parts else (self.height() - 64) // 2  # the header alone is in the middle
        end = 0
        if power and self._state_obj.get('state') in ('on', 'off'):
            end = 36 + 12
            self._btn_power = self._place(self.width() - MARGIN - 28 - end, top + 14, 36, 36)
            self._draw_round(painter, self._btn_power, get_icon('power'), 20, color=color)
        state = ('on' if self._on else 'off') if power else self._state_obj.get('state', 'unknown')
        icon = self._icon or get_icon_for_type(self._type, state)
        self._draw_header(painter, icon, self._text, self._states(), color, end=end, top=top)
        self._draw_sliders(painter, lit=self._on or not power)
        painter.end()

    def _draw_sliders(self, painter, lit: bool):
        """The level on top, and thinner ones for the warmth and the colour below it."""
        room, gap = self.height() - HEADER_BOTTOM - 10 - MARGIN, 8
        extra = len(self._parts) - 1
        thin = 20 if extra == 2 else 32
        height = min(room - extra * (thin + gap), 64)
        y = self.height() - MARGIN - height - extra * (thin + gap)
        opacity = painter.opacity()
        for name, part in self._parts.items():
            track = self._place(MARGIN, y, self.width() - 2 * MARGIN, height if name == 'level' else thin)
            y += track.height() + gap
            self._tracks[name] = track.adjusted(0, -gap // 2, 0, gap // 2)
            self._hot.append(self._tracks[name])
            if name == 'level':
                self._draw_filled_slider(painter, name, track, self._color.name() if lit else None)
                continue
            colour_at = self._hue_colour if name == 'hue' else self._warmth_colour
            painter.setOpacity(opacity * (1 if lit else 0.4))
            self._draw_colour_slider(
                painter, name, track, colour_at, knob=lit and part is not None, outline=self._is_light_bg()
            )
            painter.setOpacity(opacity)


# ─────────────────────────────────────────────────────────────────────────────


# What a media player can do, as Home Assistant numbers it (MediaPlayerEntityFeature).
_PAUSE, _SET_VOLUME, _PREVIOUS, _NEXT, _TURN_ON = 1, 4, 16, 32, 128
_SELECT_SOURCE, _STOP, _PLAY = 2048, 4096, 16384


class SpeakerOverlay(DimmerOverlay):
    """A media player: its album cover, how far the song is, its controls, volume and sources.

    Without a cover, the moving light of its tile is in that place. Only what the player can do is shown.
    """

    command_requested = pyqtSignal(str, dict)  # a service of media_player and its data

    SMALL_COVER = 40

    def __init__(self, parent=None):
        super().__init__(parent)
        self._config = {}
        self._slot = 0
        self._cover = None
        self._cover_rect = QRect()
        self._light = {}
        self._frame = 0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._buttons = []  # (rect, what a click on it does)
        self._choosing = False  # a source, instead of the controls
        self._scroll_to = None  # None: to the source it plays now

    def _clear_rects(self):
        super()._clear_rects()
        self._buttons = []

    def start_morph(self, start_geo, target_geo, state, text, config=None, slot=0, cover=None, frame=0, **look):
        """`frame` is how far the light on the tile has moved: it goes on from there."""
        self._config, self._slot, self._cover, self._frame = config or {}, slot, cover, frame
        self._choosing = False
        super().start_morph(start_geo, target_geo, state, text, tile_type='media_player', **look)

    def set_cover(self, pixmap):
        self._cover = pixmap
        self._run_timer()
        self.update()

    # ── State ──

    @property
    def _state(self) -> str:
        return self._state_obj.get('state') or 'unknown'

    @property
    def _attrs(self) -> dict:
        return self._state_obj.get('attributes') or {}

    @property
    def _offline(self) -> bool:
        return self._state in ('unknown', 'unavailable')

    def _can(self, features: int) -> bool:
        return bool(int(self._attrs.get('supported_features') or 0) & features)

    def _show_state(self):
        super()._show_state()
        self._run_timer()

    def _read(self, state_obj: dict) -> dict:
        if self._offline or self._state == 'off' or not self._can(_SET_VOLUME):
            return {}
        return {'level': self._attrs.get('volume_level') or 0.0}

    def _value(self, name: str) -> float:
        return round(self._parts[name], 2)

    def _states(self) -> tuple:
        title, artist = self._attrs.get('media_title'), self._attrs.get('media_artist')
        if title and self._state in ('playing', 'paused', 'buffering'):
            return (f"{title} · {artist}", title) if artist else (title,)
        return (tile_text.state_word(self._state),)

    def _progress(self) -> float | None:
        """0 to 1: how far the song is. Home Assistant only says where it was at some moment."""
        try:
            length, at = float(self._attrs['media_duration']), float(self._attrs['media_position'])
            if self._state == 'playing':
                since = datetime.fromisoformat(self._attrs['media_position_updated_at'])
                at += (datetime.now(timezone.utc) - since).total_seconds()
        except (KeyError, TypeError, ValueError):
            return None
        known = length > 0 and self._state in ('playing', 'paused', 'buffering')
        return max(0.0, min(1.0, at / length)) if known else None

    # ── Movement ──

    def _shown_cover(self):
        """The album cover, when the tile shows it too; the last one stays in memory after the music stopped."""
        on = state_tone('media_player', self._state) == 'on'
        wanted = on and self._attrs.get('entity_picture') and self._config.get('show_album_art', True)
        return self._cover if wanted and self._cover is not None and not self._cover.isNull() else None

    def _light_moves(self) -> bool:
        still = self._offline or self._shown_cover() is not None or not self._config.get('animated_bg', True)
        return motion.decorate and not still

    def _run_timer(self):
        moves = self._light_moves()
        if self.isVisible() and (moves or (self._state == 'playing' and self._progress() is not None)):
            self._timer.start(33 if moves else 1000)
        else:
            self._timer.stop()

    def _tick(self):
        if not self.isVisible():
            self._timer.stop()
        self._frame += 1
        if self._light_moves() and self._frame % 30:
            self.update(self._cover_rect)
        else:
            self.update()  # the song moves on too

    def showEvent(self, event):
        super().showEvent(event)
        self._run_timer()

    # ── Mouse ──

    def _on_press(self, pos: QPoint):
        for rect, action in self._buttons:
            if rect.contains(pos):
                action()
                return
        super()._on_press(pos)

    def mouseReleaseEvent(self, event):
        self._send_volume()
        super().mouseReleaseEvent(event)

    def close_morph(self):
        self._send_volume()  # Escape, with the mouse still down
        super().close_morph()

    def _send_volume(self):
        if self.sliding:
            self.command_requested.emit('volume_set', {'volume_level': self._value('level')})

    def wheelEvent(self, event):
        if self._choosing and self._scroll_to is not None:
            self._scroll_by(event, self.ROW)
        event.accept()

    def go_back(self):
        if self._choosing:
            self._choose(False)
        else:
            super().go_back()

    def _choose(self, choosing: bool):
        self._scroll_anim.stop()
        self._choosing, self._scroll_to = choosing, None
        self.update()

    def _select_source(self, source: str):
        self._choose(False)
        self.command_requested.emit('select_source', {'source': source})

    # ── Painting ──

    def paintEvent(self, event):
        painter = self._begin()
        if painter is None:
            return
        icon = self._icon or get_icon('speaker')
        if self._offline:
            self._draw_header(painter, icon, self._text, self._states(), top=(self.height() - 64) // 2)
            painter.end()
            return
        top, bottom = 10, self.height() - 10
        side = min(bottom - top, self.width() - 236)
        if side >= 100:  # beside the controls, as high as the card
            song = x = 10 + side + 14
            self._cover_rect = self._place(10, top, side, bottom - top)
        else:
            x, song = MARGIN, MARGIN + self.SMALL_COVER + 10
            self._cover_rect = self._place(MARGIN, top, self.SMALL_COVER, self.SMALL_COVER)
        self._draw_cover(painter, icon)
        self._draw_song(painter, song, top)
        if self._choosing:
            self._draw_sources(painter, self._place(x, top + 50, self.width() - x - MARGIN, bottom - top - 50))
        else:
            self._draw_controls(painter, x, bottom)
        painter.end()

    def _draw_cover(self, painter, icon: str):
        rect, cover = self._cover_rect, self._shown_cover()
        if cover is not None:
            self._draw_picture(painter, rect, cover, 8)
            return
        seed = light_seed(self._state_obj, self._slot)
        if self._light.get('seed') != seed:
            self._light = BackgroundGenerator.generate_layers(rect.width(), rect.height(), seed=seed)
        frame = self._frame if self._config.get('animated_bg', True) else seed % 1000
        light = BackgroundGenerator.render_frame(rect.width(), rect.height(), self._light, frame)
        self._draw_picture(painter, rect, light, 8)
        self._draw_icon(painter, rect, icon, 24 if rect.width() == self.SMALL_COVER else 48, QColor(255, 255, 255, 230))

    def _draw_song(self, painter, x: float, top: float):
        """The player's name and what it plays, and the button to close the card, or to go back to the controls."""
        corner = self._place(self.width() - MARGIN - 28, top + 4, 28, 28)
        if self._choosing:
            self._buttons.append((corner, partial(self._choose, False)))
            self._draw_round(painter, corner, get_icon('arrow-right' if is_rtl() else 'arrow-left'), 16)
        else:
            self._btn_close = corner
            self._draw_round(painter, corner, get_icon('close'), 16)
        width = self.width() - x - MARGIN - 28 - 8
        self._draw_text(painter, self._place(x, top - 1, width, 20), self._text, 14, self._fg_color(), _BOLD)
        song = tile_text.fit(self._states(), QFontMetrics(tile_text.text_font(13)), width)[0]
        self._draw_text(painter, self._place(x, top + 18, width, 19), song, 13, self._muted())

    def _playing_color(self) -> str | None:
        """Paused is grey here, to tell it from playing; the tile has only one look for both."""
        return self._color.name() if self._state in ('playing', 'buffering', 'on') else None

    def _controls(self) -> list:
        """(icon, service) of what can be pressed now; previous is on the left in every language."""
        active = self._state in ('playing', 'paused', 'buffering', 'on')
        controls = [('skip-previous', 'media_previous_track')] if active and self._can(_PREVIOUS) else []
        if self._state in ('playing', 'buffering'):
            if self._can(_PAUSE | _STOP):
                pause = self._can(_PAUSE)
                controls.append(('pause', 'media_pause') if pause else ('stop', 'media_stop'))
        elif self._state == 'off' and self._can(_TURN_ON):
            controls.append(('power', 'turn_on'))
        elif self._can(_PLAY):
            controls.append(('play', 'media_play'))
        if active and self._can(_NEXT):
            controls.append(('skip-next', 'media_next_track'))
        return controls[::-1] if is_rtl() else controls

    def _draw_controls(self, painter, x: float, bottom: float):
        """From the bottom up: the volume, the buttons and how far the song is."""
        color, width = self._playing_color(), self.width() - x - MARGIN
        controls = self._controls()
        sources = self._can(_SELECT_SOURCE) and self._attrs.get('source_list')
        if 'level' in self._parts:
            height = 32 if controls or sources else 56
            bottom -= height
            volume = 'volume-off' if self._attrs.get('is_volume_muted') else 'volume-high'
            self._draw_icon(painter, self._place(x, bottom, 24, height), get_icon(volume), 20, self._muted())
            track = self._place(x + 32, bottom, width - 32, height)
            self._tracks['level'] = track
            self._hot.append(track)
            self._draw_filled_slider(painter, 'level', track, color)
            bottom -= 12
        actions = [partial(self.command_requested.emit, service, {}) for _, service in controls]
        row = []
        for icon, service in controls:
            main = 'track' not in service
            row.append((get_icon(icon), '', color if main else None, main))
        if sources:
            actions.append(partial(self._choose, True))
            row.append((get_icon('login-variant'), '', None, False))
        if row:
            bottom -= 36
            self._buttons += zip(self._draw_row(painter, bottom, 36, row, x=x), actions, strict=True)
            bottom -= 11
        progress = self._progress()
        if progress is not None:
            line = QRectF(self._place(x, bottom - 5, width, 5))
            self._draw_progress(painter, line, progress, color)

    def _draw_sources(self, painter, area: QRect):
        sources, playing = self._attrs.get('source_list') or [], self._attrs.get('source')
        for rect, source in self._draw_options(painter, area, sources, playing, self._playing_color()):
            self._buttons.append((rect, partial(self._select_source, source)))


# ─────────────────────────────────────────────────────────────────────────────


_HVAC_MODE_ICONS = {
    'cool': 'snowflake',
    'heat': 'fire',
    'off': 'power',
    'auto': 'thermostat-auto',
    'dry': 'water-percent',
    'fan_only': 'fan',
    'heat_cool': 'sun-snowflake-variant',
}
_FAN_WORDS = {
    'auto': 'overlay.climate.auto',
    'low': 'overlay.climate.fan_low',
    'medium': 'overlay.climate.fan_medium',
    'mid': 'overlay.climate.fan_medium',
    'middle': 'overlay.climate.fan_medium',
    'high': 'overlay.climate.fan_high',
}


class StepperOverlay(CardOverlay):
    """A card for something with a value: - and + around it, beside the close button."""

    value_changed = pyqtSignal(tuple)  # one value, or the lowest and the highest

    # After a press, Home Assistant still reports the old target for a moment.
    KEEP_OWN_TARGET = 3000  # ms

    def __init__(self, parent=None):
        super().__init__(parent)
        self._targets = ()
        self._reported_targets = None  # what came in while the own target was kept
        self._own_target_timer = QTimer(self)
        self._own_target_timer.setSingleShot(True)
        self._own_target_timer.setInterval(self.KEEP_OWN_TARGET)
        self._own_target_timer.timeout.connect(self._show_reported_targets)
        self._low, self._high, self._step = 5.0, 35.0, 0.5
        self._btn_minus_click = QRect()
        self._btn_plus_click = QRect()

    def _clear_rects(self):
        super()._clear_rects()
        self._btn_minus_click = QRect()
        self._btn_plus_click = QRect()

    def _start_with(self, targets: tuple):
        self._own_target_timer.stop()
        self._targets, self._reported_targets = tuple(targets), None

    def _report_targets(self, targets: tuple):
        self._reported_targets = tuple(targets)
        if not self._own_target_timer.isActive():
            self._show_reported_targets()

    def _show_reported_targets(self):
        """Home Assistant can have rounded or refused what was set."""
        if self._reported_targets is not None:
            self._targets, self._reported_targets = self._reported_targets, None
            self.update()

    def _set_targets(self, targets: tuple):
        """What the user chose; it is shown until Home Assistant has had time to take it."""
        self._targets, self._reported_targets = targets, None
        self._own_target_timer.start()
        self.update()

    def adjust(self, delta: float):
        """Move the target; a range moves as a whole."""
        if not self._targets:
            return
        delta = max(self._low - self._targets[0], min(self._high - self._targets[-1], delta))
        if abs(delta) > 1e-9:
            self._set_targets(tuple(round(target + delta, 6) for target in self._targets))
            self.value_changed.emit(self._targets)

    def _on_press(self, pos: QPoint):
        if self._btn_minus_click.contains(pos):
            self.adjust(-self._step)
        elif self._btn_plus_click.contains(pos):
            self.adjust(self._step)

    def _target_text(self) -> str:
        raise NotImplementedError

    def _widest_target(self) -> str:
        """As wide as the target can get: the buttons and the name stay where they are while it changes."""
        raise NotImplementedError

    def _draw_stepper(self, painter, top: int) -> int:
        """- target + beside the close button; returns the room it takes. Nothing while there is no target."""
        text, size = self._target_text(), 36
        if not text:
            return 0
        widest = self._widest_target()
        font = tile_text.text_font(tile_text.fit_large((widest,), self.width() - 280, 24)[1] or 20)
        width = 2 * size + 4 + QFontMetrics(font).horizontalAdvance(widest)
        block = self._place(self.width() - MARGIN - 28 - 12 - width, top + 14, width, size)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._button_colors(None)[0])
        painter.drawRoundedRect(QRectF(block), size / 2, size / 2)
        self._btn_minus_click = QRect(block.x(), block.y(), size, size)
        self._btn_plus_click = QRect(block.right() + 1 - size, block.y(), size, size)
        self._draw_round(painter, self._btn_minus_click, get_icon('minus'), 20, flat=True)
        self._draw_round(painter, self._btn_plus_click, get_icon('plus'), 20, flat=True)
        painter.setFont(font)
        painter.setPen(self._fg_color())
        painter.drawText(block, Qt.AlignmentFlag.AlignCenter, text)
        return width + 12


# ─────────────────────────────────────────────────────────────────────────────


class NumberOverlay(StepperOverlay):
    """A number: its value with - and +, and a slider. Sliding only counts when the mouse is let go."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._text = ''
        self._icon = ''
        self._color = QColor("#0078d4")
        self._state_obj = {}
        self._temperature_unit_preference = 'celsius'
        self._slider = QRect()

    def _clear_rects(self):
        super()._clear_rects()
        self._slider = QRect()

    def set_temperature_unit_preference(self, preference: str):
        self._temperature_unit_preference = preference

    def update_state(self, state: dict):
        if state:
            self._report_targets(self._read(state))
            self.update()

    def _read(self, state: dict) -> tuple:
        """The range, and the value when it has one."""
        self._state_obj = state
        attrs = state.get('attributes') or {}
        try:
            self._low, self._high = float(attrs.get('min', 0.0)), float(attrs.get('max', 100.0))
            self._step = float(attrs.get('step', 1.0)) or 1.0
            value = float(state.get('state'))
        except (TypeError, ValueError):
            return ()
        return (value,) if math.isfinite(value) else ()

    def start_morph(
        self,
        start_geo: QRect,
        target_geo: QRect,
        state: dict,
        text: str,
        icon: str = '',
        color: QColor = None,
        base_color: QColor = None,
    ):
        self._start_with(self._read(state))
        self._text, self._icon = text, icon
        self._color = color or QColor("#0078d4")
        self._base_color = base_color or QColor("#2d2d2d")
        self._rest_sliders()
        self._start_morph_animations(start_geo, target_geo)

    def _show_reported_targets(self):
        if not self.sliding:  # it would pull the slider out from under the mouse
            with self._gliding():
                super()._show_reported_targets()

    def _slider_parts(self) -> dict:
        if not self._targets:
            return {}
        span = self._high - self._low
        part = max(0.0, min(1.0, (self._targets[0] - self._low) / span)) if span > 0 else 1.0
        return {'value': self._held_at if self.sliding else part}

    # ── Mouse ──

    def _on_press(self, pos: QPoint):
        with self._gliding():
            if self._slider.contains(pos):
                self._hold_slider('value')
                self._slide_to(pos.x())
            else:
                super()._on_press(pos)

    def mouseMoveEvent(self, event):
        if self.sliding:
            self._slide_to(event.pos().x())
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self.sliding:
            self._let_go()
            self._hover_at(event.pos())
            self.value_changed.emit(self._targets)

    def _slide_to(self, x: int):
        self._held_at = part = self._part_at(self._slider, x)
        steps = round(part * (self._high - self._low) / self._step)
        # The highest value can lie between two steps.
        value = self._high if part >= 1.0 else min(self._high, self._low + steps * self._step)
        self._set_targets((round(value, 6),))

    # ── Painting ──

    def _in_words(self, value: float) -> str:
        return tile_text.number_text(value, self._state_obj.get('attributes') or {}, self._temperature_unit_preference)

    def _target_text(self) -> str:
        # A long unit is only in the line below the name.
        return tile_text.split_unit(self._in_words(self._targets[0]))[0] if self._targets else ''

    def _widest_target(self) -> str:
        ends = (
            tile_text.split_unit(self._in_words(value))[0]
            for value in (self._low, self._low + self._step, self._high - self._step, self._high)
        )
        return max((re.sub(r'\d', '0', end) for end in ends), key=len)

    def paintEvent(self, event):
        painter = self._begin()
        if painter is None:
            return
        if self._targets:
            low, unit = tile_text.split_unit(self._in_words(self._low))
            states = (f"{low if unit else self._in_words(self._low)} – {self._in_words(self._high)}",)
        else:
            states = (tile_text.state_word(str(self._state_obj.get('state', 'unknown'))),)
        top = 0 if self._targets else (self.height() - 64) // 2  # the header alone is in the middle
        taken = self._draw_stepper(painter, top)
        self._draw_header(painter, self._icon, self._text, states, end=taken, top=top)
        if self._targets:
            self._draw_slider(painter)
        painter.end()

    def _draw_slider(self, painter):
        height = min(self.height() - HEADER_BOTTOM - 10 - MARGIN, 64)
        self._slider = track = self._place(MARGIN, self.height() - MARGIN - height, self.width() - 2 * MARGIN, height)
        self._hot.append(track)
        self._draw_filled_slider(painter, 'value', track, self._color.name())


# ─────────────────────────────────────────────────────────────────────────────


class ClimateOverlay(StepperOverlay):
    """A thermostat: the room, the target with - and +, the modes and, where it has them, the fan speeds."""

    mode_changed = pyqtSignal(str)  # HVAC mode
    fan_changed = pyqtSignal(str)  # Fan mode

    def __init__(self, parent=None):
        super().__init__(parent)
        self._text = "Climate"
        self._color = QColor("#EA4335")
        self._own_color = False  # _color for everything, instead of one for heating and one for cooling

        self._display_temp_unit = 'C'
        self._state_obj = {}
        self._current_hvac_mode = 'off'
        self._current_fan_mode = ''
        self._hvac_modes = []
        self._fan_modes = []

        self._mode_btns = []
        self._fan_btns = []

    def _clear_rects(self):
        super()._clear_rects()
        self._mode_btns = []
        self._fan_btns = []

    def configure_temperature_range(
        self, min_temp: float, max_temp: float, step: float, display_unit: str | None = None
    ):
        self._low, self._high = min_temp, max_temp
        self._step = step if step and step > 0 else 0.5
        if display_unit:
            self._display_temp_unit = display_unit

    def update_state(self, current_state: dict, targets: tuple | None = None):
        """What the thermostat reports, and its target(s) in the unit shown: none, one, or lowest and highest."""
        if not current_state:
            return
        attrs = current_state.get('attributes') or {}
        self._state_obj = current_state
        self._current_hvac_mode = current_state.get('state', 'off')
        self._current_fan_mode = attrs.get('fan_mode') or ''
        self._hvac_modes = attrs.get('hvac_modes') or []
        self._fan_modes = attrs.get('fan_modes') or []
        if targets is not None:
            self._report_targets(targets)
        self.update()

    def start_morph(
        self,
        start_geo: QRect,
        target_geo: QRect,
        targets: tuple,
        text: str,
        color: QColor = None,
        base_color: QColor = None,
        current_state: dict | None = None,
        own_color: bool = False,
    ):
        self._start_with(targets)
        self._state_obj, self._hvac_modes, self._fan_modes = {}, [], []
        self._current_hvac_mode, self._current_fan_mode = 'off', ''
        self.update_state(current_state or {})
        self._text = text
        self._color = color or QColor("#EA4335")
        self._own_color = own_color
        self._base_color = base_color or QColor("#2d2d2d")
        self._start_morph_animations(start_geo, target_geo)

    def _on_press(self, pos: QPoint):
        super()._on_press(pos)
        for rect, mode in self._mode_btns:
            if rect.contains(pos):
                self._current_hvac_mode = mode
                self._own_target_timer.stop()  # each mode can have its own target
                self.mode_changed.emit(mode)
        for rect, mode in self._fan_btns:
            if rect.contains(pos):
                self._current_fan_mode = mode
                self.fan_changed.emit(mode)
        self.update()

    def _target_text(self) -> str:
        return '–'.join(f"{target:.1f}".removesuffix('.0') for target in self._targets) + '°' if self._targets else ''

    def paintEvent(self, event):
        painter = self._begin()
        if painter is None:
            return
        state = {**self._state_obj, 'state': self._current_hvac_mode}
        activity = tile_text.climate_activity(state)
        icon = {'heating': Icons.FIRE, 'cooling': Icons.SNOWFLAKE}.get(activity, Icons.THERMOMETER)
        modes = [self._mode_button(mode) for mode in self._hvac_modes]
        if self._hvac_modes == [self._current_hvac_mode]:
            modes = []  # nothing to choose from
        fans = [self._fan_button(mode) for mode in self._fan_modes]
        rows = [row for row in (modes, fans) if row]
        top = 0 if rows else (self.height() - 64) // 2  # the header alone is in the middle
        taken = self._draw_stepper(painter, top)
        states = tile_text.climate_card_text(state, self._target_text(), self._display_temp_unit)
        color = self._color.name() if self._own_color and activity != 'off' else TONE_COLOURS.get(activity)
        self._draw_header(painter, icon, self._text, states, color, end=taken, top=top)

        gap = 8
        room = self.height() - HEADER_BOTTOM - 10 - MARGIN - gap * (len(rows) - 1)
        height = min(room / len(rows), 64 if rows == [modes] else 44) if rows else 0
        y = self.height() - MARGIN - len(rows) * height - gap * (len(rows) - 1)
        if modes:
            self._mode_btns = list(zip(self._draw_row(painter, y, height, modes), self._hvac_modes, strict=True))
            y += height + gap
        if fans:
            self._draw_icon(painter, self._place(MARGIN, y, 24, height), Icons.FAN, 20, self._muted())
            rects = self._draw_row(painter, y, height, fans, x=MARGIN + 24 + 8)
            self._fan_btns = list(zip(rects, self._fan_modes, strict=True))
        painter.end()

    def _widest_target(self) -> str:
        degrees = '0' * max(2, len(str(int(self._high)))) + '.0'
        return '–'.join([degrees] * len(self._targets)) + '°'

    def _mode_button(self, mode: str) -> tuple:
        chosen = mode == self._current_hvac_mode
        known = mode in _HVAC_MODE_ICONS
        key = 'tile_state.off' if mode == 'off' else f'overlay.climate.{mode}'
        color = None if mode == 'off' else self._color.name()
        if not self._own_color:
            color = {'heat': TONE_COLOURS['heating'], 'cool': TONE_COLOURS['cooling']}.get(mode, color)
        icon = get_icon(_HVAC_MODE_ICONS.get(mode, 'help-circle-outline'))
        return icon, t(key) if known else tile_text.state_word(mode), color if chosen else None, chosen

    def _fan_button(self, mode: str) -> tuple:
        key, chosen = _FAN_WORDS.get(mode.lower()), mode == self._current_fan_mode
        color = self._mode_button(self._current_hvac_mode)[2] if chosen else None  # one colour for all that is chosen
        return '', t(key) if key else tile_text.state_word(mode), color, chosen


# ─────────────────────────────────────────────────────────────────────────────


_MODE_ICONS = {
    'off': 'power',
    'on': 'check',
    'normal': 'water-percent',
    'eco': 'leaf',
    'away': 'home-export-outline',
    'boost': 'rocket-launch',
    'comfort': 'sofa',
    'home': 'home',
    'sleep': 'power-sleep',
    'auto': 'refresh-auto',
    'baby': 'baby-carriage',
    'electric': 'lightning-bolt',
    'performance': 'speedometer',
    'high_demand': 'fire',
    'heat_pump': 'heat-pump',
    'gas': 'gas-burner',
}


class ApplianceOverlay(StepperOverlay):
    """A humidifier or a water heater: what it measures, the target with - and +, and its modes."""

    commands_requested = pyqtSignal(list)  # [(service, data), …], one after the other
    _send_timer = None  # a card hides itself while it is being made

    def __init__(self, parent=None):
        super().__init__(parent)
        self._kind, self._text, self._preference, self._state_obj = 'humidifier', '', '', {}
        self._reading = appliance.read(self._kind, {}, '')
        self._mode = ''
        self._mode_btns = []
        # A few quick presses count as one change.
        self._send_timer = QTimer(self)
        self._send_timer.setSingleShot(True)
        self._send_timer.setInterval(300)
        self._send_timer.timeout.connect(self._send_target)
        self.value_changed.connect(self._send_timer.start)

    def _clear_rects(self):
        super()._clear_rects()
        self._mode_btns = []

    def update_state(self, state: dict):
        self._read(state)
        self._report_targets(self._targets_of(self._reading))
        self.update()

    def _read(self, state: dict):
        self._state_obj = state
        self._reading = appliance.read(self._kind, state, self._preference)
        self._mode = self._reading.mode
        self._low, self._high, self._step = self._reading.low, self._reading.high, self._reading.step

    @staticmethod
    def _targets_of(reading) -> tuple:
        return (reading.target,) if reading.settable and reading.target is not None else ()

    def start_morph(self, start_geo, target_geo, state, text, kind, preference='', color=None, base_color=None):
        self._kind, self._text, self._preference = kind, text, preference
        self._read(state)
        self._start_with(self._targets_of(self._reading))
        self._color, self._base_color = QColor(color or '#0078d4'), QColor(base_color or '#2d2d2d')
        self._start_morph_animations(start_geo, target_geo)

    def hideEvent(self, event):
        if self._send_timer and self._send_timer.isActive():
            self._send_target()  # a press just before closing
        super().hideEvent(event)

    def _send_target(self):
        self._send_timer.stop()
        call = appliance.target_call(self._kind, self._state_obj, self._targets[0], self._preference)
        self.commands_requested.emit([call])

    def _on_press(self, pos: QPoint):
        super()._on_press(pos)
        mode = next((mode for rect, mode in self._mode_btns if rect.contains(pos)), None)
        if mode is None:
            return
        if self._send_timer.isActive():
            self._send_target()
        self._mode = mode
        self._own_target_timer.stop()  # each mode can have its own target
        self.commands_requested.emit(appliance.mode_calls(self._kind, self._reading, mode))
        self.update()

    def _target_text(self) -> str:
        return self._reading.text(self._targets[0]) if self._targets else ''

    def _widest_target(self) -> str:
        whole = float(self._step).is_integer() and float(self._low).is_integer()
        return '0' * len(str(int(self._high))) + ('' if whole else '.0') + self._reading.unit

    def paintEvent(self, event):
        painter = self._begin()
        if painter is None:
            return
        rows = self._mode_rows()
        top = 0 if rows else (self.height() - 64) // 2  # the header alone is in the middle
        taken = self._draw_stepper(painter, top)
        reading = self._reading
        icon = get_icon_for_type(self._kind, reading.activity)
        color = self._colour_of(self._kind, reading.activity)
        self._draw_header(painter, icon, self._text, reading.card_states(), color, end=taken, top=top)
        if rows:
            gap = 8
            room = self.height() - HEADER_BOTTOM - 10 - MARGIN - gap * (len(rows) - 1)
            height = min(room / len(rows), 64 if len(rows) == 1 else 44)
            y = self.height() - MARGIN - len(rows) * height - gap * (len(rows) - 1)
            for row in rows:
                rects = self._draw_row(painter, y, height, [self._mode_button(mode) for mode in row])
                self._mode_btns += zip(rects, row, strict=True)
                y += height + gap
        painter.end()

    def _mode_rows(self) -> list[tuple]:
        modes = self._reading.modes
        if modes in ((), (self._mode,)):
            return []  # nothing to choose from
        half = (len(modes) + 1) // 2
        return [modes] if len(modes) <= 5 else [modes[:half], modes[half:]]

    def _mode_button(self, mode: str) -> tuple:
        chosen = mode == self._mode
        color = self._color.name() if chosen and mode != 'off' else None
        # A label can only make way for an icon that says the same.
        icons = _MODE_ICONS if all(mode in _MODE_ICONS for mode in self._reading.modes) else {}
        icon = get_icon(icons[mode]) if icons else ''
        return icon, tile_text.option_word(mode), color, chosen


class SelectOverlay(CardOverlay):
    """The options of a dropdown."""

    commands_requested = pyqtSignal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._text, self._chosen, self._options = '', '', []
        self._option_btns = []

    def _clear_rects(self):
        super()._clear_rects()
        self._option_btns = []

    def update_state(self, state: dict):
        self._chosen = state.get('state') or 'unknown'
        self._options = (state.get('attributes') or {}).get('options') or []
        self.update()

    def start_morph(self, start_geo, target_geo, state, text, kind='', preference='', color=None, base_color=None):
        self._text = text
        self._color, self._base_color = QColor(color or '#0078d4'), QColor(base_color or '#2d2d2d')
        self._scroll_anim.stop()
        self._scroll_to = None  # to the chosen one
        self.update_state(state)
        self._start_morph_animations(start_geo, target_geo)

    def wheelEvent(self, event):
        if self._scroll_to is not None:
            self._scroll_by(event, self.ROW)
        event.accept()

    def _on_press(self, pos: QPoint):
        option = next((option for rect, option in self._option_btns if rect.contains(pos)), None)
        if option is not None:
            self._chosen = option
            self.commands_requested.emit([('select_option', {'option': option})])
            self.update()

    def paintEvent(self, event):
        painter = self._begin()
        if painter is None:
            return
        word = tile_text.option_word
        self._draw_header(painter, get_icon_for_type('select', ''), self._text, (word(self._chosen),))
        area = self.rect().adjusted(MARGIN, HEADER_BOTTOM + 6, -MARGIN, -MARGIN)
        color = self._color.name()
        self._option_btns = self._draw_options(painter, area, self._options, self._chosen, color, word)
        painter.end()


class TimerOverlay(CardOverlay):
    """A timer: what is left of it, and buttons to start, pause and cancel it."""

    commands_requested = pyqtSignal(list)
    _timer = None  # a card hides itself while it is being made

    def __init__(self, parent=None):
        super().__init__(parent)
        self._text, self._state, self._attributes = '', 'idle', {}
        self._buttons = []  # (rect, service)
        self._timer = QTimer(self)  # until another second shows
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._tick)

    def _clear_rects(self):
        super()._clear_rects()
        self._buttons = []

    def update_state(self, state: dict):
        self._state, self._attributes = state.get('state') or 'unknown', state.get('attributes') or {}
        self._tick()

    def start_morph(self, start_geo, target_geo, state, text, kind='', preference='', color=None, base_color=None):
        self._text = text
        self._color, self._base_color = QColor(color or '#0078d4'), QColor(base_color or '#2d2d2d')
        self._start_morph_animations(start_geo, target_geo)
        self.update_state(state)

    def hideEvent(self, event):
        if self._timer:
            self._timer.stop()
        super().hideEvent(event)

    def _tick(self):
        self.update()
        wait = timer_text.next_change(self._state, self._attributes, calendar_text.local_now())
        if wait is None or not self.isVisible():
            self._timer.stop()
        else:
            self._timer.start(wait)

    def _on_press(self, pos: QPoint):
        service = next((service for rect, service in self._buttons if rect.contains(pos)), None)
        if service:
            self.commands_requested.emit([(service, {})])

    def _controls(self) -> list[tuple]:
        """(icon, label, colour, chosen, service)"""
        color = self._color.name()
        cancel = (get_icon('close'), t('notification_banner.cancel'), None, False, 'cancel')
        if self._state == 'active':
            return [(get_icon('pause'), t('overlay.robot.pause_btn'), color, False, 'pause'), cancel]
        if self._state == 'paused':
            return [(get_icon('play'), t('overlay.printer.resume_btn'), color, False, 'start'), cancel]
        return [(get_icon('play'), t('overlay.robot.start_btn'), color, False, 'start')]

    def paintEvent(self, event):
        painter = self._begin()
        if painter is None:
            return
        left = timer_text.countdown(self._state, self._attributes, calendar_text.local_now())
        font = tile_text.text_font(24, _BOLD)
        width = QFontMetrics(font).horizontalAdvance(re.sub(r'\d', '0', left.time)) + 2
        painter.setFont(font)
        painter.setPen(self._fg_color())
        beside = self._place(self.width() - MARGIN - 28 - 14 - width, 14, width, 36)
        painter.drawText(beside, Qt.AlignmentFlag.AlignCenter, left.time)
        icon, color = get_icon_for_type('timer', self._state), self._colour_of('timer', self._state)
        self._draw_header(painter, icon, self._text, left.note, color, end=width + 14)

        height, bottom = 44, self.height() - MARGIN
        if left.part is None:
            y = (HEADER_BOTTOM + bottom - height) / 2
        else:
            y = bottom - height
            line = QRectF(self._place(MARGIN, (HEADER_BOTTOM + y - 5) / 2 + 2, self.width() - 2 * MARGIN, 5))
            self._draw_progress(painter, line, left.part, color, mirrored=is_rtl())
        controls = self._controls()
        rects = self._draw_row(painter, y, height, [control[:4] for control in controls])
        self._buttons = [(rect, control[4]) for rect, control in zip(rects, controls, strict=True)]
        painter.end()


# ─────────────────────────────────────────────────────────────────────────────


class PrinterOverlay(CardOverlay):
    """A 3D printer: its camera, how far the print is, the temperatures, and pause and stop."""

    action_requested = pyqtSignal(str)  # 'pause', 'resume', 'stop'

    def __init__(self, parent=None):
        super().__init__(parent)
        self._text = "3D Printer"
        self._color = QColor("#FF6D00")

        self._state = "unknown"
        self._hotend_actual = None
        self._hotend_target = None
        self._bed_actual = None
        self._bed_target = None
        self._progress = 0.0
        self._time_remaining = ""
        self._camera_pixmap = None
        self._temperature_unit_preference = "celsius"
        self._printer_source_unit = None
        self._can_pause = self._can_stop = True

        self._btn_pause = QRect()
        self._btn_stop = QRect()

        self._confirm_stop_mode = False
        self._confirm_timer = QTimer(self)
        self._confirm_timer.setSingleShot(True)
        self._confirm_timer.setInterval(3000)
        self._confirm_timer.timeout.connect(self._reset_confirm_mode)

    def _clear_rects(self):
        super()._clear_rects()
        self._btn_pause = QRect()
        self._btn_stop = QRect()

    def configure_actions(self, can_pause: bool, can_stop: bool):
        """Whether this printer has something to press for pausing and stopping."""
        self._can_pause, self._can_stop = can_pause, can_stop

    def _is_active_state(self) -> bool:
        return tile_text.printer_state(self._state) in ('printing', 'heating', 'preparing', 'paused')

    def _reset_confirm_mode(self):
        self._confirm_stop_mode = False
        self.update()

    def update_state(self, current_state: dict):
        self._state = current_state.get('state', 'unknown')
        attrs = current_state.get('attributes', {})

        def number(key):
            try:
                return float(attrs.get(key))
            except (ValueError, TypeError):
                return None

        self._hotend_actual = number('hotend_actual')
        self._hotend_target = number('hotend_target')
        self._bed_actual = number('bed_actual')
        self._bed_target = number('bed_target')
        self._printer_source_unit = attrs.get('temperature_unit')
        self._progress = number('progress') or 0.0
        self._time_remaining = str(attrs.get('time_remaining') or '')
        self.update()

    def set_camera_pixmap(self, pixmap):
        self._camera_pixmap = pixmap
        self.update()

    def set_temperature_unit_preference(self, preference: str):
        self._temperature_unit_preference = preference
        self.update()

    def start_morph(
        self,
        start_geo: QRect,
        target_geo: QRect,
        label: str,
        color: QColor = None,
        base_color: QColor = None,
        current_state: dict | None = None,
    ):
        if current_state:
            self.update_state(current_state)
        self._text = label
        self._color = color or QColor("#FF6D00")
        self._base_color = base_color or QColor("#2d2d2d")
        self._confirm_stop_mode = False
        self._start_morph_animations(start_geo, target_geo)

    def _is_paused(self) -> bool:
        return tile_text.printer_state(self._state) == 'paused'

    def _on_press(self, pos: QPoint):
        if self._btn_pause.contains(pos):
            self.action_requested.emit('resume' if self._is_paused() else 'pause')
        elif self._btn_stop.contains(pos):
            if not self._confirm_stop_mode:
                self._confirm_stop_mode = True
                self._confirm_timer.start()
                self.update()
            else:
                self._confirm_stop_mode = False
                self._confirm_timer.stop()
                self.action_requested.emit('stop')
                self.close_morph()

    def paintEvent(self, event):
        painter = self._begin()
        if painter is None:
            return
        state = tile_text.printer_state(self._state)
        word, active = tile_text.state_word(state), self._is_active_state()
        percent = f"{self._progress:.0f}%"
        states = (word,)
        if active:
            states = (' · '.join(filter(None, (word, percent, self._time_remaining))), f"{word} · {percent}", percent)

        beside = above = 0  # the camera has the whole height, or the top of a card that is tall and narrow
        if self._camera_pixmap is not None and not self._camera_pixmap.isNull() and self.width() >= 300:
            height = self.height() - 20
            width = int(min(height * 16 / 9, self.width() - 240))
            wide, low = self.width() - 20, self.height() - 160
            if low / wide > width / height:  # shows more of the picture
                width, height = wide, low
                above = 10 + low
            else:
                beside = 10 + width
            self._draw_picture(painter, self._place(10, 10, width, height), self._camera_pixmap, 8)
        color = self._colour_of('3d_printer', state)
        self._draw_header(painter, Icons.PRINTER_3D, self._text, states, color, start=beside, top=above)
        self._draw_details(painter, beside + MARGIN, above + HEADER_BOTTOM, self.height() - MARGIN, active)
        painter.end()

    def _draw_details(self, painter, x: float, top: float, bottom: float, active: bool):
        """The progress line, the temperatures and the buttons, as one group in the middle of the height.

        Without a print there are only the temperatures, which are larger then.
        """
        width = self.width() - x - MARGIN
        temperatures = [
            (icon, part, actual, target)
            for icon, part, actual, target in (
                (Icons.PRINTER_3D_NOZZLE, 'nozzle', self._hotend_actual, self._hotend_target),
                (get_icon('heating-coil'), 'bed', self._bed_actual, self._bed_target),
            )
            if actual is not None
        ]
        values = [self._temperature_text(actual, target) for *_, actual, target in temperatures]
        if not active:
            y, cell_w = (top + bottom) / 2 - 27, width / max(1, len(temperatures))
            metrics = QFontMetrics(tile_text.text_font(24))
            if any(metrics.horizontalAdvance(text) > cell_w - 4 for text in values):  # no room for the targets
                values = [self._temperature_text(actual, None) for *_, actual, _ in temperatures]
            for i, ((icon, part, *_), text) in enumerate(zip(temperatures, values, strict=True)):
                cell, name = x + i * cell_w, t(f'button_editor.printer.{part}_label').rstrip(' :：')
                self._draw_icon(painter, self._place(cell, y, 18, 20), icon, 16, self._muted())
                self._draw_text(painter, self._place(cell + 22, y, cell_w - 26, 20), name, 12, self._muted())
                self._draw_text(painter, self._place(cell, y + 21, cell_w - 4, 33), text, 24, self._fg_color())
            return
        buttons = []
        if self._can_pause:
            paused = self._is_paused()
            label = t("overlay.printer.resume_btn") if paused else t("overlay.printer.pause_btn")
            buttons.append(('_btn_pause', (get_icon('play' if paused else 'pause'), label, None, False)))
        if self._can_stop:
            sure = self._confirm_stop_mode
            label = t("overlay.printer.confirm_stop") if sure else t("overlay.printer.stop_btn")
            color = TONE_COLOURS['alert'] if sure else None
            buttons.append(('_btn_stop', (get_icon('stop'), label, color, False)))

        parts = [5, 20 if temperatures else 0, 40 if buttons else 0]
        spare = bottom - top - sum(parts)
        gap = min(14.0, spare / max(1, sum(part > 0 for part in parts)))
        y = top + (spare - gap * (sum(part > 0 for part in parts) - 1)) / 2
        done = self._place(x, y, max(5.0, width * min(self._progress, 100) / 100), 5)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._fg_color(50))
        painter.drawRoundedRect(QRectF(self._place(x, y, width, 5)), 2.5, 2.5)
        painter.setBrush(self._color)
        painter.drawRoundedRect(QRectF(done), 2.5, 2.5)
        y += parts[0] + gap
        for i, ((icon, *_), text) in enumerate(zip(temperatures, values, strict=True)):
            cell = x + i * width / len(temperatures)
            self._draw_icon(painter, self._place(cell, y, 18, 20), icon, 16, self._muted())
            text_w = width / len(temperatures) - 20
            self._draw_text(painter, self._place(cell + 20, y, text_w, 20), text, 12, self._fg_color())
        y += parts[1] + (gap if temperatures else 0)
        if buttons:
            rects = self._draw_row(painter, y, 40, [button for _, button in buttons], x=x)
            for (name, _), rect in zip(buttons, rects, strict=True):
                setattr(self, name, rect)

    def _temperature_text(self, actual: float, target: float | None) -> str:
        """'215°/220°', or '215°C' when the heater is off."""

        def degrees(value):
            unit, preference = self._printer_source_unit, self._temperature_unit_preference
            return format_temperature(value, unit, preference, precision=0, fallback="--")

        if target is None or target <= 5:
            return degrees(actual)
        return f"{degrees(actual).rstrip('CF')}/{degrees(target).rstrip('CF')}"


# ─────────────────────────────────────────────────────────────────────────────


class WeatherOverlay(CardOverlay):
    """The weather now and the coming days."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._text = "Weather"
        self._color = QColor("#0078d4")
        self._current_state = {}
        self._forecasts = None  # None while they are being fetched
        self._temperature_unit_preference = "celsius"

    def update_state(self, current_state: dict):
        if not current_state:
            return
        self._current_state = current_state
        self.update()

    def set_forecasts(self, forecasts: list | None):
        self._forecasts = forecasts
        self.update()

    def set_temperature_unit_preference(self, preference: str):
        self._temperature_unit_preference = preference
        self.update()

    def start_morph(
        self,
        start_geo: QRect,
        target_geo: QRect,
        current_state: dict,
        forecasts: list | None,
        text: str,
        color: QColor = None,
        base_color: QColor = None,
    ):
        self.update_state(current_state)
        self._forecasts = forecasts
        self._text = text
        self._color = color or QColor("#0078d4")
        self._base_color = base_color or QColor("#2d2d2d")
        self._start_morph_animations(start_geo, target_geo)

    def paintEvent(self, event):
        painter = self._begin()
        if painter is None:
            return
        attrs = self._current_state.get('attributes', {})
        unit, preference = attrs.get('temperature_unit'), self._temperature_unit_preference
        now = format_temperature(attrs.get('temperature', '--'), unit, preference, precision=1)
        days = tile_text.forecast_days(self._forecasts, unit, preference)
        today = next((day for day in days if day.is_today and day.high), None)
        span = ' / '.join(filter(None, (today.high, today.low))) if today else ''

        readings = tile_text.weather_readings(attrs)
        if attrs.get('pressure') is not None:
            readings.append((Icons.GAUGE, f"{attrs['pressure']} {attrs.get('pressure_unit', '')}".strip()))
        beside = QRectF(self._place(MARGIN, 22, self.width() - 2 * MARGIN - 28 - 14, 20))
        taken = draw_readings(painter, readings, beside, self.width() * 0.45, self._muted())
        states = (f"{now} · {span}" if span else now, now)
        self._draw_header(painter, '', self._text, states, end=int(taken) + 10)
        icon = QRectF(self._place(MARGIN + 5, 19, 26, 26))  # in the header's circle
        draw_sky_icon(painter, icon, self._current_state.get('state', 'unknown'), self._fg_color())

        area = self.rect().adjusted(MARGIN, HEADER_BOTTOM, -MARGIN, -MARGIN)
        if days:
            draw_forecast(painter, QRectF(area), days[: area.width() // 48], self._fg_color(), self._muted())
        elif self._forecasts is not None:
            painter.setFont(tile_text.text_font(13))
            painter.setPen(self._muted())
            painter.drawText(area, Qt.AlignmentFlag.AlignCenter, t('overlay.weather.no_forecast'))
        painter.end()


# ─────────────────────────────────────────────────────────────────────────────


class CalendarOverlay(CardOverlay):
    """The coming two weeks of a calendar, day by day."""

    HEADING, BLOCK, GAP = 22, 30, 5

    def __init__(self, parent=None):
        super().__init__(parent)
        self._text = ''
        self._events = None  # None while they aren't known

    def set_events(self, events: list | None):
        self._events = events
        self.update()

    def start_morph(
        self, start_geo: QRect, target_geo: QRect, events: list | None, text: str, color: QColor, base_color: QColor
    ):
        self._events, self._text = events, text
        self._color, self._base_color = color, base_color
        self._scroll_anim.stop()
        self._scroll = self._scroll_to = 0.0
        self._start_morph_animations(start_geo, target_geo)

    def wheelEvent(self, event):
        self._scroll_by(event, self.BLOCK + self.GAP)
        event.accept()

    def paintEvent(self, event):
        painter = self._begin()
        if painter is None:
            return
        now = calendar_text.local_now()
        date = (calendar_text.full_date(now),)
        self._draw_header(painter, str(now.day), self._text, date, icon_font=tile_text.text_font(16, _BOLD))
        days = calendar_text.agenda(self._events or [], now)
        if days:
            self._draw_days(painter, days)
        else:
            painter.setFont(tile_text.text_font(13))
            painter.setPen(self._muted())
            nothing = '--' if self._events is None else t('calendar.nothing')
            area = self.rect().adjusted(MARGIN, HEADER_BOTTOM, -MARGIN, -MARGIN)
            painter.drawText(area, Qt.AlignmentFlag.AlignCenter, nothing)
        painter.end()

    def _draw_days(self, painter, days):
        """A list that scrolls with the wheel, down to the card's edge: what is cut off there shows that there is more."""
        top, width = HEADER_BOTTOM + 2, self.width() - 2 * MARGIN
        blocks = sum(len(events) for _, events in days)
        used = len(days) * self.HEADING + blocks * (self.BLOCK + self.GAP) + MARGIN - self.GAP
        self._scroll_end = max(0, used - (self.height() - top))
        y = top - min(self._scroll, self._scroll_end)
        painter.save()
        painter.setClipRect(QRect(0, top, self.width(), self.height() - top - 1))
        for name, events in days:
            self._draw_text(painter, self._place(MARGIN, y, width, 20), name, 12, self._muted(), _BOLD)
            y += self.HEADING
            for title, when in events:
                if top - self.BLOCK < y < self.height():
                    self._draw_event(painter, y, width, title, when)
                y += self.BLOCK + self.GAP
        painter.restore()

    def _draw_event(self, painter, y: float, width: int, title: str, when: str):
        shape = QPainterPath()
        shape.addRoundedRect(QRectF(self._place(MARGIN, y, width, self.BLOCK)), 8, 8)
        painter.fillPath(shape, self._button_colors(None)[0])
        edge = QPainterPath()
        edge.addRect(QRectF(self._place(MARGIN, y, 4, self.BLOCK)))
        painter.fillPath(shape.intersected(edge), self._color)
        taken = QFontMetrics(tile_text.text_font(13)).horizontalAdvance(when) + 2
        after = self._place(self.width() - MARGIN - 10 - taken, y, taken, self.BLOCK)
        self._draw_text(painter, after, when, 13, self._muted())
        name = self._place(MARGIN + 14, y, width - 14 - 10 - taken - 10, self.BLOCK)
        self._draw_text(painter, name, title, 13, self._fg_color(), _BOLD)


# ─────────────────────────────────────────────────────────────────────────────


class CameraOverlay(CardOverlay):
    """A camera in full; the name and the buttons lie on the picture, as on the tile."""

    pip_requested = pyqtSignal()  # pop the feed out into picture-in-picture

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._camera_pixmap = None
        self._text = "Camera"
        self._btn_pip = QRect()
        self._pip_available = False

    def _clear_rects(self):
        super()._clear_rects()
        self._btn_pip = QRect()

    def on_anim_finished(self):
        if self._is_closing:
            self._camera_pixmap = None
        super().on_anim_finished()

    def set_camera_pixmap(self, pixmap):
        self._camera_pixmap = pixmap
        if self.isVisible():
            self.update()

    def start_morph(
        self, start_geo: QRect, target_geo: QRect, text: str, base_color: QColor = None, pip_available: bool = False
    ):
        self._text = text
        self._base_color = base_color or QColor("#2d2d2d")
        # Only camera.* entities have a stream; image.* tiles get no PiP button.
        self._pip_available = pip_available
        self._start_morph_animations(start_geo, target_geo)

    def paintEvent(self, event):
        self._clear_rects()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setLayoutDirection(Qt.LayoutDirection.LayoutDirectionAuto)
        self._draw_close_fade(painter)
        rect = self.rect()
        self._draw_background(painter, rect)

        has_picture = self._camera_pixmap is not None and not self._camera_pixmap.isNull()
        if has_picture:
            height = rect.height()
            stops = ((height - 72, 0), (height - 38, 145), (height, 200))
            self._draw_picture(painter, rect, self._camera_pixmap, OVERLAY_CORNER_RADIUS, stops)
        DashboardButtonPainter.draw_button_bevel_edge(painter, QRectF(rect), 0.6, is_light=self._is_light_bg())
        self._draw_border_animation(painter, rect)

        if self._morph_progress >= 0.04:
            painter.setOpacity(min(1.0, self._morph_progress))
            ink = QColor('#ffffff') if has_picture else self._fg_color()
            name = self._place(14, rect.height() - 38, rect.width() - 28, 24)
            self._draw_text(painter, name, self._text, 15, ink, QFont.Weight.DemiBold)
            self._btn_close = self._place(rect.width() - 12 - 32, 12, 32, 32)
            self._draw_control(painter, self._btn_close, 'close')
            if self._pip_available:
                self._btn_pip = self._place(rect.width() - 12 - 32 - 8 - 32, 12, 32, 32)
                self._draw_control(painter, self._btn_pip, 'picture-in-picture-bottom-right')
        painter.end()

    def _draw_control(self, painter, rect: QRect, icon: str):
        """White on a dark circle, which stands out from any picture."""
        self._hot.append(rect)
        with self._press_feedback(painter, rect):
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(0, 0, 0, 190 if rect == self._hovered else 150))
            painter.drawEllipse(rect)
            self._draw_icon(painter, rect, get_icon(icon), 18, QColor('#ffffff'))

    def _on_press(self, pos: QPoint):
        if self._btn_pip.contains(pos):
            self.pip_requested.emit()


# ─────────────────────────────────────────────────────────────────────────────


class RobotOverlay(CardOverlay):
    """
    Base class for robot device overlays (lawn mower, vacuum, etc.).

    Subclasses declare domain-specific constants:
        TILE_TYPE      – the type of the tile it opens from
        ACTIVE_STATES  – tuple of HA states that trigger "Pause" mode
        START_ACTION   – service action string emitted when starting
        DOCK_ACTION    – service action string emitted for dock button
        DEFAULT_LABEL  – fallback label when none is provided
    """

    TILE_TYPE: str = ''
    ACTIVE_STATES: tuple = ()
    START_ACTION: str = ''
    DOCK_ACTION: str = ''
    DEFAULT_LABEL: str = ''

    action_requested = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._text = self.DEFAULT_LABEL
        self._color = QColor("#4CAF50")
        self._state = "unknown"
        self._attributes = {}
        self._btn_start_pause = QRect()
        self._btn_dock = QRect()

    def _clear_rects(self):
        super()._clear_rects()
        self._btn_start_pause = QRect()
        self._btn_dock = QRect()

    def update_state(self, state_dict: dict):
        self._state = state_dict.get('state', 'unknown')
        self._attributes = state_dict.get('attributes', {})
        self.update()

    def start_morph(
        self,
        start_geo: QRect,
        target_geo: QRect,
        label: str,
        color: QColor = None,
        base_color: QColor = None,
        current_state: dict | None = None,
    ):
        if current_state:
            self.update_state(current_state)
        self._text = label
        self._color = color or QColor("#4CAF50")
        self._base_color = base_color or QColor("#2d2d2d")
        self._start_morph_animations(start_geo, target_geo)

    def _on_press(self, pos: QPoint):
        if self._btn_start_pause.contains(pos):
            self.action_requested.emit('pause' if self._state in self.ACTIVE_STATES else self.START_ACTION)
        elif self._btn_dock.contains(pos):
            self.action_requested.emit(self.DOCK_ACTION)

    def paintEvent(self, event):
        painter = self._begin()
        if painter is None:
            return
        beside = QRectF(self._place(MARGIN, 22, self.width() - 2 * MARGIN - 28 - 14, 20))
        battery = tile_text.battery_reading(self._attributes)
        taken = draw_readings(painter, battery, beside, beside.width(), self._muted())
        self._draw_header(
            painter,
            get_icon_for_type(self.TILE_TYPE, self._state),
            self._text,
            (tile_text.state_word(self._state),),
            self._colour_of(self.TILE_TYPE, self._state),
            end=int(taken) + 10,
        )
        active = self._state in self.ACTIVE_STATES
        label = t("overlay.robot.pause_btn") if active else t("overlay.robot.start_btn")
        height = 44
        y = (HEADER_BOTTOM + self.height() - MARGIN - height) / 2
        self._btn_start_pause, self._btn_dock = self._draw_row(
            painter,
            y,
            height,
            (
                (get_icon('pause' if active else 'play'), label, self._color.name(), False),
                (get_icon('home'), t("overlay.robot.dock_btn"), None, False),
            ),
        )
        painter.end()


# ─────────────────────────────────────────────────────────────────────────────


class MowerOverlay(RobotOverlay):
    """Lawn mower control overlay."""

    TILE_TYPE = 'lawn_mower'
    ACTIVE_STATES = ('mowing', 'returning')
    START_ACTION = 'start_mowing'
    DOCK_ACTION = 'dock'
    DEFAULT_LABEL = 'Mower'


class VacuumOverlay(RobotOverlay):
    """Vacuum control overlay."""

    TILE_TYPE = 'vacuum'
    ACTIVE_STATES = ('cleaning', 'returning')
    START_ACTION = 'start'
    DOCK_ACTION = 'return_to_base'
    DEFAULT_LABEL = 'Vacuum'


# ─────────────────────────────────────────────────────────────────────────────


# The alarm keypad, row by row: (kind, digit)
_KEYPAD_KEYS = [('digit', str(n)) for n in range(1, 10)] + [('back', None), ('digit', '0'), ('submit', None)]


class AlarmOverlay(CardOverlay):
    """
    Overlay for alarm_control_panel: arm-mode selection, a Disarm button, and an
    optional numeric keypad when the panel requires a code.

    Emits action_requested(action, code) where action is one of
    'arm_home' / 'arm_away' / 'arm_night' / 'arm_vacation' / 'arm_custom_bypass' / 'disarm'.
    """

    action_requested = pyqtSignal(str, str)
    keypad_toggled = pyqtSignal(bool)  # True when the keypad needs to be shown/hidden — panel must resize

    # action -> (mdi icon name, translation key)
    MODE_META = {
        'arm_home': ('home', 'overlay.alarm.mode_home'),
        'arm_away': ('briefcase-outline', 'overlay.alarm.mode_away'),
        'arm_night': ('weather-night', 'overlay.alarm.mode_night'),
        'arm_vacation': ('airplane', 'overlay.alarm.mode_vacation'),
        'arm_custom_bypass': ('shield-half-full', 'overlay.alarm.mode_bypass'),
    }
    ARMED_STATES = (
        'armed_home',
        'armed_away',
        'armed_night',
        'armed_vacation',
        'armed_custom_bypass',
        'arming',
        'pending',
        'disarming',
        'triggered',
    )

    def __init__(self, parent=None):
        super().__init__(parent)
        self._text = 'Alarm'
        self._color = QColor("#0078d4")

        self._state = 'unknown'
        self._available_modes = []  # e.g. ['arm_home', 'arm_away']
        self._code_for_arm = False
        self._code_for_disarm = False

        self._pending_action = None  # action awaiting code confirmation, or None
        self._entered_code = ''

        self._mode_btns = []  # [(QRect, action)]
        self._btn_disarm = QRect()
        self._keypad_btns = []  # [(QRect, 'digit'|'back'|'submit', value)]

    def _clear_rects(self):
        super()._clear_rects()
        self._mode_btns = []
        self._btn_disarm = QRect()
        self._keypad_btns = []

    # ── Configuration ──

    def configure_modes(self, modes: list):
        self._available_modes = [m for m in modes if m in self.MODE_META]

    def configure_code(self, code_for_arm: bool, code_for_disarm: bool):
        self._code_for_arm = code_for_arm
        self._code_for_disarm = code_for_disarm

    def update_state(self, state_dict: dict):
        if not state_dict:
            return
        new_state = state_dict.get('state', 'unknown')
        if new_state != self._state:
            # Entity moved on (e.g. armed, or someone else disarmed it) — drop any in-progress entry.
            self._entered_code = ''
            self._set_pending_action(None)
        self._state = new_state
        self.update()

    def start_morph(
        self,
        start_geo: QRect,
        target_geo: QRect,
        label: str,
        color: QColor = None,
        base_color: QColor = None,
        current_state: dict | None = None,
    ):
        self._pending_action = None
        self._entered_code = ''
        self._clear_rects()
        if current_state:
            self.update_state(current_state)
        self._text = label
        self._color = color or QColor("#0078d4")
        self._base_color = base_color or QColor("#2d2d2d")
        self._start_morph_animations(start_geo, target_geo)

    def _requires_code(self, action: str) -> bool:
        return self._code_for_disarm if action == 'disarm' else self._code_for_arm

    def _set_pending_action(self, action):
        """Show/hide the keypad, notifying the manager so the panel can resize to fit it."""
        was_showing = self._pending_action is not None
        self._pending_action = action
        now_showing = self._pending_action is not None
        if now_showing != was_showing:
            self.keypad_toggled.emit(now_showing)
        self.update()

    def resize_to(self, new_target_geo: QRect):
        """Animate a live resize (e.g. growing to fit the keypad) without re-doing the button morph."""
        self._start_morph_animations(self.geometry(), new_target_geo)

    def _request_action(self, action: str):
        if self._requires_code(action):
            self._entered_code = ''
            self._set_pending_action(action)
        else:
            self.action_requested.emit(action, '')

    # ── Interaction ──

    def go_back(self):
        if self._pending_action:
            self._entered_code = ''
            self._set_pending_action(None)
        else:
            super().go_back()

    def take_key(self, event) -> bool:
        """The number row, the number pad, Backspace and Enter work the keypad while it shows."""
        if not self._pending_action:
            return False
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._press_keypad_key('submit', None)
        elif event.key() == Qt.Key.Key_Backspace:
            self._press_keypad_key('back', None)
        elif event.text() in tuple('0123456789'):
            self._press_keypad_key('digit', event.text())
        else:
            return False
        return True

    def _on_press(self, pos: QPoint):
        for rect, kind, value in self._keypad_btns:
            if rect.contains(pos):
                self._press_keypad_key(kind, value)
                return
        if self._btn_disarm.contains(pos):
            self._request_action('disarm')
            return
        for rect, action in self._mode_btns:
            if rect.contains(pos):
                self._request_action(action)
                return

    def _press_keypad_key(self, kind: str, value):
        if kind == 'digit':
            if len(self._entered_code) < 8:
                self._entered_code += value
                self.update()
        elif kind == 'back':
            if self._entered_code:
                self._entered_code = self._entered_code[:-1]
                self.update()
            else:
                # Nothing to erase — treat as "back" out of the keypad.
                self._set_pending_action(None)
        elif kind == 'submit' and self._entered_code:
            self.action_requested.emit(self._pending_action, self._entered_code)
            self._entered_code = ''
            self._set_pending_action(None)

    # ── Painting ──

    def paintEvent(self, event):
        painter = self._begin()
        if painter is None:
            return
        state = tile_text.state_word(self._state)
        if self._pending_action:
            verb = 'disarm' if self._pending_action == 'disarm' else 'arm'
            state = t(f'overlay.alarm.enter_code_{verb}')
        color = self._colour_of('alarm_control_panel', self._state)
        self._draw_header(painter, get_icon_for_type('alarm_control_panel', self._state), self._text, (state,), color)

        if self._pending_action:
            self._draw_keypad(painter)
        elif self._state in self.ARMED_STATES:
            alert = TONE_COLOURS['alert'] if self._state == 'triggered' else None
            button = (get_icon('shield-off-outline'), t("overlay.alarm.disarm_btn"), alert, False)
            y = (HEADER_BOTTOM + self.height() - MARGIN - 44) / 2
            self._btn_disarm = self._draw_row(painter, y, 44, [button])[0]
        else:
            self._draw_modes(painter)
        painter.end()

    def _draw_modes(self, painter):
        modes = self._available_modes or ['arm_home', 'arm_away']
        per_row = 3 if len(modes) > 3 else len(modes)
        rows = [modes[i : i + per_row] for i in range(0, len(modes), per_row)]
        height, gap = min(44, (self.height() - HEADER_BOTTOM - MARGIN - 8 * (len(rows) - 1)) / len(rows)), 8
        y = (HEADER_BOTTOM + self.height() - MARGIN - len(rows) * height - gap * (len(rows) - 1)) / 2
        for row in rows:
            buttons = [(get_icon(self.MODE_META[mode][0]), t(self.MODE_META[mode][1]), None, False) for mode in row]
            self._mode_btns += zip(self._draw_row(painter, y, height, buttons), row, strict=True)
            y += height + gap

    def _draw_keypad(self, painter):
        """A dot for each digit typed, and a 3x4 keypad."""
        painter.setPen(Qt.PenStyle.NoPen)
        for i in range(max(4, len(self._entered_code))):
            painter.setBrush(self._fg_color(255 if i < len(self._entered_code) else 60))
            painter.drawEllipse(self._place(MARGIN + 46 + i * 18, HEADER_BOTTOM + 2, 10, 10))

        cols, rows, gap = 3, 4, 6
        top = HEADER_BOTTOM + 24
        cell_w = (self.width() - 2 * MARGIN - (cols - 1) * gap) / cols
        cell_h = min((self.height() - top - MARGIN - (rows - 1) * gap) / rows, 40)
        for i, (kind, value) in enumerate(_KEYPAD_KEYS):
            row, col = divmod(i, cols)
            # A keypad has the same order in every language.
            rect = QRect(int(MARGIN + col * (cell_w + gap)), int(top + row * (cell_h + gap)), int(cell_w), int(cell_h))
            self._keypad_btns.append((rect, kind, value))
            icon = {'back': 'backspace-outline', 'submit': 'check-bold'}.get(kind)
            color = self._color.name() if kind == 'submit' else None
            self._draw_button(painter, rect, get_icon(icon) if icon else '', value or '', color)
