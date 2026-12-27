"""
Shared Design Constants
Centralized source of truth for typography, dimensions, and styling.

The tiles and cards set the look; everything else is built from the same pieces here.
"""

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QPushButton, QWidget

from core.localization_manager import is_rtl
from core.utils import SYSTEM_FONT


class Typography:
    """Font families, sizes, and weights."""

    # Fonts
    FONT_FAMILY_MAIN = SYSTEM_FONT
    FONT_FAMILY_UI = "'Segoe UI', 'Ubuntu', 'Noto Sans', 'DejaVu Sans', sans-serif"

    # Font Sizes
    SIZE_HEADER = "18px"  # a page's title
    SIZE_TITLE = "14px"  # names and a panel's title
    SIZE_BODY = "13px"
    SIZE_SMALL = "11px"  # section headers and hints

    # Font Weights
    WEIGHT_REGULAR = "400"
    WEIGHT_SEMIBOLD = "600"


class Dimensions:
    """Spacing, border radii, and dimensions."""

    # Border Radii
    RADIUS_SMALL = "6px"  # controls lower than 32 px, and rows in a list
    RADIUS_MEDIUM = "10px"  # buttons and fields
    RADIUS_XLARGE = "12px"  # the window, tiles, cards and groups

    # Padding
    PADDING_SMALL = "4px"
    PADDING_MEDIUM = "8px"
    PADDING_LARGE = "16px"


DANGER = '#c4321f'  # white text on it has a contrast of 5.4:1
# What a message is about: (on a dark, on a light background)
KIND_COLORS = {
    "info": ("#62a8ff", "#1f6fd1"),
    "success": ("#5fd38a", "#1d8f4e"),
    "warning": ("#f2c14e", "#a86a0c"),
    "error": ("#ff7b72", "#c9372c"),
}
SECONDARY_ON_DARK, SECONDARY_ON_LIGHT = '#c4c4c4', '#585858'  # at least 4.5:1 against a tile


def rgba(color, alpha: float) -> str:
    color = QColor(color)
    return f"rgba({color.red()}, {color.green()}, {color.blue()}, {alpha})"


def hover_fill(color) -> str:
    """A filled button under the mouse: darker, so that white text keeps its contrast."""
    return QColor(color).darker(108).name()


def is_light(colors: dict) -> bool:
    """Whether this is the light theme's palette."""
    return QColor(colors['text']).lightnessF() < 0.5


def secondary(colors: dict) -> str:
    """For hints, states and other smaller text."""
    return SECONDARY_ON_LIGHT if is_light(colors) else SECONDARY_ON_DARK


def button_stylesheet(colors: dict, radius: str = Dimensions.RADIUS_MEDIUM) -> str:
    """Grey buttons, one step stronger under the mouse and when pressed; #primaryBtn is the page's main action.

    The border is always there, so that showing the keyboard focus moves nothing.
    """
    text, accent = colors['text'], colors['accent']
    return f"""
        QPushButton {{
            background-color: {rgba(text, 0.10)};
            color: {text};
            border: 2px solid transparent;
            border-radius: {radius};
            font-weight: {Typography.WEIGHT_SEMIBOLD};
        }}
        QPushButton:hover {{ background-color: {rgba(text, 0.17)}; }}
        QPushButton:pressed {{ background-color: {rgba(text, 0.24)}; }}
        QPushButton#primaryBtn {{ background-color: {accent}; color: white; }}
        QPushButton#primaryBtn:hover {{ background-color: {hover_fill(accent)}; }}
        QPushButton#primaryBtn:pressed {{ background-color: {hover_fill(hover_fill(accent))}; }}
        QPushButton:disabled, QPushButton#primaryBtn:disabled {{
            background-color: {rgba(text, 0.05)};
            color: {rgba(text, 0.4)};
        }}
        QPushButton:focus {{ border-color: {text}; }}
    """


def field_stylesheet(colors: dict) -> str:
    """Text fields, lists and number fields. [locked] shows something that can't be changed here."""
    text, accent = colors['text'], colors['accent']
    fields = ('QLineEdit', 'QComboBox', 'QSpinBox', 'QDoubleSpinBox')
    arrow_side = 'left' if is_rtl() else 'right'  # Qt mirrors the arrow, but not the padding

    def each(state: str = '') -> str:
        return ', '.join(field + state for field in fields)

    return f"""
        {each()} {{
            background-color: {rgba(text, 0.07)};
            border: 1px solid {rgba(text, 0.12)};
            border-radius: {Dimensions.RADIUS_MEDIUM};
            padding: 0px 10px;
            min-height: 32px;
            max-height: 32px;
            color: {text};
            selection-background-color: {accent};
            selection-color: white;
        }}
        {', '.join(field + ' QLineEdit' for field in fields[1:])} {{
            background: transparent;
            border: none;
            padding: 0px;
            min-height: 0px;
        }}
        QComboBox {{ padding-{arrow_side}: 28px; }}
        QComboBox::drop-down {{ background: transparent; border: none; width: 28px; }}
        {each(':focus')} {{ border-color: {accent}; }}
        {each(':disabled')} {{ color: {rgba(text, 0.4)}; }}
        QLineEdit[locked="true"] {{ color: {secondary(colors)}; }}
        QLabel:disabled {{ color: {rgba(text, 0.4)}; }}
        QComboBox QAbstractItemView {{
            background-color: {colors['base']};
            border: 1px solid {colors['border']};
            color: {text};
            selection-background-color: {accent};
            selection-color: white;
        }}
    """


def page_stylesheet(colors: dict) -> str:
    """Settings, the tile editor and the connect screen."""
    text = colors['text']
    return f"""
        QWidget {{
            font-family: {Typography.FONT_FAMILY_UI};
            font-size: {Typography.SIZE_BODY};
            color: {text};
        }}
        QLabel#headerTitle {{ font-size: {Typography.SIZE_HEADER}; font-weight: {Typography.WEIGHT_SEMIBOLD}; }}
        QLabel#sectionHeader {{
            font-size: {Typography.SIZE_SMALL};
            font-weight: {Typography.WEIGHT_SEMIBOLD};
            color: {secondary(colors)};
        }}
        QLabel#hint {{ font-size: {Typography.SIZE_SMALL}; color: {secondary(colors)}; }}
        {button_stylesheet(colors)}
        QPushButton {{ min-height: 30px; max-height: 30px; padding: 0px 14px; }}
        {field_stylesheet(colors)}
        QPushButton#recordBtn {{ background-color: #C62828; padding: 0px; }}
        QPushButton#recordBtn:hover {{ background-color: {hover_fill('#C62828')}; }}
        QPushButton#recordBtn:checked {{ background-color: #8E0000; }}
        QPushButton#recordBtn:disabled {{ background-color: {rgba('#C62828', 0.4)}; }}
        QWidget#recordIcon {{ background-color: white; border-radius: 6px; }}
    """


def status_html(kind: str, text: str, colors: dict) -> str:
    """A line that says how something went: a coloured dot, and the text in a colour that can always be read."""
    dot = KIND_COLORS[kind][1 if is_light(colors) else 0] if kind in KIND_COLORS else secondary(colors)
    return f'<span style="color: {dot};">●</span>&nbsp;&nbsp;{text}'


def menu_stylesheet(colors: dict) -> str:
    """Every menu. Give the menu itself round corners with round_menu()."""
    text = colors['text']
    return f"""
        QMenu {{
            background-color: {colors['base']};
            border: 1px solid {colors['border']};
            border-radius: {Dimensions.RADIUS_MEDIUM};
            padding: 4px;
        }}
        QMenu::item {{
            background: transparent;
            color: {text};
            font-size: {Typography.SIZE_BODY};
            padding: 6px 24px 6px 12px;
            border-radius: {Dimensions.RADIUS_SMALL};
        }}
        QMenu::item:selected {{ background-color: {colors['accent']}; color: white; }}
        QMenu::item:disabled {{ background: transparent; color: {rgba(text, 0.4)}; }}
        QMenu::separator {{ height: 1px; background: {rgba(text, 0.12)}; margin: 4px 8px; }}
    """


def scroll_bar_stylesheet(colors: dict) -> str:
    return f"""
        QScrollBar:vertical {{ background: transparent; width: 6px; margin: 0px; }}
        QScrollBar::handle:vertical {{
            background: {rgba(colors['text'], 0.25)};
            border-radius: 3px;
            min-height: 24px;
        }}
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0px; }}
        QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
    """


def round_menu(menu, colors: dict):
    """Style a menu; without the translucent window its corners stay square behind the round border."""
    menu.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    menu.setStyleSheet(menu_stylesheet(colors))


def focus_by_keyboard_only(parent: QWidget):
    """Buttons show a ring when they have the focus, which a click with the mouse shouldn't leave behind.

    Record buttons still take the focus: the keys to record must not end up in a text field.
    """
    for button in parent.findChildren(QPushButton):
        if button.objectName() != 'recordBtn' and button.focusPolicy() != Qt.FocusPolicy.NoFocus:
            button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
