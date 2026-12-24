"""The first page when adding a tile: find the device, and Prism fills in the rest."""

from PyQt6.QtCore import Qt, pyqtSignal

from core.quick_search import search_entities
from ui.widgets.quick_search import _ENTITY_ROLE, QuickSearchBar


class EntityPicker(QuickSearchBar):
    """The quick search list, for choosing an entity instead of triggering it."""

    picked = pyqtSignal(dict)

    def __init__(self, accepts, placeholder: str, parent=None):
        super().__init__(parent)
        self._accepts = accepts
        self.input.setPlaceholderText(placeholder)
        self.input.setAccessibleName(placeholder)
        self.layout().setContentsMargins(0, 0, 0, 0)
        self.results.setMinimumHeight(340)
        self.results.setCursor(Qt.CursorShape.PointingHandCursor)

    def _matches(self) -> list[dict]:
        return search_entities(self._entities, self.input.text(), self._accepts)

    def _trigger(self, item, keep_open: bool):
        entity = item.data(_ENTITY_ROLE) if item else None
        if entity:
            self.picked.emit(entity)

    def close_bar(self):
        self.closed.emit()  # Esc: the editor decides what to show next

    def paintEvent(self, event):
        pass  # the editor's page is the background
