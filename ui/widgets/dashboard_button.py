from PyQt6.QtWidgets import (
    QFrame,
    QVBoxLayout,
    QLabel,
    QApplication,
    QGraphicsDropShadowEffect,
    QMenu,
    QGraphicsEffect,
    QStyle,
)
from PyQt6.QtCore import (
    Qt,
    QPoint,
    QPointF,
    pyqtSignal,
    QPropertyAnimation,
    QEasingCurve,
    QMimeData,
    QByteArray,
    QDataStream,
    QIODevice,
    pyqtProperty,
    QRectF,
    QTimeLine,
    QTimer,
    QRect,
    QSize,
)
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QDrag, QPixmap, QPainter, QCursor, QPainterPath
from ui.icons import TILE_ICON, get_icon, get_mdi_font, Icons, get_icon_for_type, tile_icon, weather_icon
from core.utils import SYSTEM_FONT
from core.localization_manager import is_rtl, t
from core.temperature_utils import format_temperature, is_temperature_entity
from ui import motion
from ui.styles import round_menu
from ui.theme_manager import ThemeManager
from ui.widgets.dashboard_button_painter import (
    WIDE_DRAWING,
    DashboardButtonPainter,
    drawing_size,
    printer_values,
    sun_clock,
    sun_time_remaining,
)
from ui.widgets.dashboard_button_styles import DashboardButtonStyleManager, tile_tone
from ui.visuals.weather_sky import SKIES
from ui.widgets import appliance, calendar_text, tile_text, timer_text
import math
import re
import time

# Custom MIME type for drag and drop
MIME_TYPE = "application/x-hatray-slot"

_MANTISSA_RE = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)")
_EXPONENT_RE = re.compile(r"[eE][+-]?\d+")
# A unit may not start with a character that would make the number just the
# front of something else ("12:34", "2024-05-01", "1.2.3").
_NOT_A_UNIT_START = frozenset("0123456789:.-/+")


def _split_number_and_unit(text: str):
    """(number, unit) text of a 'NUMBER [UNIT]' string, or None if it isn't one.

    An exponent belongs to the number unless that leaves an invalid unit, in
    which case it is read as the start of the unit ("6e1 +%" is 6 "e1 +%").
    """
    mantissa = _MANTISSA_RE.match(text)
    if not mantissa:
        return None
    exponent = _EXPONENT_RE.match(text, mantissa.end())
    cuts = (exponent.end(), mantissa.end()) if exponent else (mantissa.end(),)
    for cut in cuts:
        unit = text[cut:]
        rest = unit.lstrip()
        if not rest or rest[0] not in _NOT_A_UNIT_START:
            return text[:cut], unit
    return None


# Tile types that show the raw HA state, with the state to assume when it is missing
_RAW_STATE_DEFAULTS = {
    '3d_printer': 'unknown',  # the painter pulls the rest from the dashboard's _entity_states
    'lawn_mower': 'unknown',
    'vacuum': 'unknown',
    'alarm_control_panel': 'disarmed',
    'automation': 'off',
    'person': 'unknown',
    'select': 'unknown',
    'timer': 'unknown',
}

# Tile type -> (signal that opens its overlay, whether the signal also carries the config)
_OVERLAY_REQUESTS = {
    'climate': ('climate_requested', False),
    'input_number': ('number_requested', False),
    'weather': ('weather_requested', False),
    'calendar': ('calendar_requested', False),
    'camera': ('camera_requested', True),
    '3d_printer': ('printer_requested', True),
    'lawn_mower': ('mower_requested', False),
    'vacuum': ('vacuum_requested', False),
    'alarm_control_panel': ('alarm_requested', False),
    'humidifier': ('card_requested', False),
    'select': ('card_requested', False),
    'timer': ('card_requested', False),
    'water_heater': ('card_requested', False),
}


# Home Assistant leaves the icon out when it follows from the device class.
_DEVICE_CLASS_ICONS = {
    'battery': 'battery',
    'carbon_dioxide': 'molecule-co2',
    'current': 'current-ac',
    'door': 'door',
    'energy': 'lightning-bolt',
    'gas': 'meter-gas',
    'humidity': 'water-percent',
    'illuminance': 'brightness-5',
    'moisture': 'water',
    'monetary': 'cash',
    'motion': 'motion-sensor',
    'occupancy': 'home-account',
    'power': 'flash',
    'pressure': 'gauge',
    'signal_strength': 'wifi',
    'temperature': 'thermometer',
    'timestamp': 'clock-outline',
    'voltage': 'sine-wave',
    'water': 'water',
    'wind_speed': 'weather-windy',
    'window': 'window-closed',
}

_TILE_MARGIN = 9


class _NameLabel(QLabel):
    """A label whose lines sit closer together than QLabel can set them: two must fit a small tile."""

    def _line_height(self) -> int:
        pixels = self.font().pixelSize()
        return pixels + 2 if pixels > 0 else self.fontMetrics().height()

    def sizeHint(self) -> QSize:
        # 2 more for the tails of letters like g and y
        return QSize(super().sizeHint().width(), self._line_height() * (self.text().count('\n') + 1) + 2)

    def minimumSizeHint(self) -> QSize:
        return QSize(0, self.sizeHint().height())

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setFont(self.font())
        painter.setPen(self.palette().color(self.foregroundRole()))
        painter.setLayoutDirection(Qt.LayoutDirection.LayoutDirectionAuto)  # that of the text
        align = QStyle.visualAlignment(self.layoutDirection(), self.alignment()) & Qt.AlignmentFlag.AlignHorizontal_Mask
        lines, height = self.text().split('\n'), self._line_height()
        top = (self.height() - 2 - height * len(lines)) // 2
        for index, line in enumerate(lines):
            box = QRect(0, top + index * height, self.width(), height)
            painter.drawText(box, align | Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextDontClip, line)


def pip_camera_entity(cfg: dict | None) -> str:
    """The camera a tile config can pop out into picture-in-picture, or ''."""
    cfg = cfg or {}
    if cfg.get('type') == 'camera':
        entity_id = cfg.get('entity_id') or ''
    elif cfg.get('type') == '3d_printer':
        entity_id = cfg.get('printer_camera_entity') or ''
    else:
        return ''
    return entity_id if entity_id.startswith('camera.') else ''


def _media_thirds_action(x: float, width: float) -> str:
    """Left third: previous, right third: next, middle: play/pause."""
    if x < width / 3:
        return 'media_previous_track'
    if x > (width / 3) * 2:
        return 'media_next_track'
    return 'media_play_pause'


def _parse_sensor_value(raw, precision=1):
    """Split a sensor state string into (number, unit, formatted).

    Returns (None, '', str(raw)) for non-numeric values.
    """
    if raw is None:
        return None, '', '--'
    text = str(raw)
    parts = _split_number_and_unit(text)
    if parts is None:
        return None, '', text
    try:
        num = float(parts[0])
    except (ValueError, TypeError):
        return None, '', text
    unit = parts[1].strip()
    # Never more decimals than Home Assistant sent: "1342", not "1342.0".
    sent = 5 if 'e' in parts[0].lower() else len(parts[0].partition('.')[2])
    formatted_num = f"{num:.{min(precision, sent)}f}"
    return num, unit, tile_text.with_unit(formatted_num, unit)


def _number(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None  # "nan" is a float too


def _compute_fraction(num, vmin, vmax):
    """Return clamped (num - vmin)/(vmax - vmin) in [0, 1], or None if undefined."""
    if num is None:
        return None
    try:
        span = float(vmax) - float(vmin)
    except (TypeError, ValueError):
        return None
    if span <= 0:
        return None
    return max(0.0, min(1.0, (float(num) - float(vmin)) / span))


class ButtonMorphEffect(QGraphicsEffect):
    """Single compositing effect that handles both drag-fade opacity and spring-resize scale.

    Qt only allows one QGraphicsEffect per widget, so this combines both concerns.
    Disabled by default; auto-enabled when either opacity < 1 or scale != 1.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._opacity = 1.0
        self._sx = 1.0
        self._sy = 1.0

    # --- pyqtProperty accessors so QPropertyAnimation can drive them ---

    def get_sx(self):
        return self._sx

    def set_sx(self, v):
        self._sx = v
        self.update()

    sx = pyqtProperty(float, get_sx, set_sx)

    def get_sy(self):
        return self._sy

    def set_sy(self, v):
        self._sy = v
        self.update()

    sy = pyqtProperty(float, get_sy, set_sy)

    def get_opacity(self):
        return self._opacity

    def set_opacity_prop(self, v):
        self._opacity = v
        self.update()

    opacity_prop = pyqtProperty(float, get_opacity, set_opacity_prop)

    def _refresh_enabled(self):
        needs = self._opacity < 0.999 or abs(self._sx - 1.0) > 0.003 or abs(self._sy - 1.0) > 0.003
        self.setEnabled(needs)

    def boundingRectFor(self, source_rect):
        # Small extra margin so a brief spring overshoot isn't clipped.
        m = max(source_rect.width(), source_rect.height()) * 0.08 + 4
        return source_rect.adjusted(-m, -m, m, m)

    def draw(self, painter):
        px, offset = self.sourcePixmap(Qt.CoordinateSystem.LogicalCoordinates)
        if px.isNull():
            return
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.setOpacity(self._opacity)
        painter.scale(self._sx, self._sy)  # from the top left, so the tile grows toward its resize handle
        painter.drawPixmap(offset, px)


class DashboardButton(QFrame):
    """Button or widget in the grid."""

    clicked = pyqtSignal(dict)
    dropped = pyqtSignal(int, int)  # target_slot, source_slot
    edit_requested = pyqtSignal(int)
    duplicate_requested = pyqtSignal(int)
    clear_requested = pyqtSignal(int)
    move_to_page_requested = pyqtSignal(int, int)  # slot, target_page
    dimmer_requested = pyqtSignal(int, QRect)  # slot, geometry
    climate_requested = pyqtSignal(int, QRect)  # slot, geometry
    number_requested = pyqtSignal(int, QRect)  # slot, geometry
    weather_requested = pyqtSignal(int, QRect)  # slot, geometry
    calendar_requested = pyqtSignal(int, QRect)  # slot, geometry
    printer_requested = pyqtSignal(int, QRect, dict)  # slot, geometry, config
    camera_requested = pyqtSignal(int, QRect, dict)  # slot, geometry, config
    pip_requested = pyqtSignal(str, str)  # camera entity_id, title
    volume_requested = pyqtSignal(int, QRect)  # slot, geometry (for volume overlay)
    mower_requested = pyqtSignal(int, QRect)  # slot, geometry (for mower overlay)
    vacuum_requested = pyqtSignal(int, QRect)  # slot, geometry (for vacuum overlay)
    alarm_requested = pyqtSignal(int, QRect)  # slot, geometry (for alarm control panel overlay)
    card_requested = pyqtSignal(int, QRect)  # slot, geometry (for every type without a signal of its own)
    volume_scroll = pyqtSignal(str, float)  # entity_id, new_volume (for scroll wheel)
    media_command_requested = pyqtSignal(dict)
    resize_requested = pyqtSignal(int, int, int)  # slot, span_x, span_y
    resize_finished = pyqtSignal()
    drag_active_changed = pyqtSignal(bool)  # True while this tile is being dragged

    updates_held = False  # True while several things change at once: draw the result, not every step

    def __init__(self, slot: int, config: dict | None = None, theme_manager=None, parent=None):
        super().__init__(parent)
        self.slot = slot
        self.config = config or {}
        # Load span from config or default to 1
        self.span_x = self.config.get('span_x', 1)
        self.span_y = self.config.get('span_y', 1)

        self._page_count = 1
        self._current_page = 0

        self.theme_manager = theme_manager
        self._show_border_effect = False
        self._show_dimming = False
        self.refresh_indicators_enabled = False
        self._brightness = 255
        self._attributes = {}  # what Home Assistant last sent with the state
        self.temperature_unit_preference = "celsius"

        # Internal state
        self._state = "off"
        self._entity_unavailable = False
        self._connection_lost = False
        self._value = None
        self._ha_icon = None  # Icon from Home Assistant state
        self._media_state = {}  # Full media player state

        # Sun entity state
        self.sun_state = 'unknown'
        self.sun_next_rising = None
        self.sun_next_setting = None
        self.sun_elevation = 0.0
        self.sun_rising = False
        self.sun_pulse_phase = 0.0
        self._album_art = None  # QPixmap for album art
        self._drag_start_pos = None
        self._is_resizing = False
        self._resize_start_span = (1, 1)

        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)

        # Camera resize optimization
        self._last_camera_pixmap = None
        self._cached_display_pixmap = None

        # Resize handle animation
        self._resize_handle_opacity = 0.0
        self.resize_anim = QPropertyAnimation(self, b"resize_handle_opacity")
        self.resize_anim.setDuration(motion.TOUCH)

        # Input number blink animation
        self._input_blink_opacity = 0.0
        self.input_blink_anim = QPropertyAnimation(self, b"input_blink_opacity")
        self.input_blink_anim.setDuration(motion.CHANGE)
        self.input_blink_anim.setKeyValueAt(0, 0.0)
        self.input_blink_anim.setKeyValueAt(0.5, 0.3)
        self.input_blink_anim.setKeyValueAt(1, 0.0)

        # Click feedback animation
        self._content_opacity = 0.0
        self._anim_progress = 0.0
        self.anim = QPropertyAnimation(self, b"anim_progress")
        self.anim.setDuration(motion.GLOW)
        self.anim.setEasingCurve(QEasingCurve.Type.InOutQuad)

        # Script pulse animation
        self._pulse_opacity = 0.0
        self.pulse_anim = QPropertyAnimation(self, b"pulse_opacity")
        self.pulse_anim.setDuration(motion.GLOW)
        self.pulse_anim.setKeyValueAt(0, 0.0)
        self.pulse_anim.setKeyValueAt(0.5, 0.8)
        self.pulse_anim.setKeyValueAt(1, 0.0)

        # Per-tile refresh indicator (opt-in, Settings > Appearance > Options):
        # a quick fade marking a live push from Home Assistant landed on this tile.
        self._refresh_flash_opacity = 0.0  # current dot opacity (0 = invisible, 1 = fully lit); animated below
        self.refresh_flash_anim = QPropertyAnimation(self, b"refresh_flash_opacity")
        self.refresh_flash_anim.setDuration(
            500
        )  # <-- HOW LONG THE FLASH LASTS, in milliseconds. Raise this to make it linger longer (e.g. 10000 = 10s for screenshots), lower it for a quicker blink.
        self.refresh_flash_anim.setStartValue(1.0)  # opacity at the moment of the flash: 1.0 = fully visible
        self.refresh_flash_anim.setEndValue(0.0)  # opacity once the fade finishes: 0.0 = fully faded out
        self.refresh_flash_anim.setEasingCurve(
            QEasingCurve.Type.OutCubic
        )  # shape of the fade over time: OutCubic = fast at first, then eases out gently (not a constant/linear fade)

        self._reading = None  # a sensor's number as Home Assistant sent it, in the unit of its history
        # A sensor's gauge, perimeter or bar: how full it is drawn, on its way to _sensor_fraction
        self._meter_fraction = 0.0
        self._meter_sensor = None  # the entity it was last drawn for
        self.meter_anim = QPropertyAnimation(self, b"meter_fraction")
        self.meter_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        # How much of what the painter draws (a dial, a line, the sun on its arc) is there yet, after the window
        # opened or the page changed. The drawings multiply by it, so new readings don't get in its way.
        self._entry_fraction = 1.0
        self.entry_anim = QPropertyAnimation(self, b"entry_fraction")
        self.entry_anim.setDuration(motion.SWEEP)
        self.entry_anim.setStartValue(0.0)
        self.entry_anim.setEndValue(1.0)
        self.entry_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        # The weather on a large tile. It plays once and doesn't loop: the window's shadow makes Qt draw every tile
        # again for each frame.
        self.sky_motion = QTimeLine(motion.SKY, self)
        self.sky_motion.setUpdateInterval(50)
        self.sky_motion.valueChanged.connect(lambda _: self.update())

        # A running timer: until another second shows
        self._countdown_timer = QTimer(self)
        self._countdown_timer.setSingleShot(True)
        self._countdown_timer.timeout.connect(self.refresh_countdown)

        # Bounce animation on click
        self._bounce_offset = 0.0
        self.bounce_anim = QPropertyAnimation(self, b"bounce_offset")

        # Long press timer
        self._long_press_timer = QTimer(self)
        self._long_press_timer.setSingleShot(True)
        self._long_press_timer.setInterval(300)  # 300ms hold
        self._long_press_timer.timeout.connect(self._on_long_press)
        self._ignore_release = False

        # Lock hold-to-unlock: unlocking requires a deliberate hold, locking stays instant.
        self._lock_holding = False
        self._lock_hold_progress = 0.0
        self.lock_hold_anim = QPropertyAnimation(self, b"lock_hold_progress")
        self.lock_hold_anim.setDuration(550)
        self.lock_hold_anim.setEasingCurve(QEasingCurve.Type.Linear)
        self._lock_hold_timer = QTimer(self)
        self._lock_hold_timer.setSingleShot(True)
        self._lock_hold_timer.setInterval(550)
        self._lock_hold_timer.timeout.connect(self._on_lock_hold_complete)

        self._border_effect = 'Rainbow'
        self._light_from = None

        # Animated background state (prismatic light field)
        self._anim_bg_timer = QTimer(self)
        self._anim_bg_timer.setInterval(33)  # ~30fps
        self._anim_bg_timer.timeout.connect(self._tick_animated_bg)
        self._anim_bg_frame = 0
        self._anim_bg_layers = None
        self._anim_bg_cache_key = None
        self._anim_bg_anchors = None
        self._anim_bg_tiny = None  # Cached tiny QPixmap (reused every frame)

        self._style_fp = None
        self._content_fp = None

        self.setup_ui()
        self.update_style()

        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        # Disable dropping (handled by parent Dashboard)
        self.setAcceptDrops(False)
        # Context menu
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self.show_context_menu)

        # Single compositing effect — handles both drag-fade and spring-resize
        self._morph_eff = ButtonMorphEffect(self)
        self._morph_eff.setEnabled(False)
        self.setGraphicsEffect(self._morph_eff)

        # Spring morph animations (must come after _morph_eff is created)
        _morph_easing = QEasingCurve(QEasingCurve.Type.OutBack)
        _morph_easing.setOvershoot(0.8)
        self.morph_x_anim = QPropertyAnimation(self._morph_eff, b"sx")
        self.morph_x_anim.setDuration(motion.OPEN)
        self.morph_x_anim.setEasingCurve(_morph_easing)
        self.morph_y_anim = QPropertyAnimation(self._morph_eff, b"sy")
        self.morph_y_anim.setDuration(motion.OPEN)
        self.morph_y_anim.setEasingCurve(_morph_easing)
        self.morph_x_anim.finished.connect(self._on_morph_finished)
        self.morph_y_anim.finished.connect(self._on_morph_finished)

    def set_faded(self, opacity: float):
        """Set drag-fade level (0.0–1.0). Auto-enables the morph effect when needed."""
        if not hasattr(self, '_morph_eff'):
            self._morph_eff = ButtonMorphEffect(self)
            self._morph_eff.setEnabled(False)
            self.setGraphicsEffect(self._morph_eff)
        # Go through the property setter (not the raw field) so the effect
        # schedules a repaint on every opacity change — otherwise mid-fade
        # frames only render where something else invalidates the region,
        # making the fade look stepped/janky.
        self._morph_eff.set_opacity_prop(max(0.0, min(1.0, opacity)))
        self._morph_eff._refresh_enabled()
        if opacity < 1:
            self._rest_sky()  # behind an open card

    def set_opacity(self, opacity: float):
        """Standard public method for setting overall button opacity."""
        self.set_faded(opacity)

    def get_anim_progress(self):
        return self._anim_progress

    def set_anim_progress(self, val):
        self._anim_progress = val
        self.update()  # Trigger repaint

    anim_progress = pyqtProperty(float, get_anim_progress, set_anim_progress)

    def get_pulse_opacity(self):
        return self._pulse_opacity

    def set_pulse_opacity(self, val):
        self._pulse_opacity = val
        self.update()

    pulse_opacity = pyqtProperty(float, get_pulse_opacity, set_pulse_opacity)

    def get_refresh_flash_opacity(self):
        return self._refresh_flash_opacity

    def set_refresh_flash_opacity(self, val):
        self._refresh_flash_opacity = val
        self.update()

    refresh_flash_opacity = pyqtProperty(float, get_refresh_flash_opacity, set_refresh_flash_opacity)

    def flash_refresh_indicator(self):
        """Briefly light the corner dot marking a live Home Assistant push.

        Opt-in (Settings > Appearance > Options). No-ops while a fade is
        already in flight, so a fast-updating entity reads as a steady soft
        pulse rather than a permanently-lit dot.
        """
        if not self.refresh_indicators_enabled:
            return
        if self.refresh_flash_anim.state() == QPropertyAnimation.State.Running:
            return
        self.refresh_flash_anim.start()

    def get_resize_handle_opacity(self):
        return self._resize_handle_opacity

    def set_resize_handle_opacity(self, val):
        self._resize_handle_opacity = val
        self.update()

    resize_handle_opacity = pyqtProperty(float, get_resize_handle_opacity, set_resize_handle_opacity)

    def get_input_blink_opacity(self):
        return self._input_blink_opacity

    def set_input_blink_opacity(self, val):
        self._input_blink_opacity = val
        self.update()

    input_blink_opacity = pyqtProperty(float, get_input_blink_opacity, set_input_blink_opacity)

    def get_meter_fraction(self):
        return self._meter_fraction

    def set_meter_fraction(self, val):
        self._meter_fraction = val
        if self.config.get('type') == 'widget':
            self._place_meter()
        self.update()

    meter_fraction = pyqtProperty(float, get_meter_fraction, set_meter_fraction)

    def get_lock_hold_progress(self):
        return self._lock_hold_progress

    def set_lock_hold_progress(self, val):
        self._lock_hold_progress = val
        self.update()

    lock_hold_progress = pyqtProperty(float, get_lock_hold_progress, set_lock_hold_progress)

    def get_entry_fraction(self):
        return self._entry_fraction

    def set_entry_fraction(self, val):
        self._entry_fraction = val
        self.update()

    entry_fraction = pyqtProperty(float, get_entry_fraction, set_entry_fraction)

    def get_bounce_offset(self):
        return self._bounce_offset

    def set_bounce_offset(self, val):
        self._bounce_offset = val
        left, top, right, bottom = self._margins
        self.layout().setContentsMargins(left, top + int(val), right, bottom - int(val))

    bounce_offset = pyqtProperty(float, get_bounce_offset, set_bounce_offset)

    def get_show_dimming(self):
        return self._show_dimming

    def set_show_dimming(self, val):
        if self._show_dimming != val:
            self._show_dimming = val
            self.update_style()

    show_dimming = pyqtProperty(bool, get_show_dimming, set_show_dimming)

    def _start_size_morph(self, old_w: int, old_h: int, w: int, h: int):
        """Spring from the size the button visually has right now to its new size.

        The start scale accounts for a morph that is still running, so chained
        resizes stay smooth.
        """
        start_sx = (self._morph_eff._sx * old_w) / w if w > 0 else 1.0
        start_sy = (self._morph_eff._sy * old_h) / h if h > 0 else 1.0
        self.morph_x_anim.stop()
        self.morph_y_anim.stop()
        self._morph_eff._sx = start_sx
        self._morph_eff._sy = start_sy
        self._morph_eff.setEnabled(True)
        for anim, start, axis in ((self.morph_x_anim, start_sx, '_sx'), (self.morph_y_anim, start_sy, '_sy')):
            if abs(start - 1.0) > 0.01:
                anim.setStartValue(start)
                anim.setEndValue(1.0)
                anim.start()
            else:
                setattr(self._morph_eff, axis, 1.0)

    def set_spans(self, x, y, animate=False):
        """Update spans and resize widget."""
        old_w = self.width()
        old_h = self.height()
        self.span_x = x
        self.span_y = y
        # Calculate new size based on grid units (90x80) + spacing (8)
        w = 90 * x + (8 * (x - 1))
        h = 80 * y + (8 * (y - 1))
        self.setFixedSize(w, h)

        _will_animate = animate and (old_w != w or old_h != h)

        if _will_animate:
            self._start_size_morph(old_w, old_h, w, h)

        # Re-apply camera image to fit new size immediately
        if self._last_camera_pixmap and not self._last_camera_pixmap.isNull():
            self.set_camera_image(self._last_camera_pixmap)

        # Force content update to adapt layout (1x1 -> 2x1 etc); some sizes show a picture, others don't
        self.update_content()
        self.update_style()

        if _will_animate:
            # Qt already repositioned the labels inside the new larger widget, so
            # sourcePixmap() during the morph shows text in its final position but
            # scaled down — causing a mid-transition glitch.  Hide labels now so
            # the morph only animates the background; restore them in _on_morph_finished.
            self.value_label.hide()
            self.name_label.hide()
            self.state_label.hide()
            self._relabel_after_morph = True

        self.update()

    def _on_morph_finished(self):
        """Disable the morph effect once both animations have settled to 1.0."""
        if (
            self.morph_x_anim.state() != QPropertyAnimation.State.Running
            and self.morph_y_anim.state() != QPropertyAnimation.State.Running
        ):
            self._morph_eff._sx = 1.0
            self._morph_eff._sy = 1.0
            self._morph_eff._refresh_enabled()
            if getattr(self, '_relabel_after_morph', False):
                self._relabel_after_morph = False
                self._content_fp = None  # bypass cache so labels are restored
                self.update_content()

    def trigger_feedback(self, pos=None):
        """Start the feedback animation; the light starts at pos, where the tile was pressed."""
        self._light_from = None if pos is None else QPointF(pos)
        self.anim.stop()
        self.anim.setStartValue(0.0)
        self.anim.setEndValue(1.0)
        self.anim.start()

    def setup_ui(self):
        """Setup the button UI."""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(4)

        # Value label (for widgets) or icon area
        self.value_label = QLabel()
        self.value_label.setObjectName("valueLabel")
        self.value_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.value_label.setTextFormat(Qt.TextFormat.PlainText)  # Security: Prevent HTML injection
        font = QFont(SYSTEM_FONT, 16, QFont.Weight.Bold)
        self.value_label.setFont(font)
        self.value_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

        self.name_label = _NameLabel()
        self.name_label.setObjectName("nameLabel")
        self.name_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.name_label.setTextFormat(Qt.TextFormat.PlainText)  # Security: Prevent HTML injection
        self.name_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

        self.state_label = QLabel()
        self.state_label.setObjectName("stateLabel")
        self.state_label.setTextFormat(Qt.TextFormat.PlainText)  # Security: Prevent HTML injection
        self.state_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

        # Add drop shadows for readability on colored backgrounds
        self._shadow_val = QGraphicsDropShadowEffect()
        self._shadow_val.setBlurRadius(4)
        self._shadow_val.setColor(QColor(0, 0, 0, 140))
        self._shadow_val.setOffset(0, 1)
        self.value_label.setGraphicsEffect(self._shadow_val)

        self._shadow_name = QGraphicsDropShadowEffect()
        self._shadow_name.setBlurRadius(4)
        self._shadow_name.setColor(QColor(0, 0, 0, 140))
        self._shadow_name.setOffset(0, 1)
        self.name_label.setGraphicsEffect(self._shadow_name)

        # Centred by default; _show_tile moves the stretch between the icon and the text.
        layout.addStretch(1)
        layout.addWidget(self.value_label)
        layout.addStretch(0)
        layout.addWidget(self.name_label)
        layout.addWidget(self.state_label)
        layout.addStretch(1)

        self.setFixedSize(90 * self.span_x + (8 * (self.span_x - 1)), 80 * self.span_y + (8 * (self.span_y - 1)))
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        self.update_content()

    def play_entry_animation(self, hold: bool = False):
        """Let what the tile draws grow from nothing; hold only empties it. Weather moves a while."""
        self.entry_anim.stop()
        self.set_entry_fraction(1.0)  # also if there is nothing to draw any more since it was emptied
        if not (motion.decorate and self.config.get('entry_animation', True)):
            return
        parts = (self.level, self.dial, self.edge, self.day_line)
        if hold:  # also a tile that has nothing to draw yet
            self.entry_anim.start()
            self.entry_anim.pause()
        elif self.config.get('type') == 'sun' or self.day or any(part is not None for part in parts):
            self.entry_anim.start()
        elif self.sky and self._morph_eff.get_opacity() == 1:
            if self.sky_motion.state() == QTimeLine.State.NotRunning:
                self.sky_motion.start()

    def _rest_sky(self):
        self.sky_motion.stop()
        self.sky_motion.setCurrentTime(0)

    def update_content(self):
        """Update button content from config."""
        if self.updates_held:
            return
        fp = self._content_fingerprint()
        if fp == self._content_fp:
            return
        self._content_fp = fp
        if not self.sky:
            self._rest_sky()
        self._reset_layout_overrides()

        btn_type = self.config.get('type', 'switch') if self.config else None
        if btn_type is None:
            self._update_empty_view()
            return
        if btn_type == 'forbidden':
            self._update_forbidden_view()
            return

        updater = self._VIEW_UPDATERS.get(btn_type)
        if self.offline:
            self._update_offline_view()
        elif updater is None:
            self._update_default_view(btn_type)
        else:
            updater(self)
        self.style().unpolish(self)
        self.style().polish(self)
        self._update_anim_bg_timer()
        self.update()  # what the painter draws around the labels

    def _content_fingerprint(self) -> tuple:
        """Everything the content depends on; an unchanged fingerprint skips the rebuild."""
        cfg = self.config
        keys = (
            'type',
            'entity_id',
            'label',
            'display_style',
            'icon',
            'animated_bg',
            'precision',
            'sensor_min',
            'sensor_max',
        )
        return (
            *(cfg.get(key) for key in keys),
            self._state,
            self.offline,
            str(self._value),
            self._ha_icon,
            self.span_x,
            self.span_y,
            self.temperature_unit_preference,
            self.picture is not None,
            self._details(),
            tuple(self.day),
        )

    def _details(self):
        """What some types show besides their state and value."""
        btn_type = self.config.get('type')
        if btn_type == 'media_player':
            attrs = (self._media_state or {}).get('attributes', {})
            return attrs.get('media_title'), attrs.get('media_artist')
        if btn_type == '3d_printer':
            return str(printer_values(self))
        if btn_type == 'sun':
            return self.sun_state, self._sun_countdown()
        if btn_type == 'calendar':
            now = calendar_text.local_now()
            return now.day, calendar_text.tile_text(self.coming_events, now), self._day_line(now)
        if btn_type == 'timer':
            return self._countdown()
        if btn_type == 'person':
            return self.portrait is not None
        return (
            tile_text.percent(btn_type, self._attributes),
            self._attributes.get('battery_level'),
            self.card_button_rect().isNull(),
        )

    @property
    def picture(self) -> QPixmap | None:
        """The camera frame or album art that fills this tile, if there is one to show."""
        btn_type = self.config.get('type')
        candidates = ()
        if btn_type == 'camera' or (btn_type == '3d_printer' and self.span_x >= 2 and self.span_y >= 2):
            candidates = (self._cached_display_pixmap, self._last_camera_pixmap)
        elif btn_type == 'media_player' and (self.span_x >= 2 or self.span_y >= 2) and tile_tone(self) == 'on':
            candidates = (self._album_art,) if self.config.get('show_album_art', True) else ()
        if self.offline:
            return None
        return next((pixmap for pixmap in candidates if pixmap is not None and not pixmap.isNull()), None)

    @property
    def portrait(self) -> QPixmap | None:
        """The picture of a person, which takes the place of the icon unless one was chosen for the tile."""
        wanted = self.config.get('type') == 'person' and self._attributes.get('entity_picture')
        if not wanted or self.config.get('icon') or self.offline:
            return None
        return self._album_art if self._album_art is not None and not self._album_art.isNull() else None

    @property
    def sky(self) -> str | None:
        """The weather that a large weather tile is a picture of."""
        condition = self._value.get('state') if isinstance(self._value, dict) else None
        shown = self.config.get('type') == 'weather' and self.large and not self.offline
        return condition if shown and condition in SKIES else None

    @property
    def day(self) -> list[float]:
        """The last 24 hours of a sensor in the "history" style, up to and including now; empty if not known."""
        if self.config.get('display_style') != 'history' or self._reading is None or self.offline:
            return []
        hours, counted = getattr(self.window(), '_histories', {}).get(self.config.get('entity_id'), ((), False))
        if self.config.get('type') != 'widget' or len(hours) < 12:
            return []  # of a new sensor there is only a stub to see
        return [*hours] if counted else [*hours, self._reading]

    @property
    def coming_events(self) -> list | None:
        """The coming events of this tile's calendar; None while they aren't known."""
        return getattr(self.window(), '_events', {}).get(self.config.get('entity_id'))

    def _day_line(self, now) -> tuple | None:
        wanted = self.config.get('day_line') and self.span_x >= 2 and self.coming_events is not None
        return calendar_text.day_line(self.coming_events, now) if wanted else None

    def _set_stretches(self, top: int, middle: int, bottom: int):
        """The space above the icon or value, between it and the name, and below everything."""
        for index, stretch in ((0, top), (2, middle), (5, bottom)):
            if self.layout().stretch(index) != stretch:
                self.layout().setStretch(index, stretch)

    def _set_margins(self, *margins: int):
        self._margins = margins  # what a bounce returns to
        self.layout().setContentsMargins(*margins)

    def _reset_layout_overrides(self):
        """Back to the centred layout; each view updater sets its own again.

        Runs after the fingerprint check so that a no-op call doesn't tear down a
        layout that won't be re-applied.
        """
        self._set_stretches(1, 0, 1)
        # Drawn by the painter around the labels
        self.level = None  # 0 to 1: the line above the text, or beside the icon
        self.readings = ()  # (icon, text) pairs in the corner across from the icon
        self.dial = None  # (how far it is filled, dots on it): in the corner across from the icon
        self.edge = None  # 0 to 1: along the tile's edge
        self.day_line = None  # (now, today's events) as parts of the day
        self.date = ''  # today's, on the calendar icon
        self.headline = ('', 0)  # (text, pixels): the value in large type, above the name
        self._set_margins(8, 8, 8, 8)
        self.layout().setSpacing(4)
        self.value_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.value_label.setContentsMargins(0, 0, 0, 0)
        self.value_label.setMinimumHeight(0)
        self.name_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.state_label.hide()

    def _show_tile(self, type_name: str, icon: str, state, name: str | None = None, max_lines: int = 0, headline=()):
        """The layout most tiles share: icon on top, then the name and the state in words.

        state is one text, or several from long to short: the longest that fits is shown.
        headline is the value a tile of two rows or more has in large type, also from long to short.
        """
        name = self.config.get('label', '') if name is None else name
        states = (state,) if isinstance(state, str) else tuple(state)
        states = tuple(filter(None, states))
        width = self.width_for_text
        if self.span_y == 1 and self.span_x >= 2:
            width -= self._room_for_drawing()
        tall = self.span_y >= 2
        if tall and headline:
            self.headline = tile_text.fit_large(headline, width, 34 if self.large else 28)
        if not name and not self.headline[0]:
            name, states = ''.join(states[:1]), ()

        # The grid itself is never mirrored, so a tile follows the language on its own.
        side = Qt.AlignmentFlag.AlignRight if is_rtl() else Qt.AlignmentFlag.AlignLeft
        leading = side | Qt.AlignmentFlag.AlignAbsolute | Qt.AlignmentFlag.AlignVCenter
        self._set_stretches(0, 1, 0)
        self.layout().setSpacing(0)
        self.value_label.setAlignment(leading)
        self.value_label.setTextFormat(Qt.TextFormat.PlainText)
        lines = 4 if tall else 1 if self.readings else 2
        if self.large and self.dial:
            lines = 3  # else a long value is lifted into the drawing
        elif self.day:
            lines = 2
        lines = min(lines, max_lines or lines)
        # Sizes follow the tile's size only, so that tiles next to each other match whatever they show.
        icon_font, before, after = tile_icon(icon)
        self.value_label.setFont(icon_font)
        self.value_label.setMinimumHeight(TILE_ICON)
        # Not counting the icon's own blank edge, so that it lines up with the text.
        self.value_label.setContentsMargins(*(0, 0, -after, 0) if is_rtl() else (-before, 0, 0, 0))
        self.value_label.setText(icon)

        self.name_label.setAlignment(leading)
        self._set_name(name, 14 if self.large else 12, width, lines)

        for pixels in (13, 12, 11) if self.large else (12, 11):
            font = tile_text.text_font(pixels, QFont.Weight.Normal)
            text, complete = tile_text.fit(states, QFontMetrics(font), width)
            if complete:
                break
        self.state_label.setFont(font)
        self.state_label.setAlignment(leading)
        self.state_label.setText(text)
        # Arabic letters come from a font with taller lines. They take the blank strip below, not the name's place.
        extra = max(0, self.state_label.sizeHint().height() - QFontMetrics(font).height())
        self._set_margins(_TILE_MARGIN, 6, _TILE_MARGIN, max(0, 7 - extra))

        self.setProperty("type", type_name)
        self.value_label.show()
        self.name_label.show()
        self.state_label.setVisible(bool(states))

    @property
    def width_for_text(self) -> int:
        return 90 * self.span_x + 8 * (self.span_x - 1) - 2 * _TILE_MARGIN

    @property
    def large(self) -> bool:
        """Two rows and two columns or more: room for more than the name and the state."""
        return self.span_x >= 2 and self.span_y >= 2

    def _room_for_drawing(self) -> int:
        """What the sun's arc, a dial or the line of a day takes from the text beside it."""
        if (self.config.get('type') == 'sun' and not self.offline) or self.day:
            return WIDE_DRAWING + 13
        return drawing_size(self) + 13 if self.dial is not None else 0

    def _set_name(self, name: str, pixels: int, width: int, max_lines: int = 2):
        # A little smaller before a second line, and smaller again before one long word ("Wohnzimmer") is cut.
        for smaller, count in ((0, 1), (1, 1), (1, max_lines), (2, max_lines)):
            font = tile_text.text_font(pixels - smaller, QFont.Weight.DemiBold)
            lines, complete = tile_text.wrap(name, font, width, count)
            if complete:
                break
        self.name_label.setFont(font)
        self.name_label.setText('\n'.join(lines))

    def _icon_or(self, default: str) -> str:
        """The icon picked for this tile, else Home Assistant's, else the type's own."""
        name = self.config.get('icon') or self._ha_icon
        return get_icon(name) if name else default

    def set_temperature_unit_preference(self, preference: str):
        if self.temperature_unit_preference != preference:
            self.temperature_unit_preference = preference
            self.update_content()

    # --- Animated background helpers ---

    def _update_anim_bg_timer(self):
        """Every frame redraws the whole window, so the timer runs only while something moves that can be seen."""
        light = self.config.get('type') == 'media_player' and self.picture is None and tile_tone(self) == 'on'
        should_run = (light and self.config.get('animated_bg', True) and motion.decorate) or (
            self.config.get('type') == 'sun'
        )
        should_run = should_run and not self.offline
        if should_run and not self._anim_bg_timer.isActive():
            self._anim_bg_timer.start()
        elif not should_run and self._anim_bg_timer.isActive():
            self._anim_bg_timer.stop()

    def _tick_animated_bg(self):
        """Advance animated background by one frame."""
        if self._morph_eff.get_opacity() == 0:
            return  # behind an open card
        self._anim_bg_frame += 1
        if self.config.get('type') == 'sun':
            if motion.decorate:
                self.sun_pulse_phase = (self.sun_pulse_phase + 1.0 / 90.0) % 1.0
            if self._anim_bg_frame % 90 == 0:
                self.update_content()  # the countdown
        self.update()

    def _ensure_anim_bg_layers(self, seed: int):
        """Regenerate animated background layers if cache is stale."""
        cache_key = (seed, self.width(), self.height())
        if self._anim_bg_cache_key == cache_key and self._anim_bg_layers is not None:
            return
        from ui.visuals.background_generator import BackgroundGenerator

        # Never the light version: the text and controls on it are white.
        self._anim_bg_layers = BackgroundGenerator.generate_layers(
            self.width(), self.height(), seed=seed, light_mode=False
        )
        self._anim_bg_anchors = self._anim_bg_layers["anchors"]
        # Cache a tiny pixmap for reuse each frame (avoids allocation per frame)
        scale = 0.15
        tw = max(20, int(self.width() * scale))
        th = max(16, int(self.height() * scale))
        self._anim_bg_tiny = QPixmap(tw, th)
        self._anim_bg_cache_key = cache_key
        self._anim_bg_frame = 0

    def showEvent(self, event):
        super().showEvent(event)
        self._update_anim_bg_timer()
        if self.config.get('type') == 'sun':
            self.update_content()  # the countdown stood still while hidden
        self.refresh_countdown()
        if self.entry_anim.state() == QPropertyAnimation.State.Paused:
            self.play_entry_animation()  # emptied, but the window opened on the settings and not on the grid

    def hideEvent(self, event):
        super().hideEvent(event)
        self._anim_bg_timer.stop()
        self._countdown_timer.stop()
        self._rest_sky()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._anim_bg_cache_key = None  # force regen on next paint

    # --- View Helpers ---

    def _update_empty_view(self):
        """Show add button."""
        self.value_label.setFont(get_mdi_font(TILE_ICON))
        self.value_label.setText(Icons.PLUS)
        self.name_label.setFont(tile_text.text_font(12))
        self.name_label.setText(t("dashboard_button.add"))
        self.value_label.show()
        self.name_label.show()
        self._cached_display_pixmap = None
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.update()

    def _update_offline_view(self):
        """The same look for every tile type; what it last showed can't be trusted."""
        btn_type = self.config.get('type', 'switch')
        self._show_tile(btn_type, self._icon_or(get_icon_for_type(btn_type, 'unknown')), t('tile_state.offline'))

    def _update_forbidden_view(self):
        """Show forbidden icon."""
        self.value_label.setFont(get_mdi_font(29))
        self.value_label.setText(get_icon("block-helper"))
        self.name_label.hide()
        self.value_label.show()
        self._cached_display_pixmap = None
        self.setCursor(Qt.CursorShape.ForbiddenCursor)
        self.update()

    def _update_weather_view(self):
        """The condition and the temperature. A large tile is a picture of the weather; its card has the details."""
        state_obj = self._value if isinstance(self._value, dict) else {}
        attrs = state_obj.get('attributes', {})

        def temperature(precision):
            unit, preference = attrs.get('temperature_unit'), self.temperature_unit_preference
            return format_temperature(attrs.get('temperature', '--'), unit, preference, precision=precision)

        state, headline = temperature(1), (temperature(0),)
        icon = weather_icon(state_obj.get('state', 'unknown'))
        if self.sky:
            icon = ''
        if self.span_y >= 2:
            state = ''  # in large type
        elif self.span_x >= 2:
            self.readings = tile_text.weather_readings(attrs)
        self._show_tile('weather', icon, state, headline=headline)

    def _update_calendar_view(self):
        """What comes next, or what is happening now, with its time in large type on two rows."""
        now = calendar_text.local_now()
        text = calendar_text.tile_text(self.coming_events, now)
        self.day_line = self._day_line(now)
        icon = self._icon_or(Icons.CALENDAR)
        self.date = str(now.day) if icon == Icons.CALENDAR else ''
        big, name, after = text.large
        if self.large:
            self._show_tile('calendar', icon, after, name=name or None, max_lines=2, headline=(big,))
        elif self.span_y >= 2 and tile_text.fit_large((big,), self.width_for_text, 28)[0]:
            self._show_tile('calendar', icon, text.short if text.is_on else name, headline=(big,))
        else:
            self._show_tile('calendar', icon, text.short if self.span_x == 1 else text.long)

    def _countdown(self) -> timer_text.Countdown:
        state = 'unknown' if self._state == 'off' else self._state
        return timer_text.countdown(state, self._attributes, calendar_text.local_now())

    def refresh_countdown(self):
        """Show how much is left of a timer, and look again when that changes."""
        if self.config.get('type') != 'timer':
            return
        self.update_content()
        wait = timer_text.next_change(self._state, self._attributes, calendar_text.local_now())
        if wait is None or self.offline or not self.isVisible():
            self._countdown_timer.stop()
        else:
            self._countdown_timer.start(wait)

    def _update_timer_view(self):
        left = self._countdown()
        self.level = left.part
        states, headline = (f"{left.time} · {left.note[0]}", left.time), ()
        if self.span_y >= 2:
            states, headline = left.note, (left.time,)
        icon = self._icon_or(get_icon_for_type('timer', self._state))
        self._show_tile('timer', icon, states, headline=headline)

    def _update_select_view(self):
        """The option that is chosen, in large type where it fits."""
        option = tile_text.option_word('unknown' if self._state == 'off' and not self._attributes else self._state)
        icon = self._icon_or(get_icon_for_type('select', self._state))
        if self.span_y >= 2 and tile_text.fit_large((option,), self.width_for_text, 28)[0]:
            self._show_tile('select', icon, '', headline=(option,))
        else:
            self._show_tile('select', icon, option)

    def _update_person_view(self):
        icon = '' if self.portrait else self._icon_or(get_icon_for_type('person', self._state))
        self.setCursor(Qt.CursorShape.ArrowCursor)
        lines = 1 if self.portrait and self.span_y == 1 else 0
        self._show_tile('person', icon, self._state_word('person'), max_lines=lines)

    def _update_appliance_view(self):
        """A humidifier or a water heater, laid out like a thermostat."""
        kind = self.config['type']
        reading = appliance.read(kind, self._value or {}, self.temperature_unit_preference)
        states, both = reading.tile_states()
        now, headline = _compute_fraction(reading.now, reading.low, reading.high), ()
        if self.large and now is not None:
            target = None if self._state == 'off' else _compute_fraction(reading.target, reading.low, reading.high)
            self.dial = (now, () if target is None else (target,))
        if self.span_y >= 2 and reading.now is not None:
            headline = (reading.text(reading.now),)
        else:
            states = both
        self._show_tile(kind, self._icon_or(get_icon_for_type(kind, self._state)), states, headline=headline)

    def _update_widget_view(self):
        """Update generic sensor widget."""
        num, _unit, formatted = _parse_sensor_value(self._value, self.config.get('precision', 1))
        vmin = self.config.get('sensor_min', 0.0)
        vmax = self.config.get('sensor_max', 100.0)
        self._sensor_fraction = _compute_fraction(num, vmin, vmax)
        self._sensor_text = formatted
        self._show_meter()

        text, headline = '--' if self._value is None else tile_text.state_word(self._value), ()
        if num is not None:  # a long number loses its decimals, then its unit, before it would be cut
            text = (self._sensor_text, _parse_sensor_value(self._value, 0)[2], f"{num:.0f}")
            if self.span_y >= 2:
                text, headline = '', text
        self._place_meter()
        self._show_tile('widget', self._icon_or(Icons.GAUGE), text, headline=headline)

    def _place_meter(self):
        """The style only says where a reading is drawn; without one (a word, or nothing yet) nothing is."""
        style = self.config.get('display_style') if self._sensor_fraction is not None else None
        self.dial = (self._meter_fraction, ()) if style == 'gauge' else None
        self.level = self._meter_fraction if style == 'bar' else None
        self.edge = self._meter_fraction if style == 'perimeter' else None

    def _show_meter(self):
        """Glide to a new reading; a tile that can't be seen, or just got this sensor, shows it at once."""
        sensor, target, anim = self.config.get('entity_id'), self._sensor_fraction, self.meter_anim
        glide = self.isVisible() and sensor == self._meter_sensor
        self._meter_sensor = sensor
        if target is None or (glide and anim.state() != anim.State.Stopped and anim.endValue() == target):
            return
        anim.stop()
        if not glide:
            self.set_meter_fraction(target)
            return
        anim.setDuration(motion.OPEN)
        anim.setStartValue(self._meter_fraction)
        anim.setEndValue(target)
        anim.start()

    def _update_input_number_view(self):
        """Update view for input_number entities."""
        state_obj = self._value if isinstance(self._value, dict) else {}
        val = state_obj.get('state', '--')
        attrs = state_obj.get('attributes', {})

        try:
            display_val = tile_text.number_text(float(val), attrs, self.temperature_unit_preference)
        except (ValueError, TypeError):
            display_val = val if val == '--' else tile_text.state_word(val)

        lines = 1 if self.span_x >= 2 and self.span_y == 1 else 2  # the - and + are above it
        headline = ()
        if self.large and display_val != '--':
            display_val, headline = '', (display_val,)
            self.level = _compute_fraction(_number(val), _number(attrs.get('min')), _number(attrs.get('max')))
        self._show_tile('input_number', self._icon_or(Icons.GAUGE), display_val, max_lines=lines, headline=headline)

    def _update_climate_view(self):
        state_obj = self._value if isinstance(self._value, dict) else {}
        degrees, states, both = tile_text.climate_text(state_obj, self.temperature_unit_preference)
        headline = ()
        default = {'heating': Icons.FIRE, 'cooling': Icons.SNOWFLAKE}.get(self._state, Icons.THERMOMETER)
        icon = self._icon_or(default)
        attrs = state_obj.get('attributes') or {}
        low, high = _number(attrs.get('min_temp', 7)), _number(attrs.get('max_temp', 35))
        room = _compute_fraction(_number(attrs.get('current_temperature')), low, high)
        if self.large and room is not None:
            # A thermostat dial: filled up to the room's temperature, with a dot at the target.
            targets = () if self._state == 'off' else ('temperature', 'target_temp_low', 'target_temp_high')
            marks = (_compute_fraction(_number(attrs.get(key)), low, high) for key in targets)
            self.dial = (room, tuple(mark for mark in marks if mark is not None))
        if self.span_y >= 2 and degrees:
            headline = (degrees,)
        else:
            states = both
        self._show_tile('climate', icon, states, headline=headline)

    def _update_curtain_view(self):
        icon = self._icon_or(get_icon_for_type('curtain', self._state))
        self._show_with_percent('curtain', icon)

    def _update_script_view(self):
        running = self._state == 'on'
        text = t('tile_state.running') if running else t('button_editor.type.script')
        self._show_tile('script', self._icon_or(Icons.SCRIPT), text)

    def _update_scene_view(self):
        # A scene's state is only when it was last used.
        self._show_tile('scene', self._icon_or(Icons.SCENE_THEME), t('button_editor.type.scene'))

    def _update_media_player_view(self):
        """The speaker and the song. On a 1x1 the icon is the control; the painter draws the controls of larger tiles."""
        title, artist = self._details()
        playing = title and self._state in ('playing', 'paused', 'buffering')
        song = f"{title} · {artist}" if artist and self.span_x >= 2 else title
        states = song if playing else tile_text.state_word(self._state)
        small = self.span_x == 1 and self.span_y == 1
        icon = {'playing': Icons.PAUSE, 'paused': Icons.PLAY}.get(self._state, Icons.PLAY_PAUSE) if small else ''
        self._show_tile('media_player', icon, states, max_lines=0 if small else 1)

    def _update_camera_view(self):
        self._show_tile('camera', '' if self.picture else Icons.VIDEO, '', max_lines=1 if self.picture else 0)

    def _update_3d_printer_view(self):
        values, state = printer_values(self), tile_text.printer_state(self._state)
        word = tile_text.state_word(state)
        states = (word,)
        if 0 < values.progress < 100 and state in ('printing', 'heating', 'preparing', 'paused'):
            self.level = values.progress / 100
            states = (f"{word} · {values.progress:.0f}%", f"{values.progress:.0f}%")
        if self.span_x >= 2 and state not in ('off', 'offline'):
            both = ((Icons.PRINTER_3D_NOZZLE, values.nozzle), (get_icon('heating-coil'), values.bed))
            self.readings = [(icon, text) for icon, text in both if text != '--']
        headline = ()
        if self.span_y >= 2 and self.level is not None and not self.picture:
            states, headline = (word,), (f"{values.progress:.0f}%",)
        name = self.config.get('label') or t('button_editor.type.3d_printer')
        icon = '' if self.picture else Icons.PRINTER_3D
        self._show_tile('3d_printer', icon, states, name=name, headline=headline)

    def _sun_countdown(self) -> str:
        above = self.sun_state == 'above_horizon'
        return sun_time_remaining(self.sun_next_setting if above else self.sun_next_rising) or '--'

    def _update_sun_view(self):
        self.setCursor(Qt.CursorShape.ArrowCursor)
        above = self.sun_state == 'above_horizon'
        icon = headline = ''
        if self.span_x >= 2:
            icon = get_icon('weather-sunset-down' if above else 'weather-sunset-up')
        if self.large:
            headline = sun_clock(self.sun_next_setting if above else self.sun_next_rising)
        what = t('sun.until_sunset') if above else t('sun.until_sunrise')
        self._show_tile('sun', icon, what, name=self._sun_countdown(), headline=(headline,))

    def _update_pin_window_view(self):
        """Pin Window button — icon and state reflect current app pin setting."""
        is_pinned = getattr(self, '_app_config', {}).get('appearance', {}).get('pin_window', False)
        self._state = 'on' if is_pinned else 'off'
        icon = Icons.PIN if is_pinned else get_icon('pin-off')
        self._show_tile('pin_window', icon, tile_text.state_word(self._state), t('button_editor.type.pin_window'))

    def _update_default_view(self, btn_type):
        """Switch, light, fan, lock, alarm, automation, vacuum and mower: icon, name, state."""
        icon = self._icon_or(get_icon_for_type(btn_type, self._state))
        if btn_type in ('switch', 'fan'):
            self._show_with_percent(btn_type, icon)
            return
        if self.span_x >= 2:
            self.readings = tile_text.battery_reading(self._attributes)
        self._show_tile(btn_type, icon, self._state_word(btn_type))

    def _show_with_percent(self, btn_type: str, icon: str):
        """A light, cover or fan. Tiles larger than 1x1 have room for its brightness, position or speed."""
        word, headline = self._state_word(btn_type), ()
        known = self._state not in ('off', 'closed', 'unknown')
        percent = tile_text.percent(btn_type, self._attributes) if known else None
        if percent and self.span_y >= 2:
            headline, self.level = (f"{percent}%",), percent / 100
        elif percent and self.span_x >= 2:
            word = (f"{word} · {percent}%", word)
        lines = 1 if self.span_y == 1 and not self.card_button_rect().isNull() else 0  # the button is above it
        self._show_tile(btn_type, icon, word, max_lines=lines, headline=headline)

    def _state_word(self, btn_type: str) -> str:
        if self.config.get('entity_id', '').startswith(('button.', 'input_button.')):
            return ''  # their state is the time of the last press
        # "off" is also what a tile starts with, and a lock is never off: nothing is known about it yet.
        never_off = btn_type in ('lock', 'curtain', 'vacuum', 'lawn_mower', 'alarm_control_panel', 'person')
        return tile_text.state_word('unknown' if never_off and self._state == 'off' else self._state)

    _VIEW_UPDATERS = {
        'weather': _update_weather_view,
        'calendar': _update_calendar_view,
        'widget': _update_widget_view,
        'climate': _update_climate_view,
        'curtain': _update_curtain_view,
        'script': _update_script_view,
        'scene': _update_scene_view,
        'media_player': _update_media_player_view,
        'camera': _update_camera_view,
        '3d_printer': _update_3d_printer_view,
        'input_number': _update_input_number_view,
        'timer': _update_timer_view,
        'select': _update_select_view,
        'person': _update_person_view,
        'humidifier': _update_appliance_view,
        'water_heater': _update_appliance_view,
        'sun': _update_sun_view,
        'pin_window': _update_pin_window_view,
    }

    @property
    def offline(self) -> bool:
        """True while what the tile last showed can't be trusted."""
        if not self.config or self.config.get('type') in ('pin_window', 'forbidden'):
            return False  # nothing from Home Assistant on these
        return self._connection_lost or self._entity_unavailable

    def set_connection_lost(self, lost: bool):
        if lost != self._connection_lost:
            self._connection_lost = lost
            self._refresh_look()

    def _refresh_look(self):
        self.update_content()
        self.update_style()
        self.update()

    def set_state(self, state: str):
        """Set the state (on/off) for switches."""
        self._state = state
        self.update_content()
        self.update_style()

    def set_value(self, value):
        """Update button value (sensor reading, etc)."""
        if self._value != value:
            self._value = value
            self.update_content()

    def set_ha_icon(self, icon_name: str):
        """Update the icon from Home Assistant state."""
        if self._ha_icon != icon_name:
            self._ha_icon = icon_name
            # Only update content if we are NOT using a custom icon
            if not self.config.get('icon'):
                self.update_content()

    def set_media_state(self, state: dict):
        """Set the full media player state."""
        self._media_state = state
        self._state = state.get('state', 'idle')

        # Update tooltip
        attrs = state.get('attributes', {})
        title = attrs.get('media_title', '')
        artist = attrs.get('media_artist', '')
        if title and artist:
            self.setToolTip(t("dashboard_button.media.now_playing", info=f"{artist} \u2014 {title}"))
        elif title:
            self.setToolTip(t("dashboard_button.media.now_playing", info=title))
        else:
            self.setToolTip('')

        self.update_content()
        self.update_style()
        self.update()  # Trigger repaint for custom painting

    def set_album_art(self, pixmap):
        """Set the album art pixmap."""
        self._album_art = pixmap
        self._refresh_look()

    def reset_state(self):
        """Reset internal state to default."""
        self._state = "off"
        self._entity_unavailable = False
        self._value = None
        self._brightness = 255
        self._attributes = {}
        self._reading = None
        self._ha_icon = None
        self._media_state = {}
        self._album_art = None
        self._last_camera_pixmap = None
        self._cached_display_pixmap = None

        # Stop animations and reset counters
        self.anim.stop()
        self._anim_progress = 0.0

        self.input_blink_anim.stop()
        self._input_blink_opacity = 0.0

        self.pulse_anim.stop()
        self._pulse_opacity = 0.0

        self.refresh_flash_anim.stop()
        self._refresh_flash_opacity = 0.0

        self.resize_anim.stop()
        self._resize_handle_opacity = 0.0

        self.bounce_anim.stop()
        self.set_bounce_offset(0.0)

        self.update_content()
        self.update_style()

    def apply_ha_state(self, state: dict):
        """Apply Home Assistant state to the button."""
        if not state:
            return
        attributes = state.get('attributes', {})
        self._attributes = attributes
        btn_type = self.config.get('type', 'switch')
        icon = attributes.get('icon')
        if not icon and btn_type == 'widget':
            icon = _DEVICE_CLASS_ICONS.get(attributes.get('device_class'))
        if icon:
            self.set_ha_icon(icon)

        # A printer that is switched off reads "unavailable"; its tile has its own view for that.
        unavailable = state.get('state') == 'unavailable' and btn_type != '3d_printer'
        if unavailable != self._entity_unavailable:
            self._entity_unavailable = unavailable
            self._refresh_look()

        if btn_type in _RAW_STATE_DEFAULTS:
            # The raw HA state drives both the view text and the "on" styling.
            self.set_state(state.get('state', _RAW_STATE_DEFAULTS[btn_type]))
            self.refresh_countdown()
            return
        applier = self._STATE_APPLIERS.get(btn_type)
        if applier is None:
            self._apply_toggle_state(state, attributes)  # switch/light/fan/script/scene/lock
        else:
            applier(self, state, attributes)

    def _apply_widget_state(self, state: dict, attributes: dict):
        value = state.get('state', '--')
        unit = attributes.get('unit_of_measurement', '')
        self._reading = _number(value)
        if is_temperature_entity(attributes):
            self.set_value(
                format_temperature(
                    value, unit, self.temperature_unit_preference, precision=self.config.get('precision', 1)
                )
            )
            return
        if attributes.get('device_class') in ('door', 'garage_door', 'opening', 'window'):
            value = {'on': 'open', 'off': 'closed'}.get(value, value)
        try:
            float(value)
            numeric = True
        except (TypeError, ValueError):
            numeric = False
        # Only numbers carry the unit; "unavailable"/"on"/"12:34" are shown as-is
        self.set_value(f"{value}{unit}" if numeric else str(value))

    def _apply_climate_state(self, state: dict, attributes: dict):
        self._value = state  # the view needs the room temperature, the target and the unit
        self.set_state(tile_text.climate_activity(state))

    def _apply_appliance_state(self, state: dict, attributes: dict):
        self._value = state  # the view needs what it measures, the target and the modes
        self.set_state(appliance.read(self.config['type'], state, self.temperature_unit_preference).activity)

    def _apply_curtain_state(self, state: dict, attributes: dict):
        self.set_state(state.get('state', 'closed'))

    def _apply_weather_state(self, state: dict, attributes: dict):
        self.set_weather_state(state)  # needs the full object for the forecast attributes

    def _apply_calendar_state(self, state: dict, attributes: dict):
        self.refresh_calendar()  # Home Assistant's state is also "on" during an event of whole days

    def refresh_calendar(self):
        """After new events, and as time passes."""
        is_on = calendar_text.tile_text(self.coming_events, calendar_text.local_now()).is_on
        self.set_state('on' if is_on else 'off')

    def _apply_input_number_state(self, state: dict, attributes: dict):
        self._value = state
        self.update_content()

    def _apply_media_state(self, state: dict, attributes: dict):
        self.set_media_state(state)

    def _apply_sun_state(self, state: dict, attributes: dict):
        self.sun_state = state.get('state', 'unknown')
        self.sun_next_rising = attributes.get('next_rising')
        self.sun_next_setting = attributes.get('next_setting')
        self.sun_elevation = float(attributes.get('elevation', 0.0))
        self.sun_rising = bool(attributes.get('rising', False))
        self.update_content()
        self.update()

    def _apply_toggle_state(self, state: dict, attributes: dict):
        self.set_state(state.get('state', 'off'))
        # Brightness drives the optional dimming effect
        self._brightness = attributes.get('brightness', 255)
        if self._show_dimming:
            self.update_style()

    _STATE_APPLIERS = {
        'widget': _apply_widget_state,
        'climate': _apply_climate_state,
        'humidifier': _apply_appliance_state,
        'water_heater': _apply_appliance_state,
        'curtain': _apply_curtain_state,
        'weather': _apply_weather_state,
        'calendar': _apply_calendar_state,
        'input_number': _apply_input_number_state,
        'media_player': _apply_media_state,
        'sun': _apply_sun_state,
    }

    def set_weather_state(self, state_obj: dict):
        """Set full weather state object."""
        self._value = state_obj
        self.update_content()
        self.update_style()

    def set_camera_image(self, pixmap):
        """Set camera image from QPixmap."""
        self._last_camera_pixmap = pixmap

        if not pixmap or pixmap.isNull():
            return

        # Scale and crop to fill button with rounded corners
        btn_size = self.size()
        if btn_size.isEmpty():
            return

        # 1. Cache Path (Avoid QPainterPath recreation)
        if not hasattr(self, '_cached_path') or getattr(self, '_cached_path_size', None) != btn_size:
            self._cached_path = QPainterPath()
            self._cached_path.addRoundedRect(QRectF(0, 0, btn_size.width(), btn_size.height()), 12, 12)
            self._cached_path_size = btn_size
            # Invalidate pixmap cache if size changed
            self._cached_display_pixmap = None

        # 2. Reuse Pixmap (Avoid QPixmap recreation)
        if self._cached_display_pixmap and self._cached_display_pixmap.size() == btn_size:
            rounded = self._cached_display_pixmap
        else:
            rounded = QPixmap(btn_size)
            self._cached_display_pixmap = rounded

        rounded.fill(Qt.GlobalColor.transparent)

        # 3. Direct Draw (Avoid scaled/cropped intermediate Pixmaps)
        # Calculate aspect-ratio-preserving crop (Cover mode)
        img_w = pixmap.width()
        img_h = pixmap.height()
        btn_w = btn_size.width()
        btn_h = btn_size.height()

        # Scale to strictly cover the button
        scale = max(btn_w / img_w, btn_h / img_h)

        # Calculate the source rectangle (portion of image to use)
        src_w = btn_w / scale
        src_h = btn_h / scale
        src_x = (img_w - src_w) / 2
        src_y = (img_h - src_h) / 2

        painter = QPainter(rounded)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setClipPath(self._cached_path)
        # Draw directly from source to target, letting QPainter handle scaling/cropping
        painter.drawPixmap(QRectF(0, 0, btn_w, btn_h), pixmap, QRectF(src_x, src_y, src_w, src_h))
        painter.end()

        self._refresh_look()

    def update_style(self):
        """Update visual style based on state and theme."""
        if self.updates_held:
            return
        effective_theme = self.theme_manager.get_effective_theme() if self.theme_manager else 'dark'
        fp = (
            self.config.get('type'),
            self.config.get('color'),
            self.config.get('own_color'),
            self.config.get('action'),  # an automation that only gets triggered is never coloured
            bool(self.config.get('entity_id')),
            self._state,
            self.offline,
            self.picture is not None,
            self._brightness,
            self._show_dimming,
            getattr(self, 'button_style', 'Gradient'),
            effective_theme,
        )
        if fp == self._style_fp:
            return
        self._style_fp = fp
        DashboardButtonStyleManager.apply_style(self)
        self._update_label_shadows()

    def invalidate_style_cache(self):
        self._style_fp = None
        self._content_fp = None

    def _update_label_shadows(self):
        """Adjust drop shadow intensity for light vs dark theme."""
        is_light = self.theme_manager and self.theme_manager.get_effective_theme() == 'light'
        if is_light:
            # Light mode: very subtle shadow to avoid blurry text
            shadow_color = QColor(0, 0, 0, 30)
            blur = 2
        else:
            # Dark mode: stronger shadow for readability on colored backgrounds
            shadow_color = QColor(0, 0, 0, 140)
            blur = 4

        if hasattr(self, '_shadow_val'):
            self._shadow_val.setColor(shadow_color)
            self._shadow_val.setBlurRadius(blur)
        if hasattr(self, '_shadow_name'):
            self._shadow_name.setColor(shadow_color)
            self._shadow_name.setBlurRadius(blur)

    def paintEvent(self, event):
        """Custom paint event for effects."""
        # First draw normal style (background)
        super().paintEvent(event)
        # Delegate painting logic to helper
        DashboardButtonPainter.paint(self, event)

    def set_border_effect(self, effect: str):
        self._border_effect = effect
        self.update()

    def _on_long_press(self):
        """Handle long press: Start dimmer, climate, or volume if applicable."""
        if not self.config:
            return

        btn_type = self.config.get('type', 'switch')

        self._spring_back()

        # Get absolute coordinates
        global_pos = self.mapToGlobal(QPoint(0, 0))
        rect = QRect(global_pos, self.size())

        if btn_type == 'switch':
            # Lights show dimmer overlay
            entity_id = self.config.get('entity_id', '')
            if entity_id.startswith('light.'):
                self._ignore_release = True
                self.dimmer_requested.emit(self.slot, rect)
        elif btn_type in ('curtain', 'fan'):
            self._ignore_release = True
            self.dimmer_requested.emit(self.slot, rect)
        elif btn_type == 'climate':
            # Long press on climate -> Climate overlay
            self._ignore_release = True
            self.climate_requested.emit(self.slot, rect)
        elif btn_type == 'weather':
            self._ignore_release = True
            self.weather_requested.emit(self.slot, rect)
        elif btn_type == 'calendar':
            self._ignore_release = True
            self.calendar_requested.emit(self.slot, rect)
        elif btn_type == 'media_player':
            # Long press on media player -> Volume overlay
            self._ignore_release = True
            self.volume_requested.emit(self.slot, rect)
        elif btn_type == 'lawn_mower':
            self._ignore_release = True
            self.mower_requested.emit(self.slot, rect)
        elif btn_type == 'vacuum':
            self._ignore_release = True
            self.vacuum_requested.emit(self.slot, rect)
        elif btn_type == 'alarm_control_panel':
            self._ignore_release = True
            self.alarm_requested.emit(self.slot, rect)
        elif btn_type == 'input_number':
            self._ignore_release = True
            self.number_requested.emit(self.slot, rect)
        elif btn_type in ('humidifier', 'select', 'timer', 'water_heater'):
            self._ignore_release = True
            self.card_requested.emit(self.slot, rect)

    def _lock_resolve_action(self):
        """What a tap on this lock button would do right now: 'lock', 'unlock', or None."""
        if not self.config or self.config.get('type') != 'lock':
            return None
        configured = self.config.get('action')
        if configured in ('lock', 'unlock'):
            return configured  # tile is set to always lock / always unlock
        return 'unlock' if self._state == 'locked' else 'lock'

    def _cancel_lock_hold(self):
        """Release happened before the unlock hold completed — snap the ring back, do nothing."""
        self._lock_holding = False
        self._lock_hold_timer.stop()
        self.lock_hold_anim.stop()
        self.lock_hold_anim.setStartValue(self._lock_hold_progress)
        self.lock_hold_anim.setDuration(motion.CHANGE)
        self.lock_hold_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.lock_hold_anim.setEndValue(0.0)
        self.lock_hold_anim.start()

    def _on_lock_hold_complete(self):
        """Held long enough — commit the unlock."""
        if not self._lock_holding or not self.config:
            return
        self._lock_holding = False
        self.lock_hold_anim.stop()
        self.lock_hold_anim.setDuration(motion.CHANGE)
        self.lock_hold_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.lock_hold_anim.setStartValue(self._lock_hold_progress)
        self.lock_hold_anim.setEndValue(0.0)
        self.lock_hold_anim.start()
        self.trigger_feedback()
        self.clicked.emit({**self.config, 'action': 'unlock', 'held': True})

    def mousePressEvent(self, event):
        """Track click start."""
        # Forbidden buttons are completely non-interactive
        if self.config and self.config.get('type') == 'forbidden':
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton and self._start_press(event):
            return  # a round button took the press
        super().mousePressEvent(event)

    def _start_press(self, event) -> bool:
        """Begin a left press; True when a round button on the tile handled it completely."""
        # Global position, so resizing survives the widget moving during reflow
        self._drag_start_pos = event.globalPosition().toPoint()
        if self._in_resize_corner(event.pos()) and self._resize_handle_opacity > 0.0:
            self._is_resizing = True
            self._resize_start_span = (self.span_x, self.span_y)
            return False  # no long press while resizing

        self._is_resizing = False
        self._ignore_release = False
        if self.config and self._press_round_button(event.pos()):
            self._ignore_release = True
            return True
        if self.config and self._lock_resolve_action() == 'unlock':
            self._start_unlock_hold()
        else:
            self._long_press_timer.start()
        if self.config:
            self.bounce_anim.stop()
            self.bounce_anim.setDuration(motion.TOUCH)
            self.bounce_anim.setEasingCurve(QEasingCurve.Type.OutQuad)
            self.bounce_anim.setEndValue(1.0)
            self.bounce_anim.start()
        return False

    def _in_resize_corner(self, pos) -> bool:
        """Whether pos is on the resize handle: a 28px square in the bottom-right corner."""
        rect = self.rect()
        return pos.x() >= rect.width() - 28 and pos.y() >= rect.height() - 28

    def _press_round_button(self, pos) -> bool:
        """True if pos was on a round button of this tile: a number's - or +, or what opens a light's card."""
        if self.config.get('type') == 'input_number':
            step = self._input_arrow_step(pos)
            if step:
                self._step_input_number(step)
            return bool(step)
        if not self.card_button_rect().adjusted(-4, -9, 4, 9).contains(pos):
            return False
        self.dimmer_requested.emit(self.slot, QRect(self.mapToGlobal(QPoint(0, 0)), self.size()))
        return True

    def card_button_rect(self) -> QRect:
        """Where the button for a light's, a cover's or a fan's card is: a click on the rest of the tile switches it.

        A 1x1 has no room for one; there the card opens when the tile is held.
        """
        size, btn_type = 30, self.config.get('type', 'switch')
        if btn_type in ('curtain', 'fan'):
            adjustable = {'curtain': 'current_position', 'fan': 'percentage'}[btn_type] in self._attributes
        else:
            adjustable = btn_type == 'switch' and self.config.get('entity_id', '').startswith('light.')
            adjustable = adjustable and self._attributes.get('supported_color_modes') != ['onoff']
        if not adjustable or self.offline or (self.span_x, self.span_y) == (1, 1):
            return QRect()
        return QRect(_TILE_MARGIN if is_rtl() else self.width() - _TILE_MARGIN - size, 9, size, size)

    def _input_arrow_step(self, pos) -> int:
        """+1/-1 on a stepper, else 0."""
        for step, rect in zip((-1, 1), self.stepper_rects(), strict=False):
            if rect.adjusted(-4, -9, 4, 9).contains(pos):
                return step
        return 0

    def stepper_rects(self) -> tuple[QRect, ...]:
        """Where a number tile's - and + are; a 1x1 has none, only its card has."""
        size, gap = 30, 8
        if self.span_x == 1:
            y = self.height() // 2 - size + 6
            left, right = _TILE_MARGIN, self.width() - _TILE_MARGIN - size
            return (QRect(left, y, size, size), QRect(right, y, size, size)) if self.span_y >= 2 else ()
        left = _TILE_MARGIN if is_rtl() else self.width() - _TILE_MARGIN - 2 * size - gap
        return QRect(left, 9, size, size), QRect(left + size + gap, 9, size, size)

    def _start_unlock_hold(self):
        # Unlocking needs a deliberate hold — locking (the safe direction) stays instant.
        self._ignore_release = True
        self._lock_holding = True
        self.lock_hold_anim.stop()
        self.lock_hold_anim.setStartValue(self._lock_hold_progress)
        self.lock_hold_anim.setDuration(550)
        self.lock_hold_anim.setEasingCurve(QEasingCurve.Type.Linear)
        self.lock_hold_anim.setEndValue(1.0)
        self.lock_hold_anim.start()
        self._lock_hold_timer.start()

    def _fade_resize_handle(self, target: float) -> None:
        """Fade the resize handle toward *target* opacity unless it is already heading there."""
        current = self.resize_anim.endValue()  # None until the first fade
        if current is not None and math.isclose(current, target):
            return
        self.resize_anim.stop()
        self.resize_anim.setEndValue(target)
        self.resize_anim.start()

    def mouseMoveEvent(self, event):
        """Handle drag start and hover effects."""
        if not self._drag_start_pos:
            self._update_resize_hover(event.pos())
            return
        if not (event.buttons() & Qt.MouseButton.LeftButton) or not self.config:
            return  # no button held, or an "Add" button, which is never dragged
        if self._ignore_release and not self._lock_holding:
            return  # the press opened a card or was on - or +
        global_pos = event.globalPosition().toPoint()
        if self._is_resizing:
            self._drag_resize(global_pos)
        elif (global_pos - self._drag_start_pos).manhattanLength() >= QApplication.startDragDistance():
            self._start_tile_drag(event.pos())

    def _update_resize_hover(self, pos):
        """Fade the resize handle in while hovering its corner (configured tiles only)."""
        is_configured = self.config and (self.config.get('entity_id') or self.config.get('type') == 'pin_window')
        if is_configured and self._in_resize_corner(pos):
            self._fade_resize_handle(1.0)
            self.setCursor(Qt.CursorShape.SizeFDiagCursor)
        else:
            self._fade_resize_handle(0.0)
            self.unsetCursor()  # back to the parent's cursor rather than forcing one

    def _spring_back(self):
        """Let go of a pressed tile."""
        if self._bounce_offset > 0:
            self.bounce_anim.stop()
            self.bounce_anim.setDuration(motion.OPEN)
            self.bounce_anim.setEasingCurve(QEasingCurve.Type.OutBack)
            self.bounce_anim.setEndValue(0.0)
            self.bounce_anim.start()

    def _snap_bounce_back(self):
        if hasattr(self, 'bounce_anim') and self._bounce_offset > 0:
            self.bounce_anim.stop()
            self.set_bounce_offset(0.0)

    def _drag_resize(self, global_pos):
        """Resize in whole cells (about 90px each, gap included) as the handle is dragged."""
        diff = global_pos - self._drag_start_pos
        max_x, max_y = (2, 1) if self.config.get('type', '') == 'sun' else (4, 2)
        new_span_x = max(1, min(max_x, self._resize_start_span[0] + round(diff.x() / 90.0)))
        new_span_y = max(1, min(max_y, self._resize_start_span[1] + round(diff.y() / 90.0)))
        if (new_span_x, new_span_y) != (self.span_x, self.span_y):
            self.resize_requested.emit(self.slot, new_span_x, new_span_y)

    def _start_tile_drag(self, hotspot):
        """Drag this tile to another slot; the original fades to half while it moves."""
        self._long_press_timer.stop()
        if self._lock_holding:
            self._cancel_lock_hold()
        self._snap_bounce_back()

        drag = QDrag(self)
        data = QByteArray()
        QDataStream(data, QIODevice.OpenModeFlag.WriteOnly).writeInt32(self.slot)
        mime_data = QMimeData()
        mime_data.setData(MIME_TYPE, data)
        drag.setMimeData(mime_data)
        drag.setPixmap(self._drag_ghost())
        drag.setHotSpot(hotspot)

        fade_timer = self._fade_out_while_dragging()
        self.drag_active_changed.emit(True)
        drag.exec(Qt.DropAction.MoveAction)
        self.drag_active_changed.emit(False)
        fade_timer.stop()
        self.set_faded(1.0)
        self.repaint()

    def _drag_ghost(self) -> QPixmap:
        """The tile's content clipped to its rounded rect."""
        ghost = QPixmap(self.size())
        ghost.fill(Qt.GlobalColor.transparent)
        painter = QPainter(ghost)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        clip_path = QPainterPath()
        clip_path.addRoundedRect(QRectF(self.rect()), 12, 12)
        painter.setClipPath(clip_path)
        self.render(painter)
        painter.setClipping(False)
        painter.end()
        return ghost

    def _fade_out_while_dragging(self) -> QTimer:
        """Fade this tile to 50% over 400 ms; the caller stops the returned timer."""
        start = time.monotonic()
        timer = QTimer(self)

        def step():
            progress = min(1.0, (time.monotonic() - start) / 0.4)
            self.set_faded(1.0 - 0.5 * progress)
            self.repaint()
            if progress >= 1.0:
                timer.stop()

        timer.timeout.connect(step)
        timer.start(16)
        return timer

    def mouseReleaseEvent(self, event):
        """Handle click."""
        self._long_press_timer.stop()
        self._spring_back()

        if self._ignore_release:
            self._finish_consumed_press()
            return
        if self._is_resizing:
            self._is_resizing = False
            self._drag_start_pos = None  # or hovering does nothing until the next click
            self.resize_finished.emit()
            return

        if self._drag_start_pos and event.button() == Qt.MouseButton.LeftButton:
            self._handle_click(event.pos())
        self._drag_start_pos = None
        super().mouseReleaseEvent(event)

    def _finish_consumed_press(self):
        """A long press or an arrow click already handled this press."""
        self._ignore_release = False
        self._drag_start_pos = None
        if self._lock_holding:
            # Released before the unlock hold completed — cancel, don't unlock.
            self._cancel_lock_hold()

    def _handle_click(self, pos):
        if self.config:
            self.trigger_feedback(pos)  # Show feedback BEFORE emit
        btn_type = self.config.get('type') if self.config else None
        if btn_type in ('sun', 'person'):
            return  # informational only: feedback, no service call
        if btn_type == 'media_player':
            self.clicked.emit({**self.config, 'action': self._media_action_at(pos)})
            return
        if btn_type in ('script', 'scene'):
            self.pulse_anim.stop()
            self.pulse_anim.start()

        if self._open_card():
            return
        if btn_type == 'lock':
            self.clicked.emit({**self.config, 'action': self._lock_resolve_action()})
        else:
            self.clicked.emit(self.config)

    def _open_card(self) -> bool:
        """Ask for the card of a tile that opens one on a click; False for any other tile."""
        overlay = _OVERLAY_REQUESTS.get(self.config.get('type') if self.config else None)
        if overlay is None:
            return False
        signal_name, with_config = overlay
        rect = QRect(self.mapToGlobal(QPoint(0, 0)), self.size())
        args = (self.slot, rect, self.config) if with_config else (self.slot, rect)
        getattr(self, signal_name).emit(*args)
        return True

    def _media_action_at(self, pos) -> str:
        """The media command for a click; the zones depend on the tile's shape."""
        x, y, w, h = pos.x(), pos.y(), self.width(), self.height()
        if self.span_x >= 2 and self.span_y >= 2:
            # 2x2+: previous/play/next across the middle band (centre +/- 30px)
            return _media_thirds_action(x, w) if abs(y - h // 2) <= 30 else 'media_play_pause'
        if self.span_y >= 2:
            # 1x2: top half plays/pauses, bottom half is previous | next
            if y < h / 2:
                return 'media_play_pause'
            return 'media_previous_track' if x < w / 2 else 'media_next_track'
        if self.span_x >= 2:
            return _media_thirds_action(x, w)  # 2x1
        return 'media_play_pause'  # 1x1

    def _step_input_number(self, direction: int):
        """Step the input number up (1) or down (-1) and trigger API call."""
        state_obj = self._value if isinstance(self._value, dict) else {}
        attrs = state_obj.get('attributes', {})
        try:
            current_val = float(state_obj.get('state', 0.0))
            step = float(attrs.get('step', 1.0))
            min_val = float(attrs.get('min', 0.0))
            max_val = float(attrs.get('max', 100.0))

            new_val = current_val + (direction * step)
            new_val = max(min_val, min(max_val, new_val))

            if abs(new_val - current_val) > 0.0001:
                # Update local state
                new_state_obj = dict(state_obj)
                new_state_obj['state'] = str(new_val)
                self._value = new_state_obj
                self.update_content()

                # Trigger blink
                self.input_blink_anim.stop()
                self.input_blink_anim.start()

                # Emit API call
                self.clicked.emit({**self.config, 'action': 'set_input_number', 'value': new_val})
        except (ValueError, TypeError):
            pass

    def wheelEvent(self, event):
        """Handle scroll wheel for media player volume."""
        if self.config and self.config.get('type') == 'media_player':
            entity_id = self.config.get('entity_id', '')
            if entity_id:
                attrs = self._media_state.get('attributes', {})
                current_vol = attrs.get('volume_level', 0.5)
                # Each step ~ 5% volume
                delta = event.angleDelta().y()
                step = 0.05 if delta > 0 else -0.05
                new_vol = max(0.0, min(1.0, current_vol + step))
                if new_vol != current_vol:
                    self.volume_scroll.emit(entity_id, new_vol)
            event.accept()
            return
        super().wheelEvent(event)

    def leaveEvent(self, event):
        """Reset handle when mouse leaves."""
        self._spring_back()

        if self.resize_anim.state() == QPropertyAnimation.State.Running or self._resize_handle_opacity > 0.0:
            self.resize_anim.stop()
            self.resize_anim.setEndValue(0.0)
            self.resize_anim.start()
        self.unsetCursor()
        super().leaveEvent(event)

    def enterEvent(self, event):
        """Check resize handle on re-entry (e.g. after drop)."""
        # We need to check if mouse is already in the corner
        pos = self.mapFromGlobal(QCursor.pos())
        rect = self.rect()
        size = 28
        in_corner = (pos.x() >= rect.width() - size) and (pos.y() >= rect.height() - size)

        if in_corner:
            # Fast restore if we just dropped or entered directly
            self.resize_anim.stop()
            self.resize_anim.setEndValue(1.0)
            self.resize_anim.start()
            self.setCursor(Qt.CursorShape.SizeFDiagCursor)

        super().enterEvent(event)

    def show_context_menu(self, pos):
        """Show context menu for right click."""
        # Forbidden buttons have no context menu
        if self.config and self.config.get('type') == 'forbidden':
            return
        menu = QMenu(self)
        # The button lives under the LTR-pinned grid; align the menu (and its
        # submenus) with the application direction so it mirrors under RTL.
        menu.setLayoutDirection(QApplication.layoutDirection())
        round_menu(menu, self.theme_manager.get_colors() if self.theme_manager else ThemeManager.DARK_COLORS)
        if self.config:
            self._add_tile_actions(menu)
        else:
            add_action = menu.addAction(t("context_menu.add"))
            add_action.triggered.connect(lambda: self.clicked.emit(self.config))  # Trigger click (add)
        menu.exec(self.mapToGlobal(pos))

    def _add_tile_actions(self, menu):
        """Picture in picture (cameras), edit, duplicate, move to page and clear."""
        pip_entity = self._pip_camera_entity()
        if pip_entity:
            pip_action = menu.addAction(t("context_menu.picture_in_picture"))
            pip_action.triggered.connect(lambda: self.pip_requested.emit(pip_entity, self.config.get('label') or ''))

        edit_action = menu.addAction(t("context_menu.edit"))
        edit_action.triggered.connect(lambda: self.edit_requested.emit(self.slot))

        dup_action = menu.addAction(t("context_menu.duplicate"))
        dup_action.triggered.connect(lambda: self.duplicate_requested.emit(self.slot))

        self._add_move_to_page(menu)
        clear_action = menu.addAction(t("context_menu.clear"))
        clear_action.triggered.connect(lambda: self.clear_requested.emit(self.slot))

    def _add_move_to_page(self, menu):
        """A "Move to" submenu listing the other pages (disabled with a single page)."""
        if self._page_count <= 1:
            menu.addAction(t("context_menu.move_to")).setEnabled(False)
            return
        move_menu = menu.addMenu(t("context_menu.move_to"))
        move_menu.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        move_menu.setStyleSheet(menu.styleSheet())
        for p in range(self._page_count):
            if p != self._current_page:
                action = move_menu.addAction(t("context_menu.page", num=p + 1))
                action.triggered.connect(lambda checked, page=p: self.move_to_page_requested.emit(self.slot, page))

    def _pip_camera_entity(self) -> str:
        """The camera this tile can pop out into picture-in-picture, or ''."""
        return pip_camera_entity(self.config)

    def simulate_click(self):
        """Programmatically trigger a click."""
        if not self.config:
            return

        self.trigger_feedback()

        # Script/Scene: Trigger pulse animation
        if self.config.get('type') in ['script', 'scene']:
            self.pulse_anim.stop()
            self.pulse_anim.start()

        if not self._open_card():
            self.clicked.emit(self.config)
