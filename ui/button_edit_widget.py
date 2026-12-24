"""
Embedded Button Editor Widget
"""

from PyQt6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QComboBox,
    QFormLayout,
    QSpinBox,
    QDoubleSpinBox,
    QSizePolicy,
    QCompleter,
    QMenu,
)
from PyQt6.QtCore import Qt, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QColor, QPainter, QLinearGradient, QPen
from ui.widgets.entity_picker import EntityPicker
from ui.widgets.toggle_switch import ToggleSwitch
from core.quick_search import entity_domain, entity_label
from core.localization_manager import t
from ui.styles import Typography, Dimensions

# The record button's dot (idle); a rounded square while recording
RECORD_ICON_IDLE_STYLE = 'background-color: white; border-radius: 6px;'

SHORTCUT_RECORDING_KEY = 'settings.shortcut.recording'


class HueSlider(QWidget):
    hue_changed = pyqtSignal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._hue = 0
        self.setFixedHeight(18)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMouseTracking(True)

    def get_hue(self):
        return self._hue

    def set_hue(self, hue):
        self._hue = max(0, min(359, hue))
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = self.rect()
        grad = QLinearGradient(0, 0, rect.width(), 0)
        for i in range(7):
            grad.setColorAt(i / 6, QColor.fromHsv((i * 60) % 360, 255, 255))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(grad)
        painter.drawRoundedRect(rect, 4, 4)
        x = int(self._hue / 359 * max(rect.width() - 1, 1))
        cy = rect.height() // 2
        painter.setPen(QPen(Qt.GlobalColor.white, 2))
        painter.setBrush(QColor.fromHsv(self._hue, 255, 255))
        painter.drawEllipse(x - 7, cy - 7, 14, 14)

    def _set_from_x(self, x):
        hue = max(0, min(359, round(x / max(self.width() - 1, 1) * 359)))
        if hue != self._hue:
            self._hue = hue
            self.update()
            self.hue_changed.emit(self._hue)

    def mousePressEvent(self, e):
        self._set_from_x(e.position().x())

    def mouseMoveEvent(self, e):
        if e.buttons() & Qt.MouseButton.LeftButton:
            self._set_from_x(e.position().x())


class ButtonEditWidget(QWidget):
    """
    Editor for configuring button properties.
    Uses the same design style as SettingsWidgetV2.
    """

    # Internal type identifiers (display labels are looked up via t() at runtime)
    TYPE_DEFINITIONS = [
        ("Alarm Control Panel", "alarm_control_panel"),
        ("Automation", "automation"),
        ("Camera", "camera"),
        ("Climate", "climate"),
        ("Cover", "curtain"),
        ("Fan", "fan"),
        ("Input Number", "input_number"),
        ("Lawn Mower", "lawn_mower"),
        ("Light / Switch", "switch"),
        ("Lock", "lock"),
        ("Media Player", "media_player"),
        ("Pin Window", "pin_window"),
        ("Scene", "scene"),
        ("Script", "script"),
        ("Sensor", "widget"),
        ("Sun", "sun"),
        ("Vacuum", "vacuum"),
        ("Weather", "weather"),
        ("3D Printer", "3d_printer"),
    ]

    # Config keys that only mean something for certain tile types. They are
    # dropped when a tile changes type, otherwise e.g. a former Light tile keeps
    # service="light.toggle", which the dispatcher honours before the type.
    TYPE_SPECIFIC_KEYS = {
        'service': {'switch'},
        'action': {'automation', 'lock'},
        'script_variables': {'script'},
        'precision': {'widget'},
        'display_style': {'widget'},
        'sensor_min': {'widget'},
        'sensor_max': {'widget'},
        'entry_animation': {'widget', 'sun'},
        'show_album_art': {'media_player'},
        'animated_bg': {'media_player'},
        'camera_mode': {'camera'},
        'camera_size': {'camera'},
        'printer_state_entity': {'3d_printer'},
        'printer_progress_entity': {'3d_printer'},
        'printer_camera_entity': {'3d_printer'},
        'printer_nozzle_entity': {'3d_printer'},
        'printer_nozzle_target_entity': {'3d_printer'},
        'printer_bed_entity': {'3d_printer'},
        'printer_bed_target_entity': {'3d_printer'},
        'printer_pause_entity': {'3d_printer'},
        'printer_stop_entity': {'3d_printer'},
    }

    @staticmethod
    def _get_type_definitions():
        return [
            (t("button_editor.type.alarm_control_panel"), "alarm_control_panel"),
            (t("button_editor.type.automation"), "automation"),
            (t("button_editor.type.camera"), "camera"),
            (t("button_editor.type.climate"), "climate"),
            (t("button_editor.type.cover"), "curtain"),
            (t("button_editor.type.fan"), "fan"),
            (t("button_editor.type.input_number"), "input_number"),
            (t("button_editor.type.lawn_mower"), "lawn_mower"),
            (t("button_editor.type.light_switch"), "switch"),
            (t("button_editor.type.lock"), "lock"),
            (t("button_editor.type.media_player"), "media_player"),
            (t("button_editor.type.pin_window"), "pin_window"),
            (t("button_editor.type.scene"), "scene"),
            (t("button_editor.type.script"), "script"),
            (t("button_editor.type.sensor"), "widget"),
            (t("button_editor.type.sun"), "sun"),
            (t("button_editor.type.vacuum"), "vacuum"),
            (t("button_editor.type.weather"), "weather"),
            (t("button_editor.type.3d_printer"), "3d_printer"),
        ]

    saved = pyqtSignal(dict)
    cancelled = pyqtSignal()
    size_changed = pyqtSignal()
    custom_colors_changed = pyqtSignal(list)

    # Class-level preference for entity display format (persists across instances)
    _global_show_friendly_names = True

    def __init__(
        self,
        entities: list,
        config: dict | None = None,
        slot: int = 0,
        theme_manager=None,
        input_manager=None,
        parent=None,
    ):
        super().__init__(parent)
        self.entities = entities or []
        self.config = config or {}
        self.slot = slot
        self.theme_manager = theme_manager
        self.input_manager = input_manager
        self.custom_colors = []
        self._custom_swatch_btns = []
        self._editing_custom_hex = None
        self._short_form = False  # a tile being added: only the name and colour, until "More options"

        # Connect input manager if available
        if self.input_manager:
            self.input_manager.recorded.connect(self.on_shortcut_recorded)

        self.setup_ui()
        self.load_config()
        self.cancelled.connect(self._abort_recording)

    def _update_stylesheet(self):
        """Update the stylesheet matching the active theme."""
        if self.theme_manager:
            colors = self.theme_manager.get_colors()
        else:
            # Fallback to dark theme colors
            colors = {
                'text': '#e0e0e0',
                'window_text': '#ffffff',
                'border': '#555555',
                'base': '#2d2d2d',
                'button': '#3d3d3d',
                'button_text': '#ffffff',
                'accent': '#007aff',
            }

        # Check if using light or dark text to determine background contrast
        is_light = colors.get('text', '#ffffff') == '#1e1e1e'

        # Input backgrounds: slightly darker/lighter than base
        if is_light:
            input_bg = "rgba(0, 0, 0, 0.05)"
            input_border = "rgba(0, 0, 0, 0.15)"
            input_focus_bg = "rgba(0, 0, 0, 0.08)"
            color_btn_border = "#333"
            section_header_color = "#666666"  # Dark gray for light mode
            custom_btn_ring = "rgba(0, 0, 0, 0.28)"
            pill_bg = "rgba(0, 0, 0, 0.05)"
        else:
            input_bg = "rgba(255, 255, 255, 0.08)"
            input_border = "rgba(255, 255, 255, 0.1)"
            input_focus_bg = "rgba(255, 255, 255, 0.12)"
            color_btn_border = "white"
            section_header_color = "#8e8e93"  # Apple gray for dark mode
            custom_btn_ring = "rgba(255, 255, 255, 0.3)"
            pill_bg = "rgba(255, 255, 255, 0.07)"

        for toggle in self.findChildren(ToggleSwitch):
            toggle.set_accent(colors['accent'])
            toggle.set_text_color(colors['text'])

        self.picker.apply_theme(QColor(colors['base']), QColor(colors['accent']))
        self.setStyleSheet(f"""
            QWidget {{ 
                font-family: {Typography.FONT_FAMILY_UI}; 
                font-size: {Typography.SIZE_BODY};
                color: {colors['text']};
            }}
            QLabel#headerTitle {{
                font-size: {Typography.SIZE_HEADER};
                font-weight: {Typography.WEIGHT_SEMIBOLD};
                color: {colors['window_text']};
            }}
            QLabel#sectionHeader {{
                font-size: {Typography.SIZE_SMALL};
                font-weight: {Typography.WEIGHT_BOLD};
                color: {section_header_color};
                margin-bottom: 4px;
            }}
            QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
                background-color: {input_bg};
                border: 1px solid {input_border};
                border-radius: {Dimensions.RADIUS_MEDIUM};
                padding: 6px 10px;
                color: {colors['text']};
                selection-background-color: {colors['accent']};
            }}
            QComboBox QAbstractItemView {{
                background-color: {colors['base']};
                border: 1px solid {colors['border']};
                color: {colors['text']};
                selection-background-color: {colors['accent']};
            }}
            QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{
                border: 1px solid {colors['accent']};
                background-color: {input_focus_bg};
            }}
            QPushButton {{
                background-color: {colors['button']};
                color: {colors['button_text']};
                border: 1px solid {colors['border']};
                border-radius: {Dimensions.RADIUS_MEDIUM};
                padding: {Dimensions.PADDING_MEDIUM} {Dimensions.PADDING_LARGE};
                font-weight: {Typography.WEIGHT_MEDIUM};
            }}
            QPushButton:hover {{ background-color: {colors['accent']}; color: white; }}
            QPushButton:pressed {{ background-color: {colors['accent']}; }}
            
            QPushButton#primaryBtn {{
                background-color: {colors['accent']};
                color: white;
                border: none;
            }}
            QPushButton#primaryBtn:hover {{ background-color: #006ce6; }}
            
            QPushButton#colorBtn {{
                border-radius: {Dimensions.RADIUS_SMALL};
                border: 2px solid transparent;
            }}
            QPushButton#colorBtn:checked {{
                border: 2px solid {color_btn_border};
            }}

            QPushButton#colorBtnCustom {{
                border-radius: {Dimensions.RADIUS_SMALL};
                border: 2px solid {custom_btn_ring};
            }}
            QPushButton#colorBtnCustom:checked {{
                border: 2px solid {color_btn_border};
            }}

            QPushButton#colorSaveBtn {{
                background-color: {colors['accent']};
                color: white;
                border: none;
                border-radius: {Dimensions.RADIUS_MEDIUM};
                font-weight: {Typography.WEIGHT_SEMIBOLD};
                padding: 0px;
            }}
            QPushButton#colorSaveBtn:hover {{ background-color: #006ce6; }}

            QWidget#colorPickerPill {{
                background-color: {pill_bg};
                border-radius: 10px;
            }}

            QPushButton#recordBtn {{
                background-color: #C62828;
                border: none;
                border-radius: {Dimensions.RADIUS_MEDIUM};
            }}
            QPushButton#recordBtn:hover {{
                background-color: #B71C1C;
            }}
            QPushButton#recordBtn:checked {{
                background-color: #8E0000;
            }}
            
            QWidget#recordIcon {{
                background-color: white;
                border-radius: {Dimensions.RADIUS_MEDIUM};
            }}
            
            QPushButton#friendlyToggleBtn {{
                padding: {Dimensions.PADDING_MEDIUM} {Dimensions.PADDING_SMALL};
                font-size: {Typography.SIZE_SMALL};
            }}
        """)

    def setup_ui(self):
        # Listen for theme changes
        if self.theme_manager:
            self.theme_manager.theme_changed.connect(self._update_stylesheet)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(10)

        # 1. Header
        header_layout = QHBoxLayout()
        header_layout.setContentsMargins(0, 0, 0, 10)

        self.cancel_btn = QPushButton(t("button_editor.cancel_btn"))
        self.cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cancel_btn.clicked.connect(self._go_back)

        self.title_label = QLabel()  # filled in by load_config
        self.title_label.setObjectName("headerTitle")
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.save_btn = QPushButton(t("button_editor.save_btn"))
        self.save_btn.setObjectName("primaryBtn")
        self.save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.save_btn.clicked.connect(self.save)
        keep_place = self.save_btn.sizePolicy()
        keep_place.setRetainSizeWhenHidden(True)  # the title stays centred on the search page
        self.save_btn.setSizePolicy(keep_place)

        header_layout.addWidget(self.cancel_btn)
        header_layout.addWidget(self.title_label)
        header_layout.addWidget(self.save_btn)

        layout.addLayout(header_layout)

        # 2. Search page: the first step when adding a tile
        self.picker = EntityPicker(
            lambda entity_id: entity_domain(entity_id) in _TYPE_BY_DOMAIN, t("button_editor.search_placeholder")
        )
        self.picker.picked.connect(self._on_entity_picked)
        self.picker.closed.connect(self.cancelled)
        layout.addWidget(self.picker)

        # What no device stands for: "3D Printer, Pin Window…"
        self.by_hand_btn = QPushButton(f'{t("button_editor.type.3d_printer")}, {t("button_editor.type.pin_window")}…')
        self.by_hand_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.by_hand_btn.clicked.connect(lambda: self._start_form({}, short=False))
        layout.addWidget(self.by_hand_btn)

        # 3. Form
        self.form_page = QWidget()
        self.form = QFormLayout(self.form_page)
        self.form.setContentsMargins(0, 0, 0, 0)
        self.form.setVerticalSpacing(8)
        self.form.setHorizontalSpacing(16)

        # --- Config Section ---
        self._add_section_header(t("button_editor.section.configuration"))

        self.label_input = QLineEdit()
        self.label_input.setPlaceholderText(t("button_editor.label_placeholder"))
        self.label_input.returnPressed.connect(self.save)
        self.form.addRow(t("button_editor.label_label"), self.label_input)

        self.type_combo = QComboBox()
        self.type_combo.addItems([td[0] for td in self._get_type_definitions()])
        self.type_combo.currentIndexChanged.connect(self.on_type_changed)
        self.form.addRow(t("button_editor.type_label"), self.type_combo)

        # Display Toggle (Global across all entity dropdowns)
        self.friendly_toggle_btn = QPushButton(
            t("button_editor.show_ids_btn")
            if ButtonEditWidget._global_show_friendly_names
            else t("button_editor.show_names_btn")
        )
        self.friendly_toggle_btn.setObjectName("friendlyToggleBtn")
        self.friendly_toggle_btn.setMinimumWidth(110)
        self.friendly_toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.friendly_toggle_btn.setToolTip(t("button_editor.show_ids_tooltip"))
        self.friendly_toggle_btn.clicked.connect(self._toggle_entity_display)
        self.form.addRow(t("button_editor.display_label"), self.friendly_toggle_btn)

        self.entity_combo = self._create_entity_combo()
        self.entity_combo.lineEdit().setPlaceholderText(t("button_editor.entity_placeholder"))
        self.entity_combo.lineEdit().returnPressed.connect(self.save)
        self.populate_entities()

        self.form.addRow(t("button_editor.entity_label"), self.entity_combo)

        # Show Album Art (Media Player Only)
        self.show_album_art_check = ToggleSwitch(t("button_editor.album_art_toggle"))
        self.show_album_art_check.setToolTip(t("button_editor.album_art_tooltip"))
        self.show_album_art_check.setChecked(True)
        self.show_album_art_check.setVisible(False)
        self.form.addRow("", self.show_album_art_check)

        # Animated Background (Media Player Only)
        self.animated_bg_toggle = ToggleSwitch(t("button_editor.animated_bg_toggle"))
        self.animated_bg_toggle.setToolTip(t("button_editor.animated_bg_tooltip"))
        self.animated_bg_toggle.setChecked(True)
        self.animated_bg_toggle.setVisible(False)
        self.form.addRow("", self.animated_bg_toggle)

        # Precision (Widget/Sensor Only)
        self.precision_spin = QSpinBox()
        self.precision_spin.setRange(0, 5)
        self.precision_spin.setToolTip(t("button_editor.decimals_tooltip"))
        self.precision_spin.setVisible(False)
        self.form.addRow(t("button_editor.decimals_label"), self.precision_spin)

        # Display Style (Widget/Sensor Only) — Normal / Gauge / Bar
        self.display_style_combo = QComboBox()
        self.display_style_combo.addItems(
            [
                t("button_editor.display_style_normal"),
                t("button_editor.display_style_gauge"),
                t("button_editor.display_style_bar"),
                t("button_editor.display_style_perimeter"),
            ]
        )
        self.display_style_combo.setToolTip(t("button_editor.display_style_tooltip"))
        self.form.addRow(t("button_editor.display_style_label"), self.display_style_combo)
        self.form.setRowVisible(self.display_style_combo, False)

        self.sensor_min_spin = QDoubleSpinBox()
        self.sensor_min_spin.setRange(-1_000_000_000.0, 1_000_000_000.0)
        self.sensor_min_spin.setDecimals(2)
        self.sensor_min_spin.setValue(0.0)
        self.sensor_min_spin.setToolTip(t("button_editor.min_tooltip"))
        self.form.addRow(t("button_editor.min_label"), self.sensor_min_spin)
        self.form.setRowVisible(self.sensor_min_spin, False)

        self.sensor_max_spin = QDoubleSpinBox()
        self.sensor_max_spin.setRange(-1_000_000_000.0, 1_000_000_000.0)
        self.sensor_max_spin.setDecimals(2)
        self.sensor_max_spin.setValue(100.0)
        self.sensor_max_spin.setToolTip(t("button_editor.max_tooltip"))
        self.form.addRow(t("button_editor.max_label"), self.sensor_max_spin)
        self.form.setRowVisible(self.sensor_max_spin, False)

        self.entry_animation_toggle = ToggleSwitch(t("button_editor.entry_animation_toggle"))
        self.entry_animation_toggle.setToolTip(t("button_editor.entry_animation_tooltip"))
        self.entry_animation_toggle.setChecked(True)
        self.form.addRow("", self.entry_animation_toggle)
        self.form.setRowVisible(self.entry_animation_toggle, False)

        self.display_style_combo.currentIndexChanged.connect(self._on_display_style_changed)

        # Service (Switches only)
        self.service_label = QLabel(t("button_editor.service_label"))
        self.service_combo = QComboBox()
        self.service_combo.addItems(["toggle", "turn_on", "turn_off"])
        self.form.addRow(self.service_label, self.service_combo)

        # Automation Action (Automation Only)
        self.automation_action_label = QLabel(t("button_editor.action_label"))
        self.automation_action_combo = QComboBox()
        self.automation_action_combo.addItems(
            [t("button_editor.automation_toggle"), t("button_editor.automation_trigger")]
        )
        self.automation_action_combo.setToolTip(t("button_editor.automation_tooltip"))
        self.automation_action_label.setVisible(False)
        self.automation_action_combo.setVisible(False)
        self.form.addRow(self.automation_action_label, self.automation_action_combo)

        # Lock Action (Lock Only)
        self.lock_action_label = QLabel(t("button_editor.action_label"))
        self.lock_action_combo = QComboBox()
        self.lock_action_combo.addItems(
            [t("button_editor.lock_toggle_smart"), t("button_editor.lock_lock"), t("button_editor.lock_unlock")]
        )
        self.lock_action_combo.setToolTip(t("button_editor.lock_tooltip"))
        self.lock_action_label.setVisible(False)
        self.lock_action_combo.setVisible(False)
        self.form.addRow(self.lock_action_label, self.lock_action_combo)

        # Script Arguments (Script Only)
        self.script_args_label = QLabel(t("button_editor.arguments_label"))
        self.script_args_label.setVisible(False)
        self.script_arg_rows = []

        self.script_args_widget = QWidget()
        script_args_layout = QVBoxLayout(self.script_args_widget)
        script_args_layout.setContentsMargins(0, 0, 0, 0)
        script_args_layout.setSpacing(6)

        self.script_args_container = QVBoxLayout()
        self.script_args_container.setSpacing(4)
        script_args_layout.addLayout(self.script_args_container)

        self.script_add_arg_btn = QPushButton(t("button_editor.add_argument_btn"))
        self.script_add_arg_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.script_add_arg_btn.clicked.connect(lambda: self._add_script_arg_row())
        script_args_layout.addWidget(self.script_add_arg_btn)

        self.script_args_widget.setVisible(False)
        self.form.addRow(self.script_args_label, self.script_args_widget)

        # 3D Printer specific fields
        self.printer_state_label = QLabel(t("button_editor.printer.state_label"))
        self.printer_state_combo = self._create_entity_combo()
        self.form.addRow(self.printer_state_label, self.printer_state_combo)

        self.printer_progress_label = QLabel(t("button_editor.printer.progress_label"))
        self.printer_progress_combo = self._create_entity_combo()
        self.form.addRow(self.printer_progress_label, self.printer_progress_combo)

        self.printer_camera_label = QLabel(t("button_editor.printer.camera_label"))
        self.printer_camera_combo = self._create_entity_combo()
        self.form.addRow(self.printer_camera_label, self.printer_camera_combo)

        self.printer_nozzle_label = QLabel(t("button_editor.printer.nozzle_label"))
        self.printer_nozzle_combo = self._create_entity_combo()
        self.form.addRow(self.printer_nozzle_label, self.printer_nozzle_combo)

        self.printer_nozzle_target_label = QLabel(t("button_editor.printer.nozzle_target_label"))
        self.printer_nozzle_target_combo = self._create_entity_combo()
        self.form.addRow(self.printer_nozzle_target_label, self.printer_nozzle_target_combo)

        self.printer_bed_label = QLabel(t("button_editor.printer.bed_label"))
        self.printer_bed_combo = self._create_entity_combo()
        self.form.addRow(self.printer_bed_label, self.printer_bed_combo)

        self.printer_bed_target_label = QLabel(t("button_editor.printer.bed_target_label"))
        self.printer_bed_target_combo = self._create_entity_combo()
        self.form.addRow(self.printer_bed_target_label, self.printer_bed_target_combo)

        self.printer_pause_label = QLabel(t("button_editor.printer.pause_label"))
        self.printer_pause_combo = self._create_entity_combo()
        self.form.addRow(self.printer_pause_label, self.printer_pause_combo)

        self.printer_stop_label = QLabel(t("button_editor.printer.stop_label"))
        self.printer_stop_combo = self._create_entity_combo()
        self.form.addRow(self.printer_stop_label, self.printer_stop_combo)

        # --- Appearance Section ---
        self.appearance_header = self._add_section_header(t("button_editor.section.appearance"))

        # Icon Input
        self.icon_input = QLineEdit()
        self.icon_input.setPlaceholderText(t("button_editor.icon_placeholder"))
        self.icon_input.returnPressed.connect(self.save)
        self.form.addRow(t("button_editor.icon_label"), self.icon_input)
        self.icon_label = self.form.labelForField(self.icon_input)

        # Color Picker
        color_widget = QWidget()
        color_outer_layout = QVBoxLayout(color_widget)
        color_outer_layout.setContentsMargins(0, 0, 0, 0)
        color_outer_layout.setSpacing(6)

        # --- Swatch row ---
        color_btn_row_widget = QWidget()
        color_btn_row_layout = QHBoxLayout(color_btn_row_widget)
        color_btn_row_layout.setContentsMargins(0, 0, 0, 0)
        color_btn_row_layout.setSpacing(8)
        self.color_button_row = color_btn_row_layout

        self.preset_colors = [
            ("#4285F4", t("button_editor.color.blue")),
            ("#34A853", t("button_editor.color.green")),
            ("#B71C1C", t("button_editor.color.red")),
            ("#E65100", t("button_editor.color.orange")),
            ("#6A1B9A", t("button_editor.color.purple")),
            ("#AD1457", t("button_editor.color.pink")),
            ("#607D8B", t("button_editor.color.gray")),
            ("#3C3C3C", t("button_editor.color.sensor_gray")),
        ]

        self.color_buttons = []
        self.selected_color = "#4285F4"

        for color_hex, tooltip in self.preset_colors:
            btn = QPushButton()
            btn.setObjectName("colorBtn")
            btn.setFixedSize(24, 24)
            btn.setCheckable(True)
            btn.setToolTip(tooltip)
            if color_hex == "#3C3C3C":
                btn.setStyleSheet("""
                    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                        stop:0 #ffffff, stop:0.49 #ffffff,
                        stop:0.51 #3c3c3c, stop:1 #3c3c3c);
                """)
            else:
                btn.setStyleSheet(f"background-color: {color_hex};")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda checked, c=color_hex: self.select_color(c))
            color_btn_row_layout.addWidget(btn)
            self.color_buttons.append((btn, color_hex))

        # Rainbow button (opens custom picker)
        self.rainbow_btn = QPushButton()
        self.rainbow_btn.setObjectName("colorBtn")
        self.rainbow_btn.setFixedSize(24, 24)
        self.rainbow_btn.setCheckable(True)
        self.rainbow_btn.setToolTip(t("button_editor.color.custom_tooltip"))
        self.rainbow_btn.setStyleSheet("""
            background: qlineargradient(x1:0, y1:1, x2:1, y2:0,
                stop:0 #ff0000, stop:0.17 #ffff00, stop:0.33 #00ff00,
                stop:0.5 #00ffff, stop:0.67 #0000ff, stop:0.83 #ff00ff,
                stop:1 #ff0000);
            border-radius: 4px;
        """)
        self.rainbow_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.rainbow_btn.toggled.connect(self._on_rainbow_toggled)
        color_btn_row_layout.addWidget(self.rainbow_btn)
        color_btn_row_layout.addStretch()

        color_outer_layout.addWidget(color_btn_row_widget)

        # --- Inline custom color picker (hidden by default) ---
        self.color_picker_container = QWidget()
        self.color_picker_container.setObjectName("colorPickerPill")
        self.color_picker_container.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        picker_layout = QVBoxLayout(self.color_picker_container)
        picker_layout.setContentsMargins(10, 10, 10, 10)
        picker_layout.setSpacing(8)

        self.hue_slider = HueSlider()
        picker_layout.addWidget(self.hue_slider)

        picker_bottom = QWidget()
        picker_bottom_row = QHBoxLayout(picker_bottom)
        picker_bottom_row.setContentsMargins(0, 0, 0, 0)
        picker_bottom_row.setSpacing(6)

        self.hex_input = QLineEdit()
        self.hex_input.setPlaceholderText("#RRGGBB")
        self.hex_input.setMaximumWidth(100)
        picker_bottom_row.addWidget(self.hex_input)
        picker_bottom_row.addStretch()

        self.save_color_btn = QPushButton("+")
        self.save_color_btn.setObjectName("colorSaveBtn")
        self.save_color_btn.setFixedSize(32, 32)
        self.save_color_btn.setToolTip(t("button_editor.color.save_swatch_tooltip"))
        self.save_color_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        picker_bottom_row.addWidget(self.save_color_btn)

        picker_layout.addWidget(picker_bottom)
        self.color_picker_container.setVisible(False)
        color_outer_layout.addWidget(self.color_picker_container)

        # Connections
        self.hue_slider.hue_changed.connect(self._on_hue_changed)
        self.hex_input.editingFinished.connect(self._on_hex_input_finished)
        self.save_color_btn.clicked.connect(self._on_save_custom_color)

        self.form.addRow(t("button_editor.color_label"), color_widget)
        self.color_widget = color_widget
        self.color_label = self.form.labelForField(color_widget)

        # --- Shortcut Section ---
        self.shortcut_header = self._add_section_header(t("button_editor.section.shortcut"))

        self.custom_shortcut_check = ToggleSwitch(t("button_editor.custom_shortcut_toggle"))
        self.custom_shortcut_check.toggled.connect(self.on_custom_shortcut_toggled)
        self.form.addRow("", self.custom_shortcut_check)

        shortcut_keys_container = QWidget()
        shortcut_row = QHBoxLayout(shortcut_keys_container)
        shortcut_row.setContentsMargins(0, 0, 0, 0)
        self.shortcut_display = QLineEdit()
        self.shortcut_display.setReadOnly(True)
        self.shortcut_display.setPlaceholderText(t("settings.shortcut.placeholder"))

        self.record_btn = QPushButton()
        self.record_btn.setObjectName("recordBtn")
        self.record_btn.setCheckable(True)
        self.record_btn.setFixedSize(40, 32)
        self.record_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.record_btn.clicked.connect(self.toggle_recording)

        # Inner Icon Widget
        btn_layout = QHBoxLayout(self.record_btn)
        btn_layout.setContentsMargins(0, 0, 0, 0)
        btn_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.record_icon = QWidget()
        self.record_icon.setObjectName("recordIcon")
        self.record_icon.setFixedSize(12, 12)
        self.record_icon.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        btn_layout.addWidget(self.record_icon)

        # Add to row
        shortcut_row.addWidget(self.shortcut_display, 8)
        shortcut_row.addSpacing(12)
        shortcut_row.addWidget(self.record_btn)
        shortcut_row.addStretch(2)

        self.shortcut_keys_container = shortcut_keys_container
        self.form.addRow(t("button_editor.keys_label"), shortcut_keys_container)

        self.more_btn = QPushButton(t("button_editor.more_options"))
        self.more_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.more_btn.clicked.connect(self._show_more_options)
        self.form.addRow(self.more_btn)

        layout.addWidget(self.form_page)
        self._update_stylesheet()
        self.adjustSize()

    def _create_entity_combo(self):
        """Create a combobox configured for long entity IDs, preventing layout clipping."""
        combo = QComboBox()
        combo.setEditable(True)
        combo.setMaxVisibleItems(15)
        combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        combo.setMinimumContentsLength(10)

        # Configure the completer for partial, case-insensitive substring matching
        combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        completer = combo.completer()
        if completer:
            completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
            completer.setFilterMode(Qt.MatchFlag.MatchContains)
            completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)

        return combo

    def _add_section_header(self, title):
        lbl = QLabel(title)
        lbl.setObjectName("sectionHeader")
        self.form.addRow(lbl)
        return lbl

    def update_entities(self, entities: list):
        """Update available entities list dynamically without resetting user edits."""
        self.entities = entities or []
        self.populate_entities()
        self.picker.set_entities(self.entities)

    # ── Adding a tile: search first, then a short form ──

    def _show_page(self, search: bool):
        for widget in (self.form_page, self.save_btn):
            widget.setVisible(not search)
        self.by_hand_btn.setVisible(search)
        # Back to the search, if that is where this form came from
        from_search = not search and not self.config and bool(self.entities)
        self.cancel_btn.setText(t("settings.back_btn" if from_search else "button_editor.cancel_btn"))
        if search:
            self.picker.set_entities(self.entities)
            self.picker.open()
        else:
            self.picker.hide()
        self.size_changed.emit()

    def _go_back(self):
        if self.form_page.isHidden() or self.config or not self.entities:
            self.cancelled.emit()
        else:
            self._abort_recording()
            self._show_page(search=True)

    def _on_entity_picked(self, entity: dict):
        entity_id = entity['entity_id']
        # No icon: a tile without one follows the icon Home Assistant has for the entity.
        found = {'type': _TYPE_BY_DOMAIN[entity_domain(entity_id)], 'entity_id': entity_id}
        self._start_form({**found, 'label': entity_label(entity)}, short=True)

    def _start_form(self, values: dict, short: bool):
        self._short_form = short
        self._fill_form(values)
        self._show_page(search=False)
        self.label_input.setFocus()
        self.label_input.selectAll()

    def _show_more_options(self):
        self._short_form = False
        self._show_all_rows()
        self.on_type_changed(self.type_combo.currentIndex())  # hides what this type doesn't have

    def _show_all_rows(self):
        for row in range(self.form.rowCount()):
            self.form.setRowVisible(row, True)

    def _apply_short_form(self):
        self.form.setRowVisible(self.more_btn, self._short_form)
        if self._short_form:
            keep = [self.form.getWidgetPosition(w)[0] for w in (self.label_input, self.color_widget, self.more_btn)]
            for row in set(range(self.form.rowCount())) - set(keep):
                self.form.setRowVisible(row, False)

    def populate_entities(self):
        """Fill entity dropdown based on the selected button type with high-performance bulk insertion."""
        type_idx = self.type_combo.currentIndex()
        current_type = self.TYPE_DEFINITIONS[type_idx][1] if 0 <= type_idx < len(self.TYPE_DEFINITIONS) else None
        printer_combos = self._printer_combos()
        fill_printer = current_type == '3d_printer' and bool(printer_combos)

        # Remember the selections (entity IDs) to restore them afterwards
        current_entity = self._get_combo_entity_id(self.entity_combo)
        printer_ids = [self._get_combo_entity_id(c) for c in printer_combos] if fill_printer else []

        # Bulk insertion with signals and repaints off, so a large HA instance doesn't freeze the UI
        combos = [self.entity_combo, *printer_combos]
        for combo in combos:
            combo.blockSignals(True)
            combo.setUpdatesEnabled(False)
            combo.clear()
        try:
            if not self.entities:
                return
            show_friendly = ButtonEditWidget._global_show_friendly_names
            self._fill_entity_combo(
                self.entity_combo, self._entity_items(_ENTITY_DOMAINS.get(current_type)), show_friendly
            )
            self._restore_combo_selection(self.entity_combo, current_entity)
            if fill_printer:
                # Any entity can feed a printer field, so these lists are unfiltered.
                all_items = self._entity_items(None)
                for combo, entity_id in zip(printer_combos, printer_ids, strict=True):
                    self._fill_entity_combo(combo, all_items, show_friendly)
                    self._restore_combo_selection(combo, entity_id)
        finally:
            for combo in combos:
                combo.setUpdatesEnabled(True)
                combo.blockSignals(False)

    def _printer_combos(self) -> list:
        """The 3D printer entity pickers, in _PRINTER_FIELDS order (none before they exist)."""
        if not hasattr(self, 'printer_state_combo'):
            return []
        return [getattr(self, f'printer_{field}_combo') for field in _PRINTER_FIELDS]

    def _entity_items(self, allowed_domains) -> list:
        """(entity_id, friendly name) of entities in allowed_domains (all if None), by domain then ID."""
        items = []
        for entity in self.entities:
            eid = entity.get('entity_id', '')
            if not eid:
                continue
            domain = eid.split('.')[0] if '.' in eid else 'other'
            if not allowed_domains or domain in allowed_domains:
                items.append((domain, eid, entity.get('attributes', {}).get('friendly_name', eid)))
        items.sort(key=lambda item: (item[0], item[1]))
        return [(eid, friendly) for _, eid, friendly in items]

    @staticmethod
    def _fill_entity_combo(combo, items: list, show_friendly: bool):
        for eid, friendly in items:
            combo.addItem(friendly if show_friendly else eid, eid)
            tooltip = f"{friendly} ({eid})" if show_friendly else f"{eid} ({friendly})"
            combo.setItemData(combo.count() - 1, tooltip, Qt.ItemDataRole.ToolTipRole)

    def _get_combo_entity_id(self, combo):
        """Get the entity ID from a combo, whether from userData or typed text."""
        # If the user has typed nothing or it is cleared, return empty
        text = combo.currentText().strip()
        if not text:
            return ""

        # Prefer the selected row: several entities can share one friendly name,
        # and findText() would always resolve to the first of them.
        cur = combo.currentIndex()
        if cur >= 0 and combo.itemText(cur) == text:
            return combo.itemData(cur)

        # Otherwise (text typed by hand) match by display text
        idx = combo.findText(text)
        if idx >= 0:
            return combo.itemData(idx)

        # Fallback: user typed a custom entity ID
        return text

    def _restore_combo_selection(self, combo, entity_id):
        """Restore a combo's selection by entity ID (stored in UserRole)."""
        if not entity_id:
            combo.setCurrentIndex(-1)
            combo.setCurrentText("")
            return
        # Search UserRole data for the entity_id
        for i in range(combo.count()):
            if combo.itemData(i) == entity_id:
                combo.setCurrentIndex(i)
                return
        # Not found in list — set as typed text (custom entity)
        combo.setCurrentText(entity_id)

    def _toggle_entity_display(self):
        """Toggle between friendly name and entity ID display in all combos."""
        ButtonEditWidget._global_show_friendly_names = not ButtonEditWidget._global_show_friendly_names
        self.friendly_toggle_btn.setText(
            t("button_editor.show_ids_btn")
            if ButtonEditWidget._global_show_friendly_names
            else t("button_editor.show_names_btn")
        )
        self.populate_entities()

    def _current_type(self):
        idx = self.type_combo.currentIndex()
        return self.TYPE_DEFINITIONS[idx][1] if 0 <= idx < len(self.TYPE_DEFINITIONS) else 'switch'

    def _on_display_style_changed(self, *_):
        """Show Min/Max rows only when Gauge or Bar is selected AND type is sensor."""
        is_sensor = self._current_type() == 'widget'
        style_idx = self.display_style_combo.currentIndex()
        needs_range = is_sensor and style_idx in (1, 2, 3)
        self.form.setRowVisible(self.sensor_min_spin, needs_range)
        self.form.setRowVisible(self.sensor_max_spin, needs_range)

        needs_anim = is_sensor and style_idx in (1, 3)  # the gauge and perimeter styles
        self.form.setRowVisible(self.entry_animation_toggle, needs_anim)

        # Hide color palette for sensor with Normal display style
        if is_sensor:
            show_color = style_idx != 0
            self.color_widget.setVisible(show_color)
            self.color_label.setVisible(show_color)
            self.icon_input.setVisible(not show_color)
            self.icon_label.setVisible(not show_color)

        self.size_changed.emit()

    def on_type_changed(self, index):
        current_type = self.TYPE_DEFINITIONS[index][1] if 0 <= index < len(self.TYPE_DEFINITIONS) else 'switch'

        self.show_album_art_check.setVisible(current_type == 'media_player')
        self.animated_bg_toggle.setVisible(current_type == 'media_player')
        self.service_combo.setVisible(current_type == 'switch')
        self.service_label.setVisible(current_type == 'switch')

        # Show precision for widget/sensor
        is_sensor = current_type == 'widget'
        self.precision_spin.setVisible(is_sensor)
        self.form.setRowVisible(self.display_style_combo, is_sensor)
        self._on_display_style_changed()

        is_camera = current_type == 'camera'

        # Show automation specific controls
        is_automation = current_type == 'automation'
        self.automation_action_combo.setVisible(is_automation)
        self.automation_action_label.setVisible(is_automation)

        # Show lock specific controls
        is_lock = current_type == 'lock'
        self.lock_action_combo.setVisible(is_lock)
        self.lock_action_label.setVisible(is_lock)

        # Show script specific controls
        is_script = current_type == 'script'
        self.script_args_label.setVisible(is_script)
        self.script_args_widget.setVisible(is_script)

        # Show 3D printer specific controls
        is_printer = current_type == '3d_printer'
        self.printer_state_label.setVisible(is_printer)
        self.printer_state_combo.setVisible(is_printer)
        self.printer_progress_label.setVisible(is_printer)
        self.printer_progress_combo.setVisible(is_printer)
        self.printer_camera_label.setVisible(is_printer)
        self.printer_camera_combo.setVisible(is_printer)
        self.printer_nozzle_label.setVisible(is_printer)
        self.printer_nozzle_combo.setVisible(is_printer)
        self.printer_nozzle_target_label.setVisible(is_printer)
        self.printer_nozzle_target_combo.setVisible(is_printer)
        self.printer_bed_label.setVisible(is_printer)
        self.printer_bed_combo.setVisible(is_printer)
        self.printer_bed_target_label.setVisible(is_printer)
        self.printer_bed_target_combo.setVisible(is_printer)
        self.printer_pause_label.setVisible(is_printer)
        self.printer_pause_combo.setVisible(is_printer)
        self.printer_stop_label.setVisible(is_printer)
        self.printer_stop_combo.setVisible(is_printer)

        is_pin = current_type == 'pin_window'

        # Hide standard entity picker if 3D printer or pin_window (no entity needed)
        self.entity_combo.setVisible(not is_printer and not is_pin)
        self.form.labelForField(self.entity_combo).setVisible(not is_printer and not is_pin)

        # Disable appearance section for camera (no icon/color needed)
        self._set_appearance_enabled(not is_camera)

        # Sun and pin_window have no label and no shortcut — hide those rows
        is_sun = current_type == 'sun'
        _hide_label_shortcut = is_sun or is_pin
        self.label_input.setVisible(not _hide_label_shortcut)
        if self.form.labelForField(self.label_input):
            self.form.labelForField(self.label_input).setVisible(not _hide_label_shortcut)

        self.shortcut_header.setVisible(not _hide_label_shortcut)
        self.custom_shortcut_check.setVisible(not _hide_label_shortcut)
        self.shortcut_keys_container.setVisible(not _hide_label_shortcut)
        if self.form.labelForField(self.shortcut_keys_container):
            self.form.labelForField(self.shortcut_keys_container).setVisible(not _hide_label_shortcut)

        # Icon Visibility
        # No icon to choose for 3D printers, sun and pin_window (it follows the state), nor for a drawn sensor
        drawn_sensor = is_sensor and self.display_style_combo.currentIndex() != 0
        show_icon = current_type not in ['3d_printer', 'sun', 'pin_window'] and not drawn_sensor
        self.icon_input.setVisible(show_icon)
        if hasattr(self, 'icon_label'):
            self.icon_label.setVisible(show_icon)

        # Sun: show the animate-on-open toggle (sensor gauge/perimeter are handled by _on_display_style_changed)
        if is_sun:
            self.form.setRowVisible(self.entry_animation_toggle, True)
        elif current_type != 'widget':
            self.form.setRowVisible(self.entry_animation_toggle, False)

        # Color Option Visibility
        # Remove for Weather, Camera, Sun, and pin_window (color is not applicable)
        show_color = current_type not in ['weather', 'camera', 'sun', 'pin_window']
        if hasattr(self, 'color_widget'):
            self.color_widget.setVisible(show_color)
        if hasattr(self, 'color_label'):
            self.color_label.setVisible(show_color)

        # Default color per type when coming from the generic blue default
        if current_type == 'widget' and self.selected_color == "#4285F4":
            self.select_color("#3C3C3C")

        # Find the label associated with the widget and hide it too.
        # Layouts don't automatically hide labels for hidden widgets.
        if self.form.labelForField(self.precision_spin):
            self.form.labelForField(self.precision_spin).setVisible(is_sensor)

        if self.form.labelForField(self.service_combo):
            self.form.labelForField(self.service_combo).setVisible(current_type == 'switch')

        # Refresh entity list for the new type
        self.populate_entities()
        self._apply_short_form()

        # Notify that the layout requirements may have changed
        self.size_changed.emit()

    def _add_script_arg_row(self, key="", value=""):
        """Add a key-value argument row for script variables."""
        row_widget = QWidget()
        row_layout = QHBoxLayout(row_widget)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.setSpacing(4)

        key_input = QLineEdit()
        key_input.setPlaceholderText(t("button_editor.arg_key_placeholder"))
        key_input.setText(key)
        row_layout.addWidget(key_input, 1)

        value_input = QLineEdit()
        value_input.setPlaceholderText(t("button_editor.arg_value_placeholder"))
        value_input.setText(value)
        row_layout.addWidget(value_input, 1)

        remove_btn = QPushButton("✕")
        remove_btn.setFixedSize(28, 28)
        remove_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        row_layout.addWidget(remove_btn)

        row_entry = {'widget': row_widget, 'key_input': key_input, 'value_input': value_input}
        remove_btn.clicked.connect(lambda: self._remove_script_arg_row(row_entry))

        self.script_arg_rows.append(row_entry)
        self.script_args_container.addWidget(row_widget)
        self.size_changed.emit()

    def _remove_script_arg_row(self, row_entry):
        """Remove a script argument row."""
        if row_entry in self.script_arg_rows:
            self.script_arg_rows.remove(row_entry)
            row_entry['widget'].setParent(None)
            row_entry['widget'].deleteLater()
            self.size_changed.emit()

    def _clear_script_arg_rows(self):
        """Remove all script argument rows."""
        for row_entry in self.script_arg_rows[:]:
            row_entry['widget'].setParent(None)
            row_entry['widget'].deleteLater()
        self.script_arg_rows.clear()

    def _set_appearance_enabled(self, enabled: bool):
        """Enable or disable appearance section widgets."""
        # Grey out appearance header
        if hasattr(self, 'appearance_header') and self.appearance_header:
            self.appearance_header.setEnabled(enabled)

        # Icon input and label
        self.icon_input.setEnabled(enabled)
        if hasattr(self, 'icon_label') and self.icon_label:
            self.icon_label.setEnabled(enabled)

        # Color widget and label
        if hasattr(self, 'color_widget'):
            self.color_widget.setEnabled(enabled)
            for btn, _ in self.color_buttons:
                btn.setEnabled(enabled)
        if hasattr(self, 'rainbow_btn'):
            self.rainbow_btn.setEnabled(enabled)
        if hasattr(self, 'hue_slider'):
            self.hue_slider.setEnabled(enabled)
        if hasattr(self, 'hex_input'):
            self.hex_input.setEnabled(enabled)
        if hasattr(self, 'save_color_btn'):
            self.save_color_btn.setEnabled(enabled)
        if hasattr(self, 'color_label') and self.color_label:
            self.color_label.setEnabled(enabled)

    def select_color(self, color_hex):
        self.selected_color = color_hex
        for btn, c in self.color_buttons:
            btn.setChecked(c == color_hex)
        if not hasattr(self, 'rainbow_btn'):
            return
        is_known = any(c == color_hex for _, c in self.color_buttons)
        # Block rainbow_btn signals while we set its state to avoid recursion
        self.rainbow_btn.blockSignals(True)
        self.rainbow_btn.setChecked(not is_known)
        self.rainbow_btn.blockSignals(False)
        if not is_known:
            qc = QColor(color_hex)
            if qc.isValid():
                h = qc.hsvHue()
                self.hue_slider.set_hue(h if h >= 0 else 0)
                self.hex_input.setText(color_hex.upper())
        elif hasattr(self, 'color_picker_container') and self.color_picker_container.isVisible():
            self.color_picker_container.setVisible(False)
            self.size_changed.emit()

    # --- Custom color picker methods ---

    def set_custom_colors(self, colors: list):
        self._editing_custom_hex = None
        self.custom_colors = list(colors)
        stale = {id(b) for b in self._custom_swatch_btns}
        self.color_buttons = [(b, c) for b, c in self.color_buttons if id(b) not in stale]
        for btn in self._custom_swatch_btns:
            self.color_button_row.removeWidget(btn)
            btn.deleteLater()
        self._custom_swatch_btns.clear()
        for hex_color in self.custom_colors:
            self._add_custom_color_swatch(hex_color, save=False)

    def _add_custom_color_swatch(self, color_hex: str, save: bool = True):
        btn = QPushButton()
        btn.setObjectName("colorBtnCustom")
        btn.setFixedSize(24, 24)
        btn.setCheckable(True)
        btn.setToolTip(color_hex)
        btn.setStyleSheet(f"background-color: {color_hex};")
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.clicked.connect(lambda checked, c=color_hex: self.select_color(c))
        btn.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        btn.customContextMenuRequested.connect(lambda pos, c=color_hex, b=btn: self._show_custom_color_menu(pos, c, b))
        # Insert before rainbow button (rainbow is second-to-last, stretch is last)
        insert_pos = self.color_button_row.count() - 2
        self.color_button_row.insertWidget(insert_pos, btn)
        self.color_buttons.append((btn, color_hex))
        self._custom_swatch_btns.append(btn)
        if save:
            self.custom_colors.append(color_hex)
            self.custom_colors_changed.emit(list(self.custom_colors))

    def _on_rainbow_toggled(self, checked: bool):
        self.color_picker_container.setVisible(checked)
        if checked:
            for btn, _ in self.color_buttons:
                btn.setChecked(False)
            self._update_color_from_slider()
        self.size_changed.emit()

    def _update_color_from_slider(self):
        color = QColor.fromHsv(self.hue_slider.get_hue(), 255, 255)
        self.selected_color = color.name().upper()
        self.hex_input.setText(self.selected_color)

    def _on_hue_changed(self, hue: int):
        self._update_color_from_slider()

    def _on_hex_input_finished(self):
        text = self.hex_input.text().strip().lstrip('#')
        if len(text) == 6:
            c = QColor(f"#{text}")
            if c.isValid():
                self.select_color(f"#{text.upper()}")

    def _on_save_custom_color(self):
        if not self.selected_color:
            return
        new_color = self.selected_color.upper()
        if self._editing_custom_hex is not None:
            old_hex = self._editing_custom_hex
            self._editing_custom_hex = None
            self._delete_custom_color_silent(old_hex)
        existing_upper = {c.upper() for _, c in self.color_buttons}
        if new_color not in existing_upper:
            self._add_custom_color_swatch(new_color, save=True)
        self.select_color(new_color)

    def _show_custom_color_menu(self, pos, color_hex: str, btn: QPushButton):
        menu = QMenu(self)
        menu.setStyleSheet(self._menu_stylesheet())
        edit_action = menu.addAction(t("context_menu.edit"))
        delete_action = menu.addAction(t("context_menu.clear"))
        action = menu.exec(btn.mapToGlobal(pos))
        if action == edit_action:
            self._edit_custom_color(color_hex)
        elif action == delete_action:
            self._delete_custom_color(color_hex)

    def _menu_stylesheet(self) -> str:
        if self.theme_manager:
            colors = self.theme_manager.get_colors()
        else:
            colors = {'text': '#e0e0e0', 'accent': '#007aff'}
        is_light = colors.get('text', '#ffffff') == '#1e1e1e'
        bg, border, text = ('#f5f5f5', '#ddd', '#1e1e1e') if is_light else ('#2b2b2b', '#3d3d3d', '#e0e0e0')
        return f"""
            QMenu {{ background-color: {bg}; border: 1px solid {border}; border-radius: 6px; padding: 4px; }}
            QMenu::item {{ background: transparent; padding: 6px 20px 6px 12px; color: {text}; border-radius: 4px; }}
            QMenu::item:selected {{ background-color: #007aff; color: white; }}
        """

    def _edit_custom_color(self, color_hex: str):
        self._editing_custom_hex = color_hex
        qc = QColor(color_hex)
        if qc.isValid():
            h = qc.hsvHue()
            self.hue_slider.set_hue(h if h >= 0 else 0)
            self.selected_color = color_hex.upper()
            self.hex_input.setText(self.selected_color)
        # Deselect all preset/custom buttons
        for btn, _ in self.color_buttons:
            btn.setChecked(False)
        self.rainbow_btn.blockSignals(True)
        self.rainbow_btn.setChecked(True)
        self.rainbow_btn.blockSignals(False)
        self.color_picker_container.setVisible(True)
        self.size_changed.emit()

    def _delete_custom_color(self, color_hex: str):
        self._delete_custom_color_silent(color_hex)
        self.custom_colors_changed.emit(list(self.custom_colors))
        if self.selected_color.upper() == color_hex.upper():
            self.select_color(self.preset_colors[0][0])

    def _delete_custom_color_silent(self, color_hex: str):
        btn_to_remove = next((b for b in self._custom_swatch_btns if b.toolTip().upper() == color_hex.upper()), None)
        if btn_to_remove is None:
            return
        self.color_button_row.removeWidget(btn_to_remove)
        btn_to_remove.deleteLater()
        self._custom_swatch_btns = [b for b in self._custom_swatch_btns if b is not btn_to_remove]
        self.color_buttons = [(b, c) for b, c in self.color_buttons if b is not btn_to_remove]
        self.custom_colors = [c for c in self.custom_colors if c.upper() != color_hex.upper()]

    def load_config(self):
        title = t("button_editor.title_edit" if self.config else "button_editor.title_add")
        if self.title_label.fontMetrics().horizontalAdvance(title) > 150:
            title = title.replace(' ', '\n', 1)  # or it would squeeze the buttons next to it
        self.title_label.setText(title)
        self._short_form = False
        self._fill_form(self.config)
        self._show_page(search=not self.config and bool(self.entities))

    def _fill_form(self, config: dict):
        """Show a tile's settings, with the default for everything it doesn't have."""
        self._show_all_rows()  # the short form of the last tile may have hidden some
        self.label_input.setText(config.get('label', ''))
        self.icon_input.setText(config.get('icon', ''))

        # Find index by internal type name
        config_type = config.get('type', 'switch')
        type_idx = next((i for i, t in enumerate(self.TYPE_DEFINITIONS) if t[1] == config_type), 0)
        self.type_combo.setCurrentIndex(type_idx)

        self._restore_combo_selection(self.entity_combo, config.get('entity_id', ''))

        service = config.get('service', 'toggle')
        svc_name = service.split('.')[-1]
        svc_idx = self.service_combo.findText(svc_name)
        if svc_idx >= 0:
            self.service_combo.setCurrentIndex(svc_idx)

        self.show_album_art_check.setChecked(config.get('show_album_art', True))
        self.animated_bg_toggle.setChecked(config.get('animated_bg', True))
        # Precision
        self.precision_spin.setValue(config.get('precision', 1))

        # Display style (sensor)
        style = config.get('display_style', 'normal')
        idx = {'normal': 0, 'gauge': 1, 'bar': 2, 'perimeter': 3}.get(style, 0)
        self.display_style_combo.setCurrentIndex(idx)
        self.sensor_min_spin.setValue(float(config.get('sensor_min', 0.0)))
        self.sensor_max_spin.setValue(float(config.get('sensor_max', 100.0)))
        self.entry_animation_toggle.setChecked(config.get('entry_animation', True))

        # Automation settings
        automation_action = config.get('action', 'toggle')
        self.automation_action_combo.setCurrentIndex(1 if automation_action == 'trigger' else 0)

        # Script arguments
        self._clear_script_arg_rows()
        for key, value in config.get('script_variables', {}).items():
            self._add_script_arg_row(key, str(value))

        # Lock settings
        lock_action = config.get('action', 'toggle')
        if lock_action == 'lock':
            self.lock_action_combo.setCurrentIndex(1)
        elif lock_action == 'unlock':
            self.lock_action_combo.setCurrentIndex(2)
        else:
            self.lock_action_combo.setCurrentIndex(0)  # Toggle

        # 3D Printer Settings
        self._restore_combo_selection(self.printer_state_combo, config.get('printer_state_entity', ''))
        self._restore_combo_selection(self.printer_progress_combo, config.get('printer_progress_entity', ''))
        self._restore_combo_selection(self.printer_camera_combo, config.get('printer_camera_entity', ''))
        self._restore_combo_selection(self.printer_nozzle_combo, config.get('printer_nozzle_entity', ''))
        self._restore_combo_selection(self.printer_nozzle_target_combo, config.get('printer_nozzle_target_entity', ''))
        self._restore_combo_selection(self.printer_bed_combo, config.get('printer_bed_entity', ''))
        self._restore_combo_selection(self.printer_bed_target_combo, config.get('printer_bed_target_entity', ''))
        self._restore_combo_selection(self.printer_pause_combo, config.get('printer_pause_entity', ''))
        self._restore_combo_selection(self.printer_stop_combo, config.get('printer_stop_entity', ''))

        self.select_color(config.get('color', '#4285F4'))

        # Trigger type-specific UI updates
        self.on_type_changed(self.type_combo.currentIndex())

        # Shortcut
        shortcut = config.get('custom_shortcut', {})
        self.custom_shortcut_check.setChecked(shortcut.get('enabled', False))
        self.shortcut_display.setText(shortcut.get('value', ''))
        self.record_btn.setEnabled(shortcut.get('enabled', False))
        self.shortcut_display.setEnabled(shortcut.get('enabled', False))

    def get_content_height(self):
        # Force layout update to get accurate size after content changes
        self.adjustSize()
        return self.sizeHint().height()

    def save(self):
        """Save changes and emit config."""
        self._abort_recording()
        new_config = self.config.copy() if self.config else {}
        new_config['slot'] = self.slot
        new_config['label'] = self.label_input.text().strip()

        type_idx = self.type_combo.currentIndex()
        btn_type = self.TYPE_DEFINITIONS[type_idx][1] if 0 <= type_idx < len(self.TYPE_DEFINITIONS) else 'switch'
        new_config['type'] = btn_type
        for key, types in self.TYPE_SPECIFIC_KEYS.items():
            if btn_type not in types:
                new_config.pop(key, None)

        # Get entity_id from combo data (UserRole), fallback to typed text
        new_config['entity_id'] = self._get_combo_entity_id(self.entity_combo)
        collect = self._TYPE_FIELD_COLLECTORS.get(btn_type)
        if collect is not None:
            collect(self, new_config)

        new_config['icon'] = self.icon_input.text().strip()
        new_config['color'] = self.selected_color
        new_config['custom_shortcut'] = {
            'enabled': self.custom_shortcut_check.isChecked(),
            'value': self.shortcut_display.text(),
        }
        self.saved.emit(new_config)

    def _collect_climate(self, cfg: dict):
        cfg.pop('advanced_mode', None)  # deprecated legacy key

    def _collect_media_player(self, cfg: dict):
        cfg['show_album_art'] = self.show_album_art_check.isChecked()
        cfg['animated_bg'] = self.animated_bg_toggle.isChecked()

    def _collect_switch(self, cfg: dict):
        if '.' in cfg.get('entity_id', ''):
            cfg['service'] = f"{cfg['entity_id'].split('.')[0]}.{self.service_combo.currentText()}"

    def _collect_widget(self, cfg: dict):
        cfg['precision'] = self.precision_spin.value()
        cfg['display_style'] = ['normal', 'gauge', 'bar', 'perimeter'][self.display_style_combo.currentIndex()]
        cfg['sensor_min'] = self.sensor_min_spin.value()
        cfg['sensor_max'] = self.sensor_max_spin.value()
        cfg['entry_animation'] = self.entry_animation_toggle.isChecked()

    def _collect_sun(self, cfg: dict):
        cfg['entry_animation'] = self.entry_animation_toggle.isChecked()

    def _collect_camera(self, cfg: dict):
        cfg['camera_mode'] = 'stream'
        # Keep an existing size; a new camera starts at 1x1
        cfg.setdefault('span_x', 1)
        cfg.setdefault('span_y', 1)
        cfg['camera_size'] = cfg['span_x']  # kept in sync with the span for compatibility

    def _collect_script(self, cfg: dict):
        variables = {}
        for row in self.script_arg_rows:
            key = row['key_input'].text().strip()
            if key:
                variables[key] = _parse_script_value(row['value_input'].text().strip())
        if variables:
            cfg['script_variables'] = variables
        else:
            cfg.pop('script_variables', None)

    def _collect_automation(self, cfg: dict):
        cfg['action'] = 'trigger' if self.automation_action_combo.currentIndex() == 1 else 'toggle'

    def _collect_lock(self, cfg: dict):
        cfg['action'] = {1: 'lock', 2: 'unlock'}.get(self.lock_action_combo.currentIndex(), 'toggle')

    def _collect_3d_printer(self, cfg: dict):
        for field in _PRINTER_FIELDS:
            cfg[f'printer_{field}_entity'] = self._get_combo_entity_id(getattr(self, f'printer_{field}_combo'))
        # The state entity stands in as the tile's entity_id for generic handling
        cfg['entity_id'] = cfg['printer_state_entity']

    _TYPE_FIELD_COLLECTORS = {
        'climate': _collect_climate,
        'media_player': _collect_media_player,
        'switch': _collect_switch,
        'widget': _collect_widget,
        'sun': _collect_sun,
        'camera': _collect_camera,
        'script': _collect_script,
        'automation': _collect_automation,
        'lock': _collect_lock,
        '3d_printer': _collect_3d_printer,
    }

    def on_custom_shortcut_toggled(self, checked):
        self.record_btn.setEnabled(checked)
        self.shortcut_display.setEnabled(checked)
        if not checked:
            self.record_btn.setChecked(False)
            if self.input_manager:
                self.input_manager.restore_shortcut()
                self.record_icon.setStyleSheet(RECORD_ICON_IDLE_STYLE)

    def toggle_recording(self, checked):
        if not self.input_manager:
            self.record_btn.setChecked(False)
            return

        if checked:
            # Stop State (Square)
            self.record_icon.setStyleSheet("background-color: white; border-radius: 2px;")
            self.shortcut_display.setText(t(SHORTCUT_RECORDING_KEY))
            self.input_manager.start_recording()
        else:
            # Record State (Circle)
            self.record_icon.setStyleSheet(RECORD_ICON_IDLE_STYLE)
            self.input_manager.restore_shortcut()
            # Restore if empty
            if self.shortcut_display.text() == t(SHORTCUT_RECORDING_KEY):
                sc = self.config.get('custom_shortcut', {}) if self.config else {}
                self.shortcut_display.setText(sc.get('value', ''))

    @pyqtSlot(dict)
    def on_shortcut_recorded(self, shortcut):
        if not self.record_btn.isChecked():
            return  # Ignore if we aren't recording

        self.record_btn.setChecked(False)
        self.record_icon.setStyleSheet(RECORD_ICON_IDLE_STYLE)
        self.shortcut_display.setText(shortcut.get('value', ''))
        # Recording stopped the global listeners; bring the dashboard hotkey back.
        if self.input_manager:
            self.input_manager.restore_shortcut()

    def _abort_recording(self):
        """Stop an in-progress shortcut recording (editor saved or cancelled mid-record)."""
        if not self.record_btn.isChecked():
            return
        self.record_btn.setChecked(False)
        self.record_icon.setStyleSheet(RECORD_ICON_IDLE_STYLE)
        if self.input_manager:
            self.input_manager.restore_shortcut()
        if self.shortcut_display.text() == t(SHORTCUT_RECORDING_KEY):
            sc = self.config.get('custom_shortcut', {}) if self.config else {}
            self.shortcut_display.setText(sc.get('value', ''))

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not self.form_page.isHidden():
            self.save()
            event.accept()
        elif event.key() == Qt.Key.Key_Escape:
            self._go_back()
            event.accept()
        else:
            super().keyPressEvent(event)


# Entity domains offered for each tile type (types not listed accept any entity)
_ENTITY_DOMAINS = {
    'alarm_control_panel': {'alarm_control_panel'},
    'automation': {'automation'},
    'switch': {'light', 'switch', 'input_boolean', 'button', 'input_button'},
    'widget': {'sensor', 'binary_sensor', 'number'},
    'input_number': {'input_number'},
    'climate': {'climate'},
    'curtain': {'cover'},
    'fan': {'fan'},
    'media_player': {'media_player'},
    'script': {'script'},
    'scene': {'scene'},
    'camera': {'camera', 'image'},
    'weather': {'weather'},
    'lock': {'lock'},
    'lawn_mower': {'lawn_mower'},
    'vacuum': {'vacuum'},
    'sun': {'sun'},
}

_TYPE_BY_DOMAIN = {domain: btn_type for btn_type, domains in _ENTITY_DOMAINS.items() for domain in domains}

# The 3D printer's entity fields: printer_<field>_combo widgets, printer_<field>_entity config keys
_PRINTER_FIELDS = ('state', 'progress', 'camera', 'nozzle', 'nozzle_target', 'bed', 'bed_target', 'pause', 'stop')


def _parse_script_value(text: str):
    """A script variable typed in the editor: int, else float, else the text itself."""
    for convert in (int, float):
        try:
            return convert(text)
        except ValueError:
            pass
    return text
