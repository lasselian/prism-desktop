import math
import zlib
from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
from PyQt6.QtCore import Qt, QRectF, QPointF, QPropertyAnimation
from PyQt6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QPainter,
    QPainterPath,
    QPen,
    QBrush,
    QLinearGradient,
    QRadialGradient,
)
from ui.icons import TILE_ICON, get_icon, get_mdi_font, Icons, weather_font, weather_icon
from core.utils import SYSTEM_FONT
from core.localization_manager import is_rtl
from core.temperature_utils import format_temperature
from ui.visuals.background_generator import BackgroundGenerator
from ui.visuals.dashboard_effects import draw_border
from ui.visuals.weather_sky import draw_sky
from ui.widgets import tile_text
from ui.widgets.dashboard_button_styles import TONE_COLOURS, readable, tile_tone

_DEFAULT_SENSOR_COLOR = '#3c3c3c'


class DashboardButtonPainter:
    """Handles custom painting for DashboardButton."""

    @staticmethod
    def draw_horizontal_bar_pill(
        painter, rect, fraction, fill_color, track_color, text=None, font=None, text_color=None
    ):
        pill_rect = QRectF(rect)
        radius = pill_rect.height() / 2.0

        pill_path = QPainterPath()
        pill_path.addRoundedRect(pill_rect, radius, radius)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(track_color)
        painter.drawPath(pill_path)

        if fraction is not None:
            frac = max(0.0, min(1.0, float(fraction)))
            if frac > 0:
                fill_w = pill_rect.width() * frac
                fill_rect = QRectF(pill_rect.x(), pill_rect.y(), fill_w, pill_rect.height())
                grad = QLinearGradient(0, fill_rect.bottom(), 0, fill_rect.top())
                grad.setColorAt(0.0, fill_color)
                lighter = QColor(fill_color)
                lighter.setHsvF(
                    lighter.hsvHueF(), max(0.0, lighter.hsvSaturationF() - 0.05), min(1.0, lighter.valueF() + 0.12)
                )
                grad.setColorAt(1.0, lighter)
                painter.setClipPath(pill_path)
                painter.setBrush(QBrush(grad))
                painter.drawRect(fill_rect)
                painter.setClipping(False)

        if text:
            painter.setPen(text_color)
            painter.setFont(font)
            painter.drawText(pill_rect, Qt.AlignmentFlag.AlignCenter, text)

    @staticmethod
    def _perimeter_path(rect, corner_r):
        """Clockwise rounded-rect path starting at top-center (12 o'clock)."""
        x0, y0, x1, y1 = rect.left(), rect.top(), rect.right(), rect.bottom()
        cx = (x0 + x1) / 2.0
        cr = corner_r
        path = QPainterPath()
        path.moveTo(cx, y0)
        path.lineTo(x1 - cr, y0)
        path.arcTo(x1 - 2 * cr, y0, 2 * cr, 2 * cr, 90, -90)
        path.lineTo(x1, y1 - cr)
        path.arcTo(x1 - 2 * cr, y1 - 2 * cr, 2 * cr, 2 * cr, 0, -90)
        path.lineTo(x0 + cr, y1)
        path.arcTo(x0, y1 - 2 * cr, 2 * cr, 2 * cr, 270, -90)
        path.lineTo(x0, y0 + cr)
        path.arcTo(x0, y0, 2 * cr, 2 * cr, 180, -90)
        path.lineTo(cx, y0)
        return path

    @staticmethod
    def draw_perimeter_progress(painter, rect, fraction, fill_color, track_color, thickness=3, offset=8):
        """Draw a progress bar running around the button perimeter, inset by `offset` pixels."""
        inset_rect = QRectF(rect).adjusted(offset, offset, -offset, -offset)
        corner_r = max(8.0, 12.0 - offset)

        path = DashboardButtonPainter._perimeter_path(inset_rect, corner_r)
        total_len = path.length()
        if total_len <= 0:
            return

        track_pen = QPen(track_color, thickness)
        track_pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        painter.setPen(track_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)

        if fraction is None:
            return
        frac = max(0.0, min(1.0, float(fraction)))
        if frac <= 0:
            return

        filled_len = frac * total_len
        gap_len = max(0.001, total_len - filled_len)

        grad = QLinearGradient(inset_rect.topLeft(), inset_rect.bottomLeft())
        grad.setColorAt(0.0, fill_color)
        lighter = QColor(fill_color)
        lighter.setHsvF(
            lighter.hsvHueF(),
            max(0.0, lighter.hsvSaturationF() - 0.05),
            min(1.0, lighter.valueF() + 0.12),
        )
        grad.setColorAt(1.0, lighter)

        fill_pen = QPen(QBrush(grad), thickness)
        fill_pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        # setDashPattern values are in pen-width units, so divide by thickness
        fill_pen.setDashPattern([filled_len / thickness, gap_len / thickness])
        painter.setPen(fill_pen)
        painter.drawPath(path)

    @staticmethod
    def draw_gauge_arc(painter, rect, fraction, fill_color, track_color, thickness=None):
        """A dial: three quarters of a circle, open at the bottom."""
        arc_rect = QRectF(rect)
        if thickness is None:
            thickness = max(6.0, min(arc_rect.width(), arc_rect.height()) / 10.0)

        inset = thickness / 2.0
        arc_rect.adjust(inset, inset, -inset, -inset)

        pen_track = QPen(track_color, thickness)
        pen_track.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen_track)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawArc(arc_rect, 225 * 16, -270 * 16)

        if fraction is not None:
            frac = max(0.0, min(1.0, float(fraction)))
            if frac > 0:
                pen_fill = QPen(fill_color, thickness)
                pen_fill.setCapStyle(Qt.PenCapStyle.RoundCap)
                painter.setPen(pen_fill)
                painter.drawArc(arc_rect, 225 * 16, -int(270 * 16 * frac))

    @staticmethod
    def _paint_lock_hold_ring(button):
        """Amber ring traced around the border while a lock's unlock-hold is in progress."""
        painter = QPainter(button)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        DashboardButtonPainter.draw_perimeter_progress(
            painter,
            QRectF(button.rect()),
            fraction=button._lock_hold_progress,
            fill_color=QColor('#F2A600'),
            track_color=QColor(255, 255, 255, 30),
            thickness=3,
            offset=6,
        )
        painter.end()

    @staticmethod
    def paint(button, event):
        """Main paint method."""
        cls = DashboardButtonPainter
        btn_type = button.config.get('type')
        cls._paint_type_content(button, btn_type)
        cls._paint_feedback(button, btn_type)
        if not button.config or button.offline:
            cls._paint_dashed_outline(button)
        if button._resize_handle_opacity > 0.01:
            cls._paint_resize_handle(button)
        cls._paint_bevel(button, btn_type)

    @staticmethod
    def _paint_type_content(button, btn_type):
        """What a tile shows besides its icon, name and state, which are labels."""
        if btn_type == 'lock' and getattr(button, '_lock_hold_progress', 0.0) > 0.0:
            DashboardButtonPainter._paint_lock_hold_ring(button)  # hold-to-unlock progress
        if button.offline:
            return  # the labels say so; anything drawn here would be out of date
        painter = QPainter(button)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        # Else Hebrew and Arabic swap previous and next, away from their click zones, and show "m/s 3.9".
        painter.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(button.rect()), 12, 12)
        painter.setClipPath(clip)
        if button.picture is not None:
            _draw_picture(painter, button)
        if button.sky:
            phase = button.sky_motion.currentValue() % 1
            draw_sky(painter, QRectF(button.rect()), button.sky, _ink(button.value_label), phase)
        if btn_type == 'media_player':
            _draw_media(painter, button)
        elif btn_type == 'sun':
            _draw_sun(painter, button)
        elif btn_type == 'input_number':
            _draw_round_buttons(painter, button, button.stepper_rects(), (get_icon('minus'), Icons.PLUS))
        elif btn_type in ('switch', 'curtain', 'fan'):
            card = button.card_button_rect()
            _draw_round_buttons(painter, button, () if card.isNull() else (card,), (get_icon('tune-variant'),))
        else:
            _draw_values(painter, button)
        if button.date:
            _draw_date(painter, button)
        if button.level is not None and not button.name_label.isHidden():
            _draw_level(painter, button)
        if button.headline[0]:
            _draw_headline(painter, button)
        if button.readings:
            _draw_readings(painter, button)
        painter.end()

    @staticmethod
    def _paint_feedback(button, btn_type):
        """Transient overlays: script pulse, border animation, input_number blink, refresh dot."""
        cls = DashboardButtonPainter
        if button._pulse_opacity > 0.01:
            cls._paint_pulse(button)
        # Only draw special border if animating or if progress > 0
        if button.anim.state() == QPropertyAnimation.State.Running or button._anim_progress > 0.0:
            cls._paint_border_animation(button)
        if btn_type == 'input_number' and getattr(button, '_input_blink_opacity', 0.0) > 0.01:
            cls._paint_input_blink(button)
        # The opt-in refresh indicator comes last, so a full-tile flash at the
        # same moment (script pulse, input_number blink) never hides the dot.
        if getattr(button, '_refresh_flash_opacity', 0.0) > 0.01:
            cls._paint_refresh_indicator(button)

    @staticmethod
    def _paint_bevel(button, btn_type):
        """A subtle edge lip on every configured tile, so it reads as a glass/plastic tile."""
        if not button.config or btn_type == 'forbidden' or button.offline:
            return
        if getattr(button, 'button_style', 'Gradient') != 'Gradient':
            return
        is_light = button.theme_manager and button.theme_manager.get_effective_theme() == 'light'
        painter = QPainter(button)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        DashboardButtonPainter.draw_button_bevel_edge(
            painter, QRectF(button.rect()), intensity_modifier=0.25, is_light=is_light
        )
        painter.end()

    @staticmethod
    def _paint_pulse(button):
        painter = QPainter(button)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        # Use custom color or accent
        c = QColor("#0078d4")
        if button.theme_manager:
            colors = button.theme_manager.get_colors()
            c = QColor(colors.get('accent', '#0078d4'))

        # Allow custom color override
        if button.config and 'color' in button.config:
            c = QColor(button.config['color'])

        c.setAlphaF(button._pulse_opacity)

        # Draw rounded rect overlay
        painter.setBrush(QBrush(c))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawRoundedRect(QRectF(button.rect()), 12, 12)
        painter.end()

    @staticmethod
    def _paint_refresh_indicator(button):
        """Small corner dot marking a live push from Home Assistant (opt-in).

        Deliberately ignores the tile's accent/custom color: unlike the
        script pulse (a full-tile wash, where matching the tile's color
        looks intentional), this dot has to stand out *against* the tile —
        including tiles whose custom color equals the theme accent, where a
        same-colored dot would be invisible. A white fill with a dark
        outline reads on light and dark tiles alike.
        """
        painter = QPainter(button)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        opacity = button._refresh_flash_opacity
        radius = 3.5
        margin = 8.0
        cx = button.rect().width() - margin - radius
        cy = margin + radius
        center = QPointF(cx, cy)

        outline = QColor(0, 0, 0)
        outline.setAlphaF(0.35 * opacity)
        pen = QPen(outline)
        pen.setWidthF(1.2)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(center, radius + 0.6, radius + 0.6)

        fill = QColor(255, 255, 255)
        fill.setAlphaF(opacity)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(fill))
        painter.drawEllipse(center, radius, radius)

        painter.end()

    @staticmethod
    def _paint_input_blink(button):
        """Draw a quick white flash over the button when value changes."""
        painter = QPainter(button)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        c = QColor(255, 255, 255)
        c.setAlphaF(button._input_blink_opacity)

        painter.setBrush(QBrush(c))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawRoundedRect(QRectF(button.rect()), 12, 12)
        painter.end()

    @staticmethod
    def _paint_border_animation(button):
        painter = QPainter(button)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        inset = 1 if button.edge is None else 4  # inside a meter that is on the edge, so that it can still be read
        rect = button.rect().adjusted(inset, inset, -inset, -inset)
        light = _ink(button.name_label).lightness() < 128  # dark text
        origin = button._light_from
        draw_border(painter, button._border_effect, rect, button._anim_progress, 10 - inset, origin=origin, light=light)
        painter.end()

    @staticmethod
    def _paint_dashed_outline(button):
        # Empty slots and offline tiles (drawn over stylesheet bg)
        painter = QPainter(button)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = button.rect().adjusted(1, 1, -1, -1)

        # Theme-aware border color
        is_light = button.theme_manager and button.theme_manager.get_effective_theme() == 'light'
        border_color = QColor("#c0c0c0") if is_light else QColor("#555555")

        if not hasattr(button, '_dashed_pen') or getattr(button, '_dashed_pen_light', None) != is_light:
            button._dashed_pen = QPen(border_color)
            button._dashed_pen.setStyle(Qt.PenStyle.DashLine)
            button._dashed_pen.setWidth(2)
            button._dashed_pen_light = is_light

        painter.setPen(button._dashed_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(rect, 10, 10)

        painter.end()

    @staticmethod
    def _paint_resize_handle(button):
        painter = QPainter(button)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        painter.setOpacity(button._resize_handle_opacity)

        # Bottom-right corner
        r = button.rect()
        radius = 12  # Match button border radius
        handle_size = 28  # Bigger handle

        path = QPainterPath()

        # 1. Start on bottom edge, left of corner
        path.moveTo(r.right() - handle_size, r.bottom())

        # 2. Outer Edge: Follow the button's rounded corner exactly
        corner_rect = QRectF(r.right() - 2 * radius, r.bottom() - 2 * radius, 2 * radius, 2 * radius)

        path.lineTo(r.right() - radius, r.bottom())  # Line to start of arc
        path.arcTo(corner_rect, 270, 90)  # The corner itself
        path.lineTo(r.right(), r.bottom() - handle_size)  # Line to handle top

        # 3. Inner Edge: Curve inward back to start
        path.quadTo(r.right() - 4, r.bottom() - 4, r.right() - handle_size, r.bottom())

        path.closeSubpath()

        # Glass Style
        painter.setPen(Qt.PenStyle.NoPen)

        # Gradient for glass/shiny look
        grad = QLinearGradient(QPointF(r.right() - handle_size, r.bottom() - handle_size), QPointF(r.bottomRight()))
        grad.setColorAt(0.0, QColor(255, 255, 255, 120))  # Start brighter
        grad.setColorAt(1.0, QColor(255, 255, 255, 10))  # Fade out

        painter.setBrush(QBrush(grad))
        painter.drawPath(path)

        # Accent line (Inner Edge only) for sharpness
        pen = QPen(QColor(255, 255, 255, 70))
        pen.setWidthF(2.0)
        painter.strokePath(path, pen)
        painter.end()

    @staticmethod
    def _draw_pill_label(
        painter,
        rect,
        label,
        background_pixmap=None,
        x_off=0,
        y_off=0,
        position='top-center',
        forced_bg_color=None,
        forced_text_color=None,
        force_dark=False,
    ):
        """Draws a pill label (frosted glass by default, or solid if colors provided)."""
        if not label:
            return

        # Calculate Pill Geometry
        if position == 'top-right':
            font = QFont(SYSTEM_FONT, 10, QFont.Weight.DemiBold)
            old_font = painter.font()
            painter.setFont(font)
            fm = painter.fontMetrics()

            text_w = fm.horizontalAdvance(label)
            painter.setFont(old_font)  # restore

            pill_w = max(48, text_w + 24)
            pill_h = 28
            pill_x = rect.width() - pill_w - 12
            pill_y = 12
        elif position == 'top-left':
            font = QFont(SYSTEM_FONT, 10, QFont.Weight.DemiBold)
            old_font = painter.font()
            painter.setFont(font)
            fm = painter.fontMetrics()

            text_w = fm.horizontalAdvance(label)
            painter.setFont(old_font)  # restore

            pill_w = max(48, text_w + 24)
            pill_h = 28
            pill_x = 12
            pill_y = 12
        else:  # top-center (Upper Third)
            font = QFont(SYSTEM_FONT, 10, QFont.Weight.DemiBold)
            old_font = painter.font()
            painter.setFont(font)
            fm = painter.fontMetrics()

            text_w = fm.horizontalAdvance(label)
            painter.setFont(old_font)  # restore

            pill_w = min(rect.width() * 0.9, max(48, text_w + 24))  # Max width constraint
            pill_h = 28
            pill_x = (rect.width() - pill_w) / 2
            pill_y = rect.height() * 0.15  # 15% from top

        pill_rect = QRectF(pill_x, pill_y, pill_w, pill_h)

        if forced_bg_color:
            # Draw solid pill
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setBrush(forced_bg_color)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(pill_rect, 14, 14)
            painter.restore()
            text_color = forced_text_color or QColor("white")
        else:
            # Draw the frosted background and auto-magically get the correct text color contrast
            from ui.utils.glass_effect import draw_frosted_pill

            text_color = draw_frosted_pill(
                painter,
                pill_rect,
                background_pixmap=background_pixmap,
                bg_x_offset=x_off,
                bg_y_offset=y_off,
                force_dark=force_dark,
            )

        font = QFont(SYSTEM_FONT, 10, QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.setPen(text_color)
        painter.drawText(pill_rect, Qt.AlignmentFlag.AlignCenter, label)

    @staticmethod
    def draw_image_edge_effects(painter, rect, is_top_clamped=False, is_light=False, corner_radius=12):
        """Draws a soft inner vignette shadow and a bright top-left specular highlight to make camera feeds look like physical glass rather than hard stickers."""
        painter.save()

        # 1. Inner Vignette — clipped to rounded rect so Multiply mode doesn't
        #    bleed into transparent widget corners and create a visible dark box
        clip = QPainterPath()
        clip.addRoundedRect(rect, corner_radius, corner_radius)
        painter.setClipPath(clip)

        center = rect.center()
        radius = max(rect.width(), rect.height()) / 1.5

        grad = QRadialGradient(center, radius)
        grad.setColorAt(0.7, QColor(0, 0, 0, 0))  # Transparent core
        grad.setColorAt(1.0, QColor(0, 0, 0, 100))  # Darkened exterior edges

        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Multiply)
        painter.fillRect(rect, grad)

        # Restore for the highlight pass
        painter.setClipping(False)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)

        # 2. Specular Glass Highlight & Perimeter
        DashboardButtonPainter.draw_button_bevel_edge(
            painter,
            rect,
            intensity_modifier=1.3,
            is_top_clamped=is_top_clamped,
            is_light=is_light,
            corner_radius=corner_radius,
        )

        painter.restore()

    @staticmethod
    def draw_button_bevel_edge(
        painter, rect, intensity_modifier=1.0, is_top_clamped=False, corner_radius=11, is_light=False
    ):
        """Draws a top-left specular highlight and perimeter outline to give buttons physical depth."""
        painter.save()

        line_rect = QRectF(rect)

        def make_path(adj_rect, r):
            p = QPainterPath()
            if is_top_clamped:
                p.moveTo(adj_rect.bottomLeft())
                p.lineTo(adj_rect.left(), adj_rect.top() + r)
                p.arcTo(adj_rect.left(), adj_rect.top(), r * 2, r * 2, 180, -90)
                p.lineTo(adj_rect.right() - r, adj_rect.top())
                p.arcTo(adj_rect.right() - r * 2, adj_rect.top(), r * 2, r * 2, 90, -90)
                p.lineTo(adj_rect.bottomRight())
                p.closeSubpath()
            else:
                p.addRoundedRect(adj_rect, r, r)
            return p

        if is_light:
            # Light mode: skip white highlight (invisible), just draw a visible dark perimeter
            perimeter_pen = QPen(QColor(0, 0, 0, 28))
            perimeter_pen.setWidthF(1.0)
            painter.setPen(perimeter_pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(make_path(line_rect.adjusted(0.5, 0.5, -0.5, -0.5), corner_radius + 0.5))
        else:
            # Dark mode: white top-left highlight gradient + subtle white perimeter
            highlight_grad = QLinearGradient(line_rect.topLeft(), line_rect.topRight())
            alpha_start = min(255, int(45 * intensity_modifier))
            alpha_mid = min(255, int(15 * intensity_modifier))
            highlight_grad.setColorAt(0.0, QColor(255, 255, 255, alpha_start))
            highlight_grad.setColorAt(0.4, QColor(255, 255, 255, alpha_mid))
            highlight_grad.setColorAt(1.0, QColor(255, 255, 255, 0))

            pen = QPen(QBrush(highlight_grad), 2.0)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(make_path(line_rect.adjusted(1, 1, -1, -1), corner_radius))

            perimeter_alpha = min(255, int(15 * intensity_modifier))
            perimeter_pen = QPen(QColor(255, 255, 255, perimeter_alpha))
            perimeter_pen.setWidthF(1.0)
            painter.setPen(perimeter_pen)
            painter.drawPath(make_path(line_rect.adjusted(0.5, 0.5, -0.5, -0.5), corner_radius + 0.5))

        painter.restore()


def cover_crop(pixmap, width: int, height: int):
    """(scaled, x, y): pixmap scaled to cover width x height, and the offsets that centre the crop."""
    scaled = pixmap.scaled(
        width, height, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation
    )
    return scaled, (scaled.width() - width) // 2, (scaled.height() - height) // 2


# ── Shared by the tiles that draw something ──


_ICON_Y = 6 + TILE_ICON / 2  # the middle of a tile's icon


def _ink(label) -> QColor:
    """The colour a tile's label has, so that what is drawn next to it matches."""
    return label.palette().color(label.foregroundRole())


def _drawing_colors(button) -> tuple[QColor, QColor]:
    """(fill, track) of a level, ring or arc: the tile's colour, or white where the tile itself is coloured."""
    ink = _ink(button.name_label)
    track = QColor(ink)
    track.setAlpha(50)
    if button.picture is not None or tile_tone(button) != 'neutral':
        return ink, track
    if ink.lightnessF() > 0.5:
        track.setAlpha(36)  # as quiet as the dark line on a light tile
    if button.config.get('type') in ('climate', 'humidifier', 'water_heater') and button._state == 'off':
        return QColor('#8a8a8a'), track
    color = button.config.get('color')
    if not color or color.lower() == _DEFAULT_SENSOR_COLOR:  # the "default sensor colour" counts as unset
        color = button.theme_manager.get_colors().get('accent') if button.theme_manager else None
        if color and ink.lightnessF() > 0.5:
            color = QColor(color).lighter(115)  # or a thin line in it is hard to see on a dark tile
    return QColor(color or '#0078d4'), track


def shade_picture(painter, rect, stops, color='#000000'):
    """Darken a picture from top to bottom; stops are (y, alpha)."""
    top, bottom = stops[0][0], stops[-1][0]
    gradient = QLinearGradient(0, top, 0, bottom)
    for y, alpha in stops:
        shade = QColor(color)
        shade.setAlpha(alpha)
        gradient.setColorAt((y - top) / (bottom - top), shade)
    painter.fillRect(QRectF(rect.x(), top, rect.width(), bottom - top), gradient)


def _shade_text(painter, button, color='#000000', alpha=145):
    """White text is readable on any picture from 140 black on (4.5:1 on pure white)."""
    if button.name_label.text() and not button.name_label.isHidden():
        top, bottom = button.name_label.y(), button.height()
        shade_picture(painter, button.rect(), ((top - 32, 0), (top, alpha), (bottom, max(alpha, 200))), color)


def _draw_picture(painter, button):
    """The camera frame or the album art, darker where text stands on it."""
    picture, w, h = button.picture, button.width(), button.height()
    crop = (picture, 0, 0) if picture.size() == button.size() else cover_crop(picture, w, h)
    painter.drawPixmap(0, 0, *crop, w, h)
    if tile_tone(button) == 'alert':  # a printer error is red over the camera picture too
        _shade_text(painter, button, TONE_COLOURS['alert'], 240)
    else:
        _shade_text(painter, button)
    if button.readings:
        shade_picture(painter, button.rect(), ((0, 160), (30, 145), (56, 0)))


def _draw_level(painter, button):
    """A slim line: how far a print is, how bright a light is, or a sensor in the "bar" style."""
    fill, track = _drawing_colors(button)
    line = _slim_line(button)
    height = line.height()
    path = QPainterPath()
    path.addRoundedRect(line, height / 2, height / 2)
    painter.fillPath(path, track)
    done = QRectF(line)
    done.setWidth(line.width() * button.level * button.entry_fraction)
    if is_rtl():
        done.moveRight(line.right())
    path = QPainterPath()
    path.addRoundedRect(done, height / 2, height / 2)
    painter.fillPath(path, fill)


def _slim_line(button) -> QRectF:
    """Above the text, or beside the icon on a tile of one row, unless there are readings in that corner."""
    height = 4 if button.span_x == 1 or button.span_y == 1 else 5
    if button.span_y == 1 and not button.readings:
        return _beside_icon(button, height)
    return QRectF(9, _text_top(button) - height - 1, button.width() - 18, height)


def _text_top(button) -> float:
    """Where a tile's text starts: the value in large type, else the name. What is drawn is above it."""
    return button.name_label.y() - 1 - button.headline[1] * 1.3


def _draw_headline(painter, button):
    """The value in large type, above the name; a unit such as kWh is smaller and quieter."""
    text, pixels = button.headline
    number, unit = tile_text.split_unit(text)
    width = tile_text.large_width(text, pixels)
    line = QRectF(button.width() - 9 - width if is_rtl() else 9, _text_top(button), width, pixels * 1.3)
    side = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
    painter.setFont(tile_text.text_font(pixels))
    painter.setPen(_ink(button.name_label))
    painter.drawText(line, side, number)
    if unit:
        metrics, font = QFontMetrics(painter.font()), tile_text.unit_font(pixels)
        baseline = line.center().y() - metrics.height() / 2 + metrics.ascent()
        painter.setFont(font)
        painter.setPen(_ink(button.state_label))
        painter.drawText(QPointF(line.right() - QFontMetrics(font).horizontalAdvance(unit), baseline), unit)


def draw_forecast(painter, rect: QRectF, days, ink: QColor, muted: QColor):
    """A column for each day: its name, the weather, the highest and lowest temperature, and the chance of rain
    where there is room for it."""
    if not days:
        return
    icon_h = 26
    rows = [(14, lambda day: day.name, muted), (icon_h, None, ink), (16, lambda day: day.high, ink)]
    rows += [(14, lambda day: day.low, muted)] if any(day.low for day in days) else []
    if any(day.rain for day in days) and sum(height for height, *_ in rows) + 14 <= rect.height():
        rows.append((14, lambda day: day.rain, QColor(_RAIN[ink.lightnessF() > 0.5])))
    top = rect.y() + max(0.0, rect.height() - sum(height for height, *_ in rows)) / 2
    width = rect.width() / len(days)
    small, icon_font = tile_text.text_font(11), weather_font(22)
    for i, day in enumerate(reversed(days) if is_rtl() else days):
        y = top
        for height, text, color in rows:
            cell = QRectF(rect.x() + i * width, y, width, height)
            y += height
            painter.setPen(color)
            painter.setFont(icon_font if text is None else small)
            if color is ink and text is not None:
                painter.setFont(tile_text.text_font(12, QFont.Weight.DemiBold))
            painter.drawText(cell, Qt.AlignmentFlag.AlignCenter, text(day) if text else weather_icon(day.condition))


_RAIN = {True: '#8ab4f8', False: '#1a5fb4'}  # on a dark and on a light background


def _draw_readings(painter, button):
    """Small values with an icon in the corner across from the tile's own icon; those that don't fit are left out."""
    draw_readings(
        painter,
        button.readings,
        QRectF(9, _ICON_Y - 10, button.width() - 18, 20),
        button.width() - 18 - 36,
        _ink(button.state_label),
    )


def draw_readings(painter, readings, rect: QRectF, room: float, color: QColor) -> float:
    """Icon and value pairs at the far end of rect: next to each other as far as there is room.

    Returns the width they take.
    """
    icon_font, text_font = get_mdi_font(), tile_text.text_font(12)
    icon_font.setPixelSize(15)
    icon_w, metrics = 18, QFontMetrics(text_font)
    widths = [icon_w + metrics.horizontalAdvance(text) + 1 for _, text in readings]
    gap = 10
    while widths and sum(widths) + gap * (len(widths) - 1) > room:
        widths.pop()
    if not widths:
        return 0
    across = sum(widths) + gap * (len(widths) - 1)
    x = rect.x() if is_rtl() else rect.right() - across
    y = rect.y()
    painter.setPen(color)
    for (icon, text), width in zip(readings, widths, strict=False):
        painter.setFont(icon_font)
        side = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
        painter.drawText(QRectF(x, y, icon_w, rect.height()), side, icon)
        painter.setFont(text_font)
        painter.drawText(QRectF(x + icon_w, y, width - icon_w, rect.height()), side, text)
        x += width + gap
    return across


def _draw_round_buttons(painter, button, rects, icons):
    """The - and + of a number, or what opens the card of a light."""
    ink = _ink(button.name_label)
    circle = QColor(ink)
    circle.setAlpha(28)
    font = get_mdi_font()
    font.setPixelSize(18)
    painter.setFont(font)
    for rect, icon in zip(rects, icons, strict=False):
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(circle)
        painter.drawEllipse(rect)
        painter.setPen(ink)
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, icon)


def _beside_icon(button, height: float) -> QRectF:
    """From the icon to the other side of the tile."""
    start = 9 + TILE_ICON + 8
    return QRectF(9 if is_rtl() else start, _ICON_Y + 1 - height / 2, button.width() - 9 - start, height)


def drawing_size(button) -> int:
    """How high the dial in the corner is. Like the icon's, it depends on the tile's size only."""
    if button.large:
        return min(130, round(button.height() * 0.39))  # 66 on two rows, and it grows like the weather picture
    if button.span_x >= 2:
        return 50
    return 40 if button.span_y >= 2 else TILE_ICON


def _corner(button, width: float, height: float) -> QRectF:
    """In the corner across from the icon, where the weather has its picture; halfway down a low, wide tile."""
    margin = 15 if button.span_x >= 2 else 7
    x = margin if is_rtl() else button.width() - margin - width
    low = button.span_x >= 2 and button.span_y == 1
    return QRectF(x, (button.height() - height) / 2 if low else margin, width, height)


# ── 3D printer tile ──


@dataclass
class PrinterValues:
    """What a 3D printer tile shows from the printer's other entities."""

    progress: float = 0.0
    nozzle: str = "--"
    bed: str = "--"


def printer_values(button) -> PrinterValues:
    # A tile binds one entity, so the printer's other entities come from the dashboard.
    states = getattr(button.window(), '_entity_states', None) or {}
    cfg = button.config
    show_targets = button.span_x > 3
    pref = button.temperature_unit_preference
    nozzle = states.get(cfg.get('printer_nozzle_entity'), {})
    nozzle_unit = nozzle.get('attributes', {}).get('unit_of_measurement')
    bed = states.get(cfg.get('printer_bed_entity'), {})
    return PrinterValues(
        _printer_progress(cfg, states),
        _temperature_pair(
            nozzle.get('state', '--'),
            states.get(cfg.get('printer_nozzle_target_entity'), {}).get('state'),
            nozzle_unit,
            pref,
            show_targets,
        ),
        _temperature_pair(
            bed.get('state', '--'),
            states.get(cfg.get('printer_bed_target_entity'), {}).get('state'),
            bed.get('attributes', {}).get('unit_of_measurement') or nozzle_unit,
            pref,
            show_targets,
        ),
    )


def _printer_progress(cfg: dict, states: dict) -> float:
    """Percent done: the dedicated progress entity, else common attributes on the state entity."""
    prog_entity = cfg.get('printer_progress_entity')
    if prog_entity:
        progress = states.get(prog_entity, {}).get('state', 0)
    else:
        attrs = states.get(cfg.get('printer_state_entity'), {}).get('attributes', {})
        progress = attrs.get('progress', attrs.get('job_percentage', 0))
    try:
        return float(progress)
    except (ValueError, TypeError):
        return 0.0


def _temperature_pair(actual, target, unit, pref, show_target: bool) -> str:
    """'215°' or, when there is room and a target, '215°/220°'."""

    def fmt(value):
        return format_temperature(value, unit, pref, precision=0, fallback="--")

    if actual == '--':
        return "--"
    try:
        value = float(actual)
        if show_target and target and target != 'unknown':
            return f"{fmt(value)}/{fmt(float(target))}"
        return fmt(value)
    except (TypeError, ValueError):
        return fmt(actual)


# ── Media player tile ──


def _media_accent(button) -> str:
    """The tile's colour, else the theme accent."""
    color = button.config.get('color')
    if color:
        return color
    if button.theme_manager:
        return button.theme_manager.get_colors().get('accent', '#0078d4')
    return "#0078d4"


def _media_play_icon(state: str) -> str:
    if state == 'playing':
        return Icons.PAUSE
    if state == 'paused':
        return Icons.PLAY
    return Icons.PLAY_PAUSE


def light_seed(state: dict | None, slot: int) -> int:
    """What the light field of a media player looks like: each song has its own, else each tile."""
    attrs = (state or {}).get('attributes') or {}
    song = f"{attrs.get('media_title', '')}{attrs.get('media_artist', '')}"
    # crc32, not hash(): str hashes change on every start, and the same track
    # should get the same background each time.
    return zlib.crc32(song.encode("utf-8")) if song else slot


def _draw_media_background(painter, button, rect, accent: str):
    """A generated light field seeded by the track (or the slot), animated unless switched off."""
    seed = light_seed(button._media_state, button.slot)
    w, h = rect.width(), rect.height()
    if button.config.get('animated_bg', True):
        button._ensure_anim_bg_layers(seed)
        bg = BackgroundGenerator.render_frame(
            w, h, button._anim_bg_layers, button._anim_bg_frame, tiny_pixmap=button._anim_bg_tiny
        )
    else:
        bg = BackgroundGenerator.generate(w, h, seed=seed, light_mode=False)  # its text is always white
    painter.drawPixmap(0, 0, bg)
    _shade_text(painter, button, readable(accent)[0])


def _draw_media(painter, button):
    """The light field (unless there is album art) and the controls; on a 1x1 the icon is the control.

    DashboardButton._media_action_at decides what a click does, so the two must agree.
    """
    w, h = button.width(), button.height()
    if button.picture is None and tile_tone(button) == 'on':
        _draw_media_background(painter, button, button.rect(), _media_accent(button))
    if button.span_x == 1 and button.span_y == 1:
        return
    play_icon = _media_play_icon(button._state)
    if button.span_x == 1:  # play in the upper half, previous and next below it
        y, size = h / 2 + 18, 34
        play = (play_icon, w / 2, h / 4, 44)
    else:
        y, size = (_ICON_Y, 32) if button.span_y == 1 else (h / 2, 44)
        play = (play_icon, w / 2, y, size)
    edge = 9 + size / 2
    controls = (Icons.PREVIOUS, edge, y, size), play, (Icons.NEXT, w - edge, y, size)
    for icon, x, y, size in controls:
        _draw_control(painter, button, icon, QRectF(x - size / 2, y - size / 2, size, size))


def _draw_control(painter, button, icon: str, circle: QRectF):
    if button.picture is not None:  # white on a cover of any colour
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0, 120))
        painter.drawEllipse(circle)
    painter.setFont(get_mdi_font(24 if circle.width() < 40 else 32))
    painter.setPen(_ink(button.value_label))
    painter.drawText(circle, Qt.AlignmentFlag.AlignCenter, icon)


# ── Sun tile ──


def _draw_sun(painter, button):
    """An arc with the sun or the moon travelling along it."""
    arc_rect = _draw_sun_track(painter, _sun_square(button), _drawing_colors(button)[1])
    above = button.sun_state == 'above_horizon'
    fraction = (_day_fraction if above else _night_fraction)(button.sun_next_rising, button.sun_next_setting)
    if fraction is not None:
        pulse = (1.0 + math.sin(button.sun_pulse_phase * 2.0 * math.pi)) / 2.0
        (_draw_sun_dot if above else _draw_moon)(painter, arc_rect, fraction * button.entry_fraction, pulse)


WIDE_DRAWING = 76  # how wide the sun's arc or the line of a day is beside the text


def _sun_square(button) -> QRectF:
    """A square whose top half holds the arc: in the icon's place on a narrow tile."""
    if button.span_x >= 2:
        square = _corner(button, WIDE_DRAWING, WIDE_DRAWING / 2)
        square.setHeight(WIDE_DRAWING)
        return square
    size = min(button.width() - 18, 2 * (button.name_label.y() - 15))
    return QRectF(button.width() - 9 - size if is_rtl() else 9, 10, size, size)


def _parse_iso(text: str):
    return datetime.fromisoformat(text.replace('Z', '+00:00'))


def _day_fraction(rising_str, setting_str):
    """0 at sunrise, 1 at sunset; None without both times, 0.5 if they can't be read."""
    if not (rising_str and setting_str):
        return None
    try:
        now = datetime.now(timezone.utc)
        sunrise = _parse_iso(rising_str) - timedelta(days=1)
        total = (_parse_iso(setting_str) - sunrise).total_seconds()
        return max(0.0, min(1.0, (now - sunrise).total_seconds() / total)) if total > 0 else 0.5
    except (AttributeError, TypeError, ValueError, OverflowError):  # missing or malformed timestamps
        return 0.5


def _night_fraction(rising_str, setting_str):
    """0 at the previous sunset, 1 at the next sunrise; like _day_fraction otherwise."""
    if not (rising_str and setting_str):
        return None
    try:
        now = datetime.now(timezone.utc)
        prev_sunset = _parse_iso(setting_str) - timedelta(days=1)
        total = (_parse_iso(rising_str) - prev_sunset).total_seconds()
        return max(0.0, min(1.0, (now - prev_sunset).total_seconds() / total)) if total > 0 else 0.5
    except (AttributeError, TypeError, ValueError, OverflowError):  # missing or malformed timestamps
        return 0.5


def sun_time_remaining(until_str):
    """'5h', '12m' or '2d' until the next sunset/sunrise; None if unknown or past."""
    if not until_str:
        return None
    try:
        secs = int((_parse_iso(until_str) - datetime.now(timezone.utc)).total_seconds())
    except (AttributeError, TypeError, ValueError):  # missing or malformed timestamps
        return None
    if secs <= 0:
        return None
    if secs >= 86400:
        return f"{secs // 86400}d"
    if secs >= 3600:
        return f"{secs // 3600}h"
    return f"{(secs % 3600) // 60}m"


def sun_clock(when) -> str:
    """The time of day of the next sunrise or sunset, as the computer writes times."""
    try:
        local = _parse_iso(when).astimezone()
    except (AttributeError, TypeError, ValueError):
        return ''
    return tile_text.clock(local)


def _draw_sun_track(painter, square: QRectF, color: QColor) -> QRectF:
    """The unfilled top semicircle the sun and moon travel along; returns its rect."""
    thickness = max(6.0, min(square.width() / 10.0, 13.0))
    inset = thickness / 2.0
    arc_rect = square.adjusted(inset, inset, -inset, -inset)
    pen = QPen(color, thickness)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawArc(arc_rect, 0, 180 * 16)
    return arc_rect


def _arc_point(arc_rect: QRectF, r: float, sweep: float = 180.0):
    """Point on the arc: 0 is the left end (sunrise), 0.5 the top (noon), 1 the right end (sunset)."""
    theta = math.radians(90.0 + sweep * (0.5 - r))
    center = arc_rect.center()
    return (
        center.x() + arc_rect.width() / 2 * math.cos(theta),
        center.y() - arc_rect.height() / 2 * math.sin(theta),
    )


def _draw_sun_dot(painter, arc_rect: QRectF, r: float, pulse: float):
    """A sun that is redder and smaller near the horizon, with a softly pulsing glow."""
    x, y = _arc_point(arc_rect, r)
    height = math.sin(r * math.pi)
    color = QColor(255, int(100 + 115 * height), int(20 * (1.0 - height)))
    radius = 5.0 + 2.0 * height
    glow = QColor(color)
    glow.setAlpha(int(22 + 14 * pulse))
    painter.setBrush(QBrush(glow))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawEllipse(QPointF(x, y), radius + 2.5 + 1.0 * pulse, radius + 2.5 + 1.0 * pulse)
    painter.setBrush(QBrush(color))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawEllipse(QPointF(x, y), radius, radius)


def _draw_moon(painter, arc_rect: QRectF, r: float, pulse: float):
    x, y = _arc_point(arc_rect, r)
    radius = 5.0
    painter.setBrush(QBrush(QColor(200, 210, 230, int(15 + 15 * pulse))))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawEllipse(QPointF(x, y), radius + 2.5, radius + 2.5)
    sphere = QPainterPath()
    sphere.addEllipse(QPointF(x, y), radius, radius)
    painter.setBrush(QBrush(QColor(215, 215, 220)))
    painter.setPen(QPen(QColor(0, 0, 0, 90), 1))
    painter.drawPath(sphere)


# ── Dial and edge: how full something is; and how a day went ──


def _draw_dial(painter, button, fraction, marks=()):
    fill, track = _drawing_colors(button)
    size = drawing_size(button)
    thickness = size / 8
    square = _corner(button, size, size * 0.86)  # nothing is drawn below that: it is open at the bottom
    square.setHeight(size)
    DashboardButtonPainter.draw_gauge_arc(painter, square, fraction * button.entry_fraction, fill, track, thickness)
    inset = thickness / 2
    for mark in marks:
        point = QPointF(*_arc_point(square.adjusted(inset, inset, -inset, -inset), mark, 270.0))
        painter.setPen(QPen(QColor(0, 0, 0, 90), 1))
        painter.setBrush(QColor('#ffffff'))
        painter.drawEllipse(point, inset + 1, inset + 1)


def _draw_edge(painter, button):
    """The tile itself is the glass: its edge is lit up to the level."""
    fill, track = _drawing_colors(button)
    track.setAlpha(20)  # a tile has an edge of its own
    rect = QRectF(button.rect())
    line = rect.adjusted(1.5, 1.5, -1.5, -1.5)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(track, 3))
    painter.drawRoundedRect(line, 10.5, 10.5)
    painter.save()
    dark = rect.height() * (1 - button.edge * button.entry_fraction)
    painter.setClipRect(rect.adjusted(0, dark, 0, 0), Qt.ClipOperation.IntersectClip)
    painter.setPen(QPen(fill, 3))
    painter.drawRoundedRect(line, 10.5, 10.5)
    painter.restore()


def _draw_values(painter, button):
    """A sensor's reading in the style chosen for it, a thermostat's dial, a calendar's day, or a person's picture."""
    if button.portrait is not None:
        _draw_portrait(painter, button)
    elif button.dial is not None:
        _draw_dial(painter, button, *button.dial)
    elif button.edge is not None:
        _draw_edge(painter, button)
    elif button.day:
        _draw_day(painter, button)
    elif button.day_line is not None:
        _draw_day_line(painter, button, *button.day_line)


def _draw_portrait(painter, button):
    """A person's picture in a circle, where other tiles have their icon."""
    size = 28 if button.span_y == 1 else 44
    circle = QRectF(button.width() - 9 - size if is_rtl() else 9, 8, size, size)
    ratio = button.devicePixelRatioF()
    crop, x, y = cover_crop(button.portrait, round(size * ratio), round(size * ratio))
    path = QPainterPath()
    path.addEllipse(circle)
    painter.save()
    painter.setClipPath(path, Qt.ClipOperation.IntersectClip)
    painter.drawPixmap(circle, crop, QRectF(x, y, size * ratio, size * ratio))
    painter.restore()


def _draw_day_line(painter, button, now: float, events):
    """Today from midnight to midnight: a block for each event, and a dot of colour for now."""
    fill, track = _drawing_colors(button)
    line = _slim_line(button)
    painter.setPen(Qt.PenStyle.NoPen)

    def block(start: float, end: float, color: QColor):
        width = max(line.height() + 2, (end - start) * line.width())  # a short event is still more than a dot
        x = min(start * line.width(), line.width() - width)
        x = line.right() - x - width if is_rtl() else line.x() + x
        painter.setBrush(color)
        painter.drawRoundedRect(QRectF(x, line.y(), width, line.height()), line.height() / 2, line.height() / 2)

    block(0, 1, track)
    for start, end in events:
        block(start, end, _ink(button.state_label))
    x = 4 + now * button.entry_fraction * (line.width() - 8)
    painter.setPen(QPen(QColor(0, 0, 0, 90), 1))  # or a white dot can't be seen on a white block
    painter.setBrush(fill)
    painter.drawEllipse(QPointF(line.right() - x if is_rtl() else line.x() + x, line.center().y()), 4, 4)


def _draw_date(painter, button):
    """Today's date on the page of the calendar icon."""
    painter.setFont(tile_text.text_font(9, QFont.Weight.Bold))
    painter.setPen(_ink(button.value_label))
    middle = 9 + TILE_ICON * 9 / 24  # the icon is 18 of 24 parts wide, and its page is a little below its middle
    page = QRectF(
        button.width() - middle - 10 if is_rtl() else middle - 10, _ICON_Y - 10 + TILE_ICON * 1.5 / 24, 20, 20
    )
    painter.drawText(page, Qt.AlignmentFlag.AlignCenter, button.date)


def _draw_day(painter, button):
    """A calm grey line of the last 24 hours, with a dot of colour for now."""
    hours = button.day
    if button.span_y == 1:
        area = _corner(button, WIDE_DRAWING, 30) if button.span_x >= 2 else _beside_icon(button, 18)
    else:
        area = QRectF(9, 40, button.width() - 18, _text_top(button) - 40)
        spare = max(8.0, area.height() - (48 if button.large else 32))
        area.adjust(0, spare / 2, 0, -spare / 2)
    low, high = min(hours), max(hours)
    if button._attributes.get('unit_of_measurement') == '%':
        low, high = 0, max(100, high)
    elif 0 <= low < high / 2:
        low = 0  # power, or what a meter counted: the height is the amount
    elif high - low < abs(high) / 10:  # a steady temperature is a steady line, not a mountain
        low, high = (low + high) / 2 - abs(high) / 20, (low + high) / 2 + abs(high) / 20
    radius = 4 if button.span_x * button.span_y > 1 else 3
    step, scale = (area.width() - radius) / 24, area.height() / ((high - low) or 1)
    points = []
    for ago, value in enumerate(reversed(hours[-25:])):
        x = ago * step + radius
        points.append(QPointF(area.x() + x if is_rtl() else area.right() - x, area.bottom() - (value - low) * scale))
    line = QPainterPath(points[0])
    rises = [0.0, *((after - this).y() for this, after in zip(points, points[1:], strict=False)), 0.0]
    # Level where it turns around, so the smooth line goes through every reading and never past one.
    slopes = [2 * a * b / (a + b) / 3 if a * b > 0 else 0.0 for a, b in zip(rises, rises[1:], strict=False)]
    third = (points[1] - points[0]).x() / 3
    for i, (this, after) in enumerate(zip(points, points[1:], strict=False)):
        line.cubicTo(this + QPointF(third, slopes[i]), after - QPointF(third, slopes[i + 1]), after)
    ink = QColor(_ink(button.state_label))
    ink.setAlpha(170)
    pen = QPen(ink, 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    dot = points[0]
    if button.entry_fraction < 1:  # the dot is on its way here from yesterday: one dash, from there to the dot
        dot = line.pointAtPercent(1 - button.entry_fraction)
        length = line.length() / pen.widthF()
        pen.setDashPattern([length, length])
        pen.setDashOffset(length * (1 + button.entry_fraction))  # the path starts at now
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPath(line)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(_drawing_colors(button)[0])
    painter.drawEllipse(dot, radius, radius)
