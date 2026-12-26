"""What the dashboard shows until Prism is connected: one button."""

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget

from core.ha_signin import DEFAULT_ADDRESS
from core.localization_manager import t


class ConnectScreen(QWidget):
    """Takes the grid's place. The address field appears only when Home Assistant isn't at the usual address."""

    connect_requested = pyqtSignal(str)  # the address to try
    cancelled = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._busy = False

        layout = QVBoxLayout(self)
        layout.addStretch()
        self.message = QLabel(t('connect.hint'))
        self.message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.message.setWordWrap(True)
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.address = QLineEdit(DEFAULT_ADDRESS)
        self.address.setAccessibleName(t('settings.ha.url_label'))
        self.address.returnPressed.connect(self._on_button)
        self.address.hide()
        self.button = QPushButton()
        self.button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.button.clicked.connect(self._on_button)
        for widget in (self.message, self.address, self.button):
            layout.addWidget(widget)
        layout.addStretch()
        self._set_busy(False)
        self._fit()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()

    def _fit(self):
        """A dashboard of one row has room for the button and either the text or the address."""
        small = self.height() < 130
        self.layout().setContentsMargins(20, 0 if small else 8, 20, 0 if small else 8)
        self.layout().setSpacing(4 if small else 10)
        self.message.setHidden(small and not self.address.isHidden())
        self.address.setToolTip(self.message.text())

    def _set_busy(self, busy: bool):
        self._busy = busy
        self.button.setText(t('button_editor.cancel_btn' if busy else 'connect.button'))
        self.address.setEnabled(not busy)

    def _on_button(self):
        if self._busy:
            self.cancelled.emit()
            return
        self._set_busy(True)
        self.message.setText(t('connect.looking'))
        self.connect_requested.emit(self.address.text())

    def show_waiting(self):
        """The browser is open; the rest happens there."""
        self.message.setText(t('connect.waiting'))

    def show_ready(self, reason: str = ''):
        """Ready to connect (again); reason says why the last try ended: a SignInError's, or none."""
        self._set_busy(False)
        self.message.setText(t(f'connect.{reason or "hint"}', address=self.address.text()))
        if reason == 'not_found':
            self.address.show()
            self.address.setFocus()
            self.address.selectAll()
        self._fit()

    def apply_theme(self, colors: dict):
        self.setStyleSheet(f"""
            QLabel {{ color: {colors['text']}; font-size: 13px; background: transparent; }}
            QLineEdit {{ background: {colors['base']}; color: {colors['text']}; border: 1px solid {colors['border']};
                border-radius: 8px; padding: 8px 12px; font-size: 13px; }}
            QLineEdit:focus {{ border-color: {colors['accent']}; }}
            QPushButton {{ background: {colors['accent']}; color: white; border: none; border-radius: 8px;
                padding: 10px 16px; font-size: 14px; font-weight: 600; }}
            QPushButton:hover, QPushButton:focus {{ border: 2px solid {colors['text']}; padding: 8px 14px; }}
        """)
