from PyQt6.QtGui import QColor
from ui.styles import DANGER, Dimensions, hover_fill, is_light, rgba, secondary
from ui.theme_manager import ThemeManager
from ui.widgets import tile_text


class DashboardButtonStyleManager:
    """Handles QSS styling for DashboardButton."""

    @staticmethod
    def _get_gradient(color_str, lighten_factor=110):
        c_base = QColor(color_str)
        # For near-white colors, lightening does nothing — darken the bottom instead
        if c_base.lightnessF() > 0.90:
            c_top = c_base
            c_bottom = c_base.darker(115)
        else:
            c_top = c_base.lighter(lighten_factor)
            c_bottom = c_base
        color_top = f"rgba({c_top.red()}, {c_top.green()}, {c_top.blue()}, {c_base.alphaF():.2f})"
        color_bottom = f"rgba({c_bottom.red()}, {c_bottom.green()}, {c_bottom.blue()}, {c_base.alphaF():.2f})"
        return f"background: qlineargradient(x1: 0, y1: 0, x2: 0, y2: 1, stop: 0 {color_top}, stop: 1 {color_bottom});"

    @staticmethod
    def apply_style(button):
        """Update visual style based on state and theme."""
        colors = button.theme_manager.get_colors() if button.theme_manager else ThemeManager.DARK_COLORS
        is_gradient = getattr(button, 'button_style', 'Gradient') == 'Gradient'
        button.setStyleSheet(DashboardButtonStyleManager._stylesheet_for(button, colors, is_gradient))

    @staticmethod
    def _stylesheet_for(button, colors: dict, is_gradient: bool) -> str:
        cls = DashboardButtonStyleManager
        if not button.config:
            fill = QColor(colors['alternate_base'])
            hover = (fill.darker(104) if is_light(colors) else fill.lighter(115)).name()
            return cls._muted_style(colors, is_gradient, secondary(colors)) + (  # empty slot
                f"DashboardButton:hover {{ {cls._background(hover, is_gradient, 105)} }}"
            )
        if button.offline:
            # Hollow, with a dashed outline from the painter: can't be taken for a tile that is merely off.
            return _TILE.format(background="background: transparent;") + _labels(*[secondary(colors)] * 3)
        if button.config.get('type') == 'forbidden':
            # Forbidden slot: visually muted, no hover, no interaction
            return cls._muted_style(colors, is_gradient, colors['border'])
        tone = tile_tone(button)
        if button.picture is not None or (tone == 'on' and button.config.get('type') == 'media_player'):
            return cls._neutral_style(colors, is_gradient) + _labels(*_ON_COLOUR)  # over what the painter draws
        if tone == 'neutral':
            return cls._neutral_style(colors, is_gradient)
        if tone == 'on':
            return cls._on_style(button, colors, is_gradient)
        return cls._coloured(TONE_COLOURS[tone], is_gradient) + _labels(*_ON_COLOUR)

    @staticmethod
    def _coloured(color: str, is_gradient: bool, alpha: float = 1.0) -> str:
        """A filled tile, and a little darker under the mouse."""

        def fill(shade: str) -> str:
            if alpha < 1:
                return f"background-color: {rgba(shade, alpha)};"
            return DashboardButtonStyleManager._background(shade, is_gradient, 115)

        return _TILE.format(background=fill(color)) + f"DashboardButton:hover {{ {fill(hover_fill(color))} }}"

    @staticmethod
    def _background(color: str, is_gradient: bool, lighten_factor: int) -> str:
        if is_gradient:
            return DashboardButtonStyleManager._get_gradient(color, lighten_factor)
        return f"background-color: {color};"

    @staticmethod
    def _muted_style(colors: dict, is_gradient: bool, label: str) -> str:
        bg_style = DashboardButtonStyleManager._background(colors['alternate_base'], is_gradient, 105)
        return f"""
                DashboardButton {{
                    {bg_style}
                    border-radius: {Dimensions.RADIUS_XLARGE};
                }}
                QLabel {{ color: {label}; background: transparent; }}
            """

    @staticmethod
    def _neutral_style(colors: dict, is_gradient: bool) -> str:
        background = DashboardButtonStyleManager._background
        hover = background(colors['alternate_base'], is_gradient, 115)
        return (
            _TILE.format(background=background(colors['base'], is_gradient, 115))
            + f"DashboardButton:hover {{ {hover} }}"
            + _labels(secondary(colors), colors['text'], secondary(colors))
        )

    @staticmethod
    def _active_color(button, colors: dict) -> tuple[str, float]:
        """The button's colour (or the accent), adapted to the theme, and how opaque its brightness makes it."""
        button_color = button.config.get('color', colors['accent'])
        # #3c3c3c is the "dynamic" sensor colour: white in light mode, gray in dark mode.
        if str(button_color).lower() == "#3c3c3c":
            light = button.theme_manager and button.theme_manager.get_effective_theme() == 'light'
            button_color = "#ffffff" if light else "#3c3c3c"

        # Dimming: brightness 0-255 maps to alpha 60-255, so the tile never disappears.
        brightness = getattr(button, '_brightness', None)
        if not getattr(button, '_show_dimming', False) or brightness is None or int(brightness) >= 255:
            return button_color, 1.0
        return button_color, round((60 + int(brightness) / 255 * 195) / 255, 2)

    @staticmethod
    def _on_style(button, colors: dict, is_gradient: bool) -> str:
        color, alpha = DashboardButtonStyleManager._active_color(button, colors)
        color, light_tile = readable(color)
        labels = ("#1e1e1e", "#1e1e1e", "#585858") if light_tile else _ON_COLOUR
        # The window shows through a dimmed tile: below 4.1:1 for white text, dark text is easier to read.
        if alpha < 1:
            seen = _mix(color, colors['window'], alpha)
            labels = ("#1e1e1e",) * 3 if _white_contrast(seen) < 4.1 else _ON_COLOUR
        return DashboardButtonStyleManager._coloured(color, is_gradient, alpha) + _labels(*labels)


def tile_tone(button) -> str:
    """What a tile's colour says: 'alert', 'heating', 'cooling', 'on' (its own colour) or 'neutral'."""
    btn_type = button.config.get('type', 'switch')
    if btn_type == 'automation' and button.config.get('action') == 'trigger':
        return 'neutral'  # "on" only means that it is allowed to run
    if btn_type == 'climate' and button._state != 'off' and button.config.get('own_color'):
        return 'on'  # its user chose a colour, instead of one for heating and one for cooling
    return state_tone(btn_type, button._state)


def state_tone(btn_type: str, state: str) -> str:
    if btn_type == '3d_printer':
        state = tile_text.printer_state(state)
    if state in _ALERT_STATES.get(btn_type, ()):
        return 'alert'
    if btn_type == 'climate':
        return state if state in TONE_COLOURS else 'neutral'
    return 'on' if state in _ON_STATES.get(btn_type, ()) else 'neutral'


def readable(color: str) -> tuple[str, bool]:
    """(colour, dark text): a tile's colour, made just dark enough for white text; pale ones get dark text."""
    if _white_contrast(color) < 2.2:
        return color, True
    shade = QColor(color)
    while _white_contrast(shade) < 4.5:
        shade = shade.darker(104)
    return shade.name(), False


def _mix(color, background, alpha: float) -> QColor:
    """What a see-through colour looks like on a background."""
    pairs = zip(QColor(color).getRgb()[:3], QColor(background).getRgb()[:3], strict=True)
    return QColor(*(round(top * alpha + below * (1 - alpha)) for top, below in pairs))


def _white_contrast(color) -> float:
    """Contrast of white text on a colour, as WCAG counts it (1 to 21)."""
    channels = QColor(color).getRgbF()[:3]
    red, green, blue = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels)
    return 1.05 / (0.2126 * red + 0.7152 * green + 0.0722 * blue + 0.05)


def _labels(icon: str, name: str, state: str) -> str:
    # Colours only: each view sets the fonts, since they depend on the tile's size.
    return "".join(
        f"QLabel#{label} {{ color: {color}; background: transparent; }}"
        for label, color in (("valueLabel", icon), ("nameLabel", name), ("stateLabel", state))
    )


_TILE = "DashboardButton {{ {background} border-radius: " + Dimensions.RADIUS_XLARGE + "; }}"
_ON_COLOUR = ("#ffffff", "#ffffff", "rgba(255, 255, 255, 0.9)")  # icon, name, state on a coloured tile

# White text on each of these is at least 5:1.
TONE_COLOURS = {'alert': DANGER, 'heating': '#a84b00', 'cooling': '#0a6c8f'}
_ALERT_STATES = {
    'lock': {'jammed', 'unlocked', 'unlocking', 'open', 'opening'},
    'alarm_control_panel': {'triggered'},
    'vacuum': {'error'},
    'lawn_mower': {'error'},
    '3d_printer': {'error', 'failed', 'attention'},
}
# Doing something right now. Types that aren't listed are never coloured.
_ON_STATES = {
    'switch': {'on'},
    'fan': {'on'},
    'script': {'on'},
    'automation': {'on'},
    'pin_window': {'on'},
    'vacuum': {'cleaning', 'returning'},
    'lawn_mower': {'mowing', 'returning'},
    '3d_printer': {'printing', 'heating', 'preparing'},
    'media_player': {'playing', 'paused', 'buffering', 'on'},
    'timer': {'active'},
    'person': {'home'},
    'humidifier': {'humidifying', 'drying', 'on'},  # see tile_text.humidifier_activity
    'calendar': {'on'},  # worked out from its events, not Home Assistant's state
}
