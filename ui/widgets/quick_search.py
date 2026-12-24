"""Quick search bar: find any Home Assistant entity and trigger it from the keyboard.

Opened over the grid by a configurable in-window shortcut; there is no button
for it. Enter triggers the selected entity and closes the bar, Shift+Enter
triggers it and keeps the bar open, Esc (or the shortcut again) closes it.
"""

from PyQt6.QtCore import QEvent, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPalette
from PyQt6.QtWidgets import (
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QStyle,
    QStyledItemDelegate,
    QVBoxLayout,
    QWidget,
)

from core.localization_manager import t
from core.quick_search import (
    CAMERA_DOMAIN,
    TYPE_BY_DOMAIN,
    click_config,
    entity_domain,
    entity_icon_name,
    entity_label,
    is_active,
    search_entities,
)
from ui.icons import get_icon, get_icon_for_type, get_mdi_font
from ui.styles import KIND_COLORS, SECONDARY_ON_DARK, SECONDARY_ON_LIGHT, rgba, scroll_bar_stylesheet
from ui.utils.key_events import event_matches_shortcut
from ui.widgets.dashboard_button_styles import state_tone
from ui.widgets.tile_text import climate_activity, state_word

_ENTITY_ROLE = Qt.ItemDataRole.UserRole
_STATE_ROLE = Qt.ItemDataRole.UserRole + 1
_ICON_ROLE = Qt.ItemDataRole.UserRole + 2  # (MDI glyph, tone)
_ICON_SIZE = 24
_ICON_SLOT = 28
# Rows narrower than this drop the icon to leave the name its room.
_ICON_MIN_ROW_WIDTH = 240
_ROW_HEIGHT = 34
_RADIUS = 12


# Their state is the time they were last used, not something to show.
_TIMESTAMP_STATE_DOMAINS = frozenset({'scene', 'button', 'input_button'})


def _state_text(entity_id: str, state: dict | None) -> str:
    value = (state or {}).get('state', '')
    if value in ('', 'unknown') or entity_domain(entity_id) in _TIMESTAMP_STATE_DOMAINS:
        return ''
    return state_word(value)


def _tone(entity_id: str, state: dict) -> str:
    """What a tile for this entity would say with its colour."""
    domain = entity_domain(entity_id)
    btn_type = TYPE_BY_DOMAIN.get(domain)
    if btn_type is None:
        return 'on' if is_active(state) else 'neutral'
    if domain == 'automation':
        return 'neutral'  # Enter runs it; "on" only means that it is allowed to run
    return state_tone(btn_type, climate_activity(state) if btn_type == 'climate' else state.get('state'))


def _glyph(entity: dict) -> str:
    """The entity's own icon, or else the one its tile would have."""
    if entity_domain(entity.get('entity_id', '')) == 'climate' and not (entity.get('attributes') or {}).get('icon'):
        return get_icon_for_type('climate', entity.get('state') or 'off')
    return get_icon(entity_icon_name(entity))


class _ResultDelegate(QStyledItemDelegate):
    """Entity icon and name on the left, its current state dimmed on the right."""

    def __init__(self, owner: 'QuickSearchBar'):
        super().__init__(owner)
        self._owner = owner
        self._icon_font = get_mdi_font(_ICON_SIZE)

    def sizeHint(self, option, index):
        return QSize(option.rect.width(), _ROW_HEIGHT)

    def paint(self, painter, option, index):
        fg, accent = self._owner.fg_color, self._owner.accent_color
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(option.rect).adjusted(2, 1, -2, -1)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        if selected:
            highlight = QColor(accent)
            highlight.setAlphaF(0.30)
            painter.setBrush(highlight)
        elif option.state & QStyle.StateFlag.State_MouseOver:
            hover = QColor(fg)
            hover.setAlphaF(0.07)
            painter.setBrush(hover)
        else:
            painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawRoundedRect(rect, 6, 6)

        def mirrored(part: QRectF) -> QRectF:
            """The same part of the row, counted from the right in a right-to-left language."""
            if option.direction == Qt.LayoutDirection.LeftToRight:
                return part
            return QRectF(rect.left() + rect.right() - part.right(), part.top(), part.width(), part.height())

        text_rect = rect.adjusted(12, 0, -12, 0)
        icon = index.data(_ICON_ROLE)
        if icon and rect.width() >= _ICON_MIN_ROW_WIDTH:
            icon_rect = QRectF(text_rect.left(), text_rect.top(), _ICON_SLOT - 6, text_rect.height())
            glyph, tone = icon
            self._paint_icon(painter, mirrored(icon_rect), glyph, fg if selected else self._owner.tone_color(tone))
            text_rect.adjust(_ICON_SLOT, 0, 0, 0)
        state = index.data(_STATE_ROLE) or ''
        state_width = painter.fontMetrics().horizontalAdvance(state) if state else 0
        painter.setPen(self._owner.secondary_color)
        painter.drawText(mirrored(text_rect), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, state)

        name_rect = text_rect.adjusted(0, 0, -(state_width + 12), 0)
        name = painter.fontMetrics().elidedText(
            index.data(Qt.ItemDataRole.DisplayRole) or '', Qt.TextElideMode.ElideRight, int(name_rect.width())
        )
        painter.setPen(fg)
        painter.drawText(mirrored(name_rect), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, name)
        painter.restore()

    def _paint_icon(self, painter, icon_rect: QRectF, glyph: str, color: QColor):
        painter.save()
        painter.setFont(self._icon_font)
        painter.setPen(color)
        painter.drawText(icon_rect, Qt.AlignmentFlag.AlignCenter, glyph)
        painter.restore()


class QuickSearchBar(QWidget):
    """Search field plus result list, drawn as a panel over the dashboard grid."""

    entity_triggered = pyqtSignal(dict)  # click config for Dashboard.button_clicked
    camera_requested = pyqtSignal(str, str)  # entity_id, title
    closed = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.hide()
        self._entities: list[dict] = []
        self._live_states: dict = {}
        self._shortcut = ''
        self.fg_color = QColor(255, 255, 255)
        self.secondary_color = QColor(SECONDARY_ON_DARK)
        self.accent_color = QColor('#0078d4')
        self._base_color = QColor('#2d2d2d')

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(4)

        self.input = QLineEdit(self)
        self.input.setPlaceholderText(t('quick_search.placeholder'))
        self.input.setClearButtonEnabled(False)
        self.input.textChanged.connect(lambda _text: self._refresh_results())
        self.input.installEventFilter(self)
        layout.addWidget(self.input)

        self.results = QListWidget(self)
        self.results.setItemDelegate(_ResultDelegate(self))
        self.results.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.results.setMouseTracking(True)
        self.results.setFrameShape(QListWidget.Shape.NoFrame)
        self.results.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.results.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.results.itemClicked.connect(lambda item: self._trigger(item, keep_open=False))
        layout.addWidget(self.results, 1)

    # ── Data ──

    def set_entities(self, entities: list[dict]):
        self._entities = list(entities or [])
        if self.isVisible():
            # A background refresh must not move the selection under the user's Enter key.
            self._refresh_results(keep_selection=True)

    def set_live_states(self, states: dict):
        """Newer per-entity states (the dashboard's own) take precedence over the snapshot."""
        self._live_states = states

    def set_shortcut(self, shortcut: str):
        self._shortcut = shortcut or ''

    # ── Appearance ──

    def apply_theme(self, base: QColor, accent: QColor):
        self._base_color = QColor(base)
        self.accent_color = QColor(accent)
        lum = 0.2126 * base.red() + 0.7152 * base.green() + 0.0722 * base.blue()
        self.fg_color = QColor(0, 0, 0) if lum > 140 else QColor(255, 255, 255)
        fg = self.fg_color
        self.secondary_color = QColor(SECONDARY_ON_LIGHT if lum > 140 else SECONDARY_ON_DARK)
        self.input.setStyleSheet(
            f"QLineEdit {{ background: {rgba(fg, 0.07)}; border: 1px solid {accent.name()}; "
            f"border-radius: 16px; padding: 6px 14px; min-height: 20px; max-height: 20px; color: {rgba(fg, 0.92)}; font-size: 14px; }}"
        )
        palette = self.input.palette()
        palette.setColor(QPalette.ColorRole.PlaceholderText, self.secondary_color)
        self.input.setPalette(palette)
        self.results.setStyleSheet(
            "QListWidget { background: transparent; border: none; outline: none; }"
            + scroll_bar_stylesheet({'text': fg})
        )
        self.update()

    def tone_color(self, tone: str) -> QColor:
        if tone == 'on':
            return self.accent_color
        kind = {'alert': 'error', 'heating': 'warning', 'cooling': 'info'}.get(tone)
        if kind is None:
            return self.secondary_color
        return QColor(KIND_COLORS[kind][1 if self.fg_color.lightnessF() < 0.5 else 0])

    # ── Open / close ──

    def open(self):
        self.input.clear()
        self._refresh_results()
        self.show()
        self.raise_()
        self.input.setFocus(Qt.FocusReason.ShortcutFocusReason)

    def close_bar(self):
        if not self.isVisible():
            return
        self.hide()
        self.closed.emit()

    # ── Results ──

    def _refresh_results(self, keep_selection: bool = False):
        """Rebuild the result list; keep_selection keeps the selected entity and scroll position."""
        selected_id = ''
        scroll = self.results.verticalScrollBar().value()
        if keep_selection:
            current = self.results.currentItem()
            entity = current.data(_ENTITY_ROLE) if current else None
            selected_id = entity.get('entity_id', '') if entity else ''
        self.results.clear()
        selected_row = None
        for entity in self._matches():
            entity_id = entity.get('entity_id', '')
            item = QListWidgetItem(entity_label(entity))
            item.setData(_ENTITY_ROLE, entity)
            current = self._live_states.get(entity_id) or entity
            item.setData(_STATE_ROLE, _state_text(entity_id, current))
            icon_source = {**entity, 'state': current.get('state')}
            item.setData(_ICON_ROLE, (_glyph(icon_source), _tone(entity_id, current)))
            item.setToolTip(entity_id)
            if selected_id and entity_id == selected_id:
                selected_row = self.results.count()
            self.results.addItem(item)
        if self.results.count():
            self.results.setCurrentRow(selected_row or 0)
            if selected_row is not None:
                self.results.verticalScrollBar().setValue(scroll)
                self.results.scrollToItem(self.results.currentItem(), QListWidget.ScrollHint.EnsureVisible)
        else:
            empty = QListWidgetItem(t('quick_search.no_results'))
            empty.setFlags(Qt.ItemFlag.NoItemFlags)
            self.results.addItem(empty)

    def _matches(self) -> list[dict]:
        return search_entities(self._entities, self.input.text())

    def _move_selection(self, step: int):
        count = self.results.count()
        if not count or not (self.results.item(0).flags() & Qt.ItemFlag.ItemIsSelectable):
            return
        row = (self.results.currentRow() + step) % count
        self.results.setCurrentRow(row)

    def _trigger(self, item, keep_open: bool):
        entity = item.data(_ENTITY_ROLE) if item else None
        if not entity:
            return
        entity_id = entity.get('entity_id', '')
        if entity_domain(entity_id) == CAMERA_DOMAIN:
            self.close_bar()
            self.camera_requested.emit(entity_id, entity_label(entity))
            return
        config = click_config(entity)
        if config is None:
            return
        if not keep_open:
            self.close_bar()
        self.entity_triggered.emit(config)

    # ── Keys ──

    def _handle_key(self, event) -> bool:
        key = event.key()
        if key == Qt.Key.Key_Escape or event_matches_shortcut(event, self._shortcut):
            self.close_bar()
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            keep_open = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            self._trigger(self.results.currentItem(), keep_open)
        elif key in (Qt.Key.Key_Down, Qt.Key.Key_Tab):
            self._move_selection(+1)
        elif key in (Qt.Key.Key_Up, Qt.Key.Key_Backtab):
            self._move_selection(-1)
        elif key == Qt.Key.Key_PageDown:
            self._move_selection(+5)
        elif key == Qt.Key.Key_PageUp:
            self._move_selection(-5)
        else:
            return False
        return True

    def eventFilter(self, obj, event):
        if obj is self.input:
            # The shortcut may be one QLineEdit binds itself (Ctrl+K deletes to
            # the end of the line), so claim it before the field's own handling.
            if event.type() == QEvent.Type.ShortcutOverride and event_matches_shortcut(event, self._shortcut):
                event.accept()
                return True
            if event.type() == QEvent.Type.KeyPress and self._handle_key(event):
                return True
        return super().eventFilter(obj, event)

    def keyPressEvent(self, event):
        if not self._handle_key(event):
            super().keyPressEvent(event)

    # ── Paint ──

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(rect, _RADIUS, _RADIUS)
        fill = QColor(self._base_color)
        # Opaque even under Glass UI: tiles showing through make the list unreadable.
        painter.fillPath(path, fill)
        border = QColor(self.fg_color)
        border.setAlphaF(0.12)
        painter.setPen(border)
        painter.drawPath(path)
