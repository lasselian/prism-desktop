"""
Prism - Home Assistant Tray Application
Main entry point and application controller.
"""

import sys
import os
import json
import time
from datetime import datetime, timedelta
import asyncio
import signal
from pathlib import Path
from typing import Optional
import logging
import requests

from core.utils import configure_ssl, keep_task

configure_ssl()

from services.local_ipc import send_local_command

# Force XWayland on Wayland sessions — Qt's QWidget.move() is silently ignored
# under native Wayland, causing the dashboard to appear centered instead of
# anchored to the system tray corner. The exception is Glass UI on a GNOME that
# can blur behind windows, which only works on native Wayland. Either one is the
# other's fallback, so a PC without a usable X server still starts. Assigned
# rather than defaulted: a restart inherits the previous choice. Must be set
# before QApplication is created.
if os.environ.get('XDG_SESSION_TYPE') == 'wayland' and os.environ.get('QT_QPA_PLATFORM') != 'offscreen':
    from ui.utils.wayland_blur import should_use_native_wayland

    os.environ['QT_QPA_PLATFORM'] = 'wayland;xcb' if should_use_native_wayland() else 'xcb;wayland'

# Configure Logging — stdout plus a rotating file next to config.json, so
# packaged builds (no console) still produce a log users can attach to issues.
_log_handlers = [logging.StreamHandler(sys.stdout)]
try:
    from logging.handlers import RotatingFileHandler
    from core.utils import get_config_path

    _log_handlers.append(
        RotatingFileHandler(
            get_config_path().parent / "prism.log",
            maxBytes=512 * 1024,
            backupCount=2,
            encoding="utf-8",
        )
    )
except OSError:
    pass  # config dir not writable — stdout only

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(name)s: %(message)s',
    handlers=_log_handlers,
)

logger = logging.getLogger(__name__)

TOGGLE_ARG = "--toggle"
ASSIST_ARG = "--assist"
WELCOME_ARG = "--welcome"

# Entity-reference keys a 3D-printer button can carry; used everywhere we
# subscribe to or fetch states for printer buttons.
PRINTER_ENTITY_KEYS = [
    'printer_state_entity',
    'printer_progress_entity',
    'printer_camera_entity',
    'printer_nozzle_entity',
    'printer_bed_entity',
    'printer_nozzle_target_entity',
    'printer_bed_target_entity',
    'printer_pause_entity',
    'printer_stop_entity',
    'entity_id',
]


def button_entity_ids(config: dict) -> list[str]:
    """Every HA entity a button shows: its entity, or all of a 3D printer's."""
    keys = PRINTER_ENTITY_KEYS if config.get('type') == '3d_printer' else ('entity_id',)
    return [config[key] for key in keys if config.get(key)]


def _friendly_name(state: Optional[dict]) -> str:
    """The stripped friendly_name of a HA state dict, or ''."""
    attributes = (state or {}).get('attributes')
    name = attributes.get('friendly_name') if isinstance(attributes, dict) else None
    return name.strip() if isinstance(name, str) else ''


# Domains whose entities sit at 'unknown' until they are first activated.
STATELESS_TRIGGER_DOMAINS = ('scene', 'button', 'input_button')
# These can be 'unknown' too and still be set: a dropdown before its first choice, a water heater without modes.
SETTABLE_WHILE_UNKNOWN = (*STATELESS_TRIGGER_DOMAINS, 'select', 'water_heater')

# After a remote sleep/hibernate: how long to wait for the PC to suspend before
# treating the command as inhibited, and the stall that counts as a resume.
_RESUME_WATCH = 120  # seconds
_RESUME_GAP = 10  # seconds

FORECAST_MAX_AGE = 15 * 60  # seconds
EVENTS_MAX_AGE = 15 * 60  # seconds
CALENDAR_DAYS = 14
HISTORY_MAX_AGE = 60 * 60  # seconds; Home Assistant adds a number every hour
# After a remote shutdown/restart: if Prism is still running this long after the
# command succeeded, something (an app with unsaved work, say) stopped it.
_SHUTDOWN_GRACE = 180  # seconds
# After a wake-up the network takes a while to come back: wait this long before
# each attempt to report the PC as logged in again.
_RESUME_RETRY_DELAYS = (3, 5, 10, 30, 60)  # seconds

if __name__ == '__main__' and TOGGLE_ARG in sys.argv[1:]:
    if send_local_command("toggle"):
        sys.exit(0)
    print("No running Prism Desktop instance found for --toggle")
    sys.exit(1)

if __name__ == '__main__' and ASSIST_ARG in sys.argv[1:]:
    if send_local_command("assist"):
        sys.exit(0)
    print("No running Prism Desktop instance found for --assist")
    sys.exit(1)

import qasync
from core import py315_compat

py315_compat.apply()  # before dbus_next is imported and before any socket I/O
from PyQt6.QtWidgets import QApplication, QSystemTrayIcon
from PyQt6.QtCore import QObject, pyqtSlot, QTimer, QRect, Qt
from PyQt6.QtGui import QGuiApplication, QPixmap

from core.config_manager import ConfigManager
from core.token_storage import clear_token
from core.quick_search import entity_label
from core.service_dispatcher import ServiceDispatcher
import ui
from ui import motion
from ui.theme_manager import ThemeManager, prefers_reduced_motion
from ui.utils.wayland_blur import is_gnome_glass_supported
from core.ha_client import HAClient
from core.ha_websocket import HAWebSocket
from core.ha_signin import SignInError, sign_in
from ui.dashboard import Dashboard, open_in_browser
from ui.grid_layout_engine import is_real_button, plan_move
from ui.widgets.dashboard_button import pip_camera_entity

from ui.tray_manager import TrayManager
from services.notifications import NotificationManager
from services.input_manager import CAN_RECORD, InputManager, ButtonShortcutManager
from services.assist_controller import AssistController
from services.camera_pip import (
    CAMERA_PIP_COMMANDS,
    CameraPipCommand,
    CameraPipManager,
    parse_camera_pip_command,
)
from services.local_ipc import LocalCommandServer
from services.mobile_app import (
    register_mobile_app,
    send_location_update,
    register_sensors,
    update_sensor_states,
    build_sensor_state_payload,
    get_system_metrics,
)
from services.system_sensors import FAST_SENSORS, collect as collect_system_sensors, enabled_sensor_ids
from services.power_control import (
    OFFLINE_ACTIONS,
    create_ha_power_switch,
    execute_power_action,
    is_action_allowed,
    parse_power_command,
)
from services.power_buttons import needs_sync as power_buttons_need_sync, sync_power_buttons
from services.location_manager import get_location
from services.session_watcher import create_session_watcher
from ui.icons import load_mdi_font, icon_signals
from services.update_checker import UpdateCheckerThread
from services.auto_updater import SHOW_ARG
from core.temperature_utils import normalize_temperature_unit
from core.build_info import APP_VERSION, get_display_version
from core.localization_manager import init_localization, is_rtl, t

DISPLAY_VERSION = get_display_version()


def _create_task_safe(coro):
    """Schedule an async task safely from synchronous Qt context.

    Defers asyncio.create_task() to the next event-loop iteration via
    QTimer.singleShot(0, ...) to avoid re-entrant qasync timer-callback
    assertions (affects distro-packaged qasync on Raspbian/Pi 5).
    """
    QTimer.singleShot(0, lambda: keep_task(asyncio.create_task(coro)))


class PrismDesktopApp(QObject):
    """Main application controller."""

    def __init__(self):
        super().__init__()

        # Configuration
        self.config_manager = ConfigManager()
        self.config = self.config_manager.config

        # Components
        self.theme_manager = ThemeManager()
        self.ha_client = HAClient()
        self.notification_manager = NotificationManager(ha_client=self.ha_client, config=self.config)
        self.input_manager = InputManager()
        self.assist_input_manager = InputManager()
        self.button_shortcut_manager = ButtonShortcutManager()
        self.local_command_server = LocalCommandServer(self)
        self.assist_controller = AssistController(
            get_websocket=lambda: self._ha_websocket,
            ha_client=self.ha_client,
            get_config=lambda: self.config,
        )
        self._assist_opened_dashboard = False  # dashboard was hidden before _open_assist showed it

        # UI Components
        self.dashboard: Optional[Dashboard] = None
        self.tray_manager: Optional[TrayManager] = None

        # WebSocket
        self._ha_websocket: Optional[HAWebSocket] = None
        self._ws_task: Optional[asyncio.Task] = None
        self._ws_connected = False
        self._offline_timer = self._make_offline_timer()
        self._leaving = False  # shutting down or asleep: logged-in must not be sent

        # Location reporting (Windows only)
        self._location_task: Optional[asyncio.Task] = None

        # System metrics reporting (CPU/RAM)
        self._metrics_task: Optional[asyncio.Task] = None

        # Camera image polling
        self._camera_task: Optional[asyncio.Task] = None

        # Lock to prevent TOCTOU race on pin_window toggle
        self._pin_lock = asyncio.Lock()

        # One Home Assistant power-button sync at a time, so none is created twice
        self._power_buttons_lock = asyncio.Lock()

        # Cache for entity list (for editor)
        self._available_entities: list[dict] = []

        # (page, row, col) of the tile the button editor is currently open for
        self._editor_target: Optional[tuple] = None

        # Service Dispatcher
        self.service_dispatcher = ServiceDispatcher(self.ha_client)

        # Camera refresh integration
        self._camera_refresh_interval = 1  # seconds

        # Media player album art cache (entity_id -> last entity_picture URL)
        self._media_art_cache = {}
        self._forecast_times = {}  # weather entity_id -> when its forecast was fetched
        self._event_times = {}  # calendar entity_id -> when its events were fetched
        self._history_times = {}  # sensor entity_id -> when its last 24 hours were fetched
        # Camera image cache (entity_id -> (timestamp, QPixmap))
        self._camera_cache = {}
        # image.* entity_picture path cache (change detection)
        self._image_pic_paths = {}

        # Floating camera windows that outlive the dashboard
        self.camera_pip = CameraPipManager(
            self.ha_client,
            get_config=lambda: self.config,
            save_config=self.save_config,
            cached_pixmap=lambda entity_id: (self._camera_cache.get(entity_id) or (None, None))[1],
        )

        # Initialize
        self.init_theme()
        self.init_ha_client()
        self.init_ui()
        self._watch_session()
        self.init_local_ipc()
        self._write_pid_file()
        self._setup_signal_handlers()

        # macOS: Request Accessibility permission before starting keyboard listeners.
        # AXIsProcessTrustedWithOptions with kAXTrustedCheckOptionPrompt=True shows
        # the system "allow Accessibility" dialog if the app is not yet trusted.
        # This is required for pynput to monitor global keyboard shortcuts.
        if sys.platform == "darwin":
            QTimer.singleShot(50, self._request_macos_accessibility)

        # Initialize shortcuts in background (after accessibility prompt)
        QTimer.singleShot(200, self.init_shortcuts)

        # Defer task execution to the event loop so it occurs after QApplication begins
        def start_background_tasks():
            self.start_websocket()
            self._camera_task = asyncio.create_task(self._camera_refresh_loop())

        QTimer.singleShot(0, start_background_tasks)

        # Helper for update / auto-update
        self._update_thread = None
        self._auto_update_thread = None
        self._just_updated_from: str | None = None
        self._temperature_unit_initialized = 'temperature_unit' in self.config.get('appearance', {})
        self._glass_ui_active = self.config.get('appearance', {}).get('glass_ui', False)

        # Show the dashboard on the first launch, then only if the user opted in
        if self.dashboard and self._should_show_on_startup():
            QTimer.singleShot(0, self._show_dashboard_near_tray)

        # Welcome walkthrough on first launch
        QTimer.singleShot(800, self._maybe_show_welcome)
        QTimer.singleShot(800, self._maybe_offer_new_design)

        # Refresh buttons once the MDI mapping finishes loading in the background
        icon_signals.mapping_loaded.connect(self._on_mdi_mapping_loaded)

        QTimer.singleShot(2000, self.check_for_updates)

    def _should_show_on_startup(self) -> bool:
        """Open the dashboard at launch on the first run (until the welcome is done) or when opted in."""
        if not self.config.get("welcome_shown", False) or WELCOME_ARG in sys.argv or SHOW_ARG in sys.argv:
            return True
        # Without a tray icon (stock GNOME) a hidden start leaves only the shortcut to open it.
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return True
        return bool(self.config.get("appearance", {}).get("show_on_startup", False))

    def _maybe_show_welcome(self):
        """Show the welcome walkthrough on first launch (or when --welcome is passed)."""
        if WELCOME_ARG not in sys.argv and (self.config.get("welcome_shown", False) or not self._has_connection()):
            return  # it follows once Prism is connected
        dash = self.dashboard
        if not dash:
            return
        from ui.notifications import notify_welcome

        # It is shown in the dashboard's notice drawer (waiting for the dashboard to open
        # if it is closed). Keep the dashboard up while it is read; opening Settings ends it.
        dash.set_ignore_focus_loss(True)
        dash.btn_settings.clicked.connect(self._end_welcome)
        notify_welcome(dash, self._on_welcome_done)

    def _maybe_offer_new_design(self):
        """Once, to those who had Prism before the new design; the walkthrough comes first."""
        if not (self.dashboard and ui.CLASSIC and self.config.get("welcome_shown", False)):
            return
        if 'design' in self.config.get('appearance', {}):
            return  # they have chosen
        from ui.notifications import notify_new_design

        notify_new_design(self.dashboard, self._try_new_design, self._keep_classic)

    def _keep_classic(self):
        # Also called when the restart notice replaces the offer: then the choice was made in Settings.
        self.config.setdefault('appearance', {}).setdefault('design', 'classic')
        self.save_config()

    def _try_new_design(self):
        from services.auto_updater import relaunch_app

        self.config.setdefault('appearance', {})['design'] = 'new'
        self.save_config()
        relaunch_app()

    # ── Connecting to Home Assistant ──

    def _has_connection(self) -> bool:
        ha_config = self.config.get('home_assistant', {})
        return bool(ha_config.get('url') and ha_config.get('token'))

    def _update_connect_screen(self):
        """One button until there is an address and a token; then the walkthrough, the first time."""
        connected = self._has_connection()
        was_shown = not self.dashboard.connect_screen.isHidden()
        self.dashboard.show_connect_screen(not connected, self.config.get('home_assistant', {}).get('url', ''))
        if connected and was_shown:
            self._cancel_sign_in()  # connected through Settings meanwhile
            self._maybe_show_welcome()

    def _start_sign_in(self, address: str):
        _create_task_safe(self._sign_in(address))

    def _cancel_sign_in(self):
        if self._sign_in_task:
            self._sign_in_task.cancel()
        self.dashboard.connect_screen.show_ready()

    async def _sign_in(self, address: str):
        """Sign in through the browser, then connect as if the address and token came from Settings."""
        dash = self.dashboard

        def open_page(url: str):
            dash.connect_screen.show_waiting()
            open_in_browser(url)

        self._sign_in_task = asyncio.current_task()
        # Stay open next to the browser: without a tray there may be no way to bring the dashboard back.
        dash.set_ignore_focus_loss(True)
        try:
            url, token = await sign_in(address, open_page)
        except Exception as e:
            logger.error(f"Sign-in failed: {e if isinstance(e, SignInError) else type(e).__name__}")
            dash.connect_screen.show_ready(e.reason if isinstance(e, SignInError) else 'failed')
            return
        finally:
            self._sign_in_task = None
            dash.set_ignore_focus_loss(False)
        self.config.setdefault('home_assistant', {}).update(url=url, token=token)
        if getattr(dash, 'settings_widget', None):
            dash.settings_widget.load_config()  # or its next Save would put the empty address and token back
        await self._process_settings_change(self.config)
        if dash.isVisible():
            dash.raise_()
            dash.activateWindow()
        else:
            self._show_dashboard_near_tray()

    def _end_welcome(self):
        from ui.notifications import dismiss_welcome

        dismiss_welcome(self.dashboard)

    def _on_welcome_done(self):
        self.config["welcome_shown"] = True
        self.save_config()
        if self.dashboard:
            self.dashboard.set_ignore_focus_loss(False)
            try:
                self.dashboard.btn_settings.clicked.disconnect(self._end_welcome)
            except (TypeError, RuntimeError):
                pass  # already disconnected

    def _pid_file_path(self) -> Path:
        from core.utils import get_config_path

        return get_config_path("prism.pid")

    def _write_pid_file(self):
        try:
            self._pid_file_path().write_text(str(os.getpid()))
        except OSError:
            pass

    def _remove_pid_file(self):
        try:
            self._pid_file_path().unlink(missing_ok=True)
        except OSError:
            pass

    def _setup_signal_handlers(self):
        if not hasattr(signal, 'SIGUSR1'):
            return

        def _handler(signum, frame):
            QTimer.singleShot(0, self._toggle_dashboard)

        signal.signal(signal.SIGUSR1, _handler)

    def _request_macos_accessibility(self):
        """Prompt macOS to grant Accessibility permission once per app version.

        Ad-hoc signed builds get a new code signature on every update, which
        invalidates the previous TCC Accessibility grant — shortcuts would then
        silently stop working. Prompting once per version covers that case while
        avoiding a dialog on every launch. When the grant survived the update,
        AXIsProcessTrustedWithOptions returns trusted without showing any dialog.
        """
        try:
            from ApplicationServices import AXIsProcessTrusted, AXIsProcessTrustedWithOptions
            import CoreFoundation

            # Already prompted for this version: silent check only
            prompted_version = self.config.get('macos_accessibility_prompted_version')
            if prompted_version == APP_VERSION:
                if AXIsProcessTrusted():
                    logger.info("macOS Accessibility: Silent check, permission granted.")
                else:
                    logger.info("macOS Accessibility: Silent check, permission not granted.")
                return

            # First launch of this version: prompt if not (or no longer) trusted
            options = {CoreFoundation.CFSTR("AXTrustedCheckOptionPrompt"): True}
            trusted = AXIsProcessTrustedWithOptions(options)
            self.config['macos_accessibility_prompted_version'] = APP_VERSION
            self.save_config()

            if trusted:
                logger.info("macOS Accessibility: Already trusted.")
            else:
                logger.info("macOS Accessibility: First-time prompt shown to user.")
        except Exception as e:
            logger.warning(f"macOS Accessibility: Could not check/request permission: {e}")

    def init_shortcuts(self):
        """Initialize global shortcuts."""
        self._update_global_shortcuts(self.config.get('shortcut', {'type': 'keyboard', 'value': '<ctrl>+<alt>+h'}))
        self.input_manager.triggered.connect(self._toggle_dashboard)
        self.input_manager.assist_triggered.connect(self._open_assist)
        self.assist_input_manager.triggered.connect(self._open_assist)

        # Pause button shortcuts while either shortcut is being (re)recorded
        self.input_manager.recording_started.connect(lambda: self.button_shortcut_manager.set_paused(True))
        self.input_manager.recording_stopped.connect(lambda: self.button_shortcut_manager.set_paused(False))
        self.assist_input_manager.recording_started.connect(lambda: self.button_shortcut_manager.set_paused(True))
        self.assist_input_manager.recording_stopped.connect(lambda: self.button_shortcut_manager.set_paused(False))

        self.button_shortcut_manager.shortcut_triggered.connect(self._on_button_shortcut_triggered)
        self._update_button_shortcuts()

    def _update_global_shortcuts(self, shortcut: dict):
        """Start listening for the shortcuts that open Prism and Assist."""
        assist_enabled = self.config.get('assist', {}).get('enabled', False)
        assist_shortcut = self.config.get('assist_shortcut', {}) if assist_enabled else None
        self.input_manager.assist_shortcut = assist_shortcut
        self.input_manager.update_shortcut(shortcut)
        shared = self.input_manager.registers_assist()
        self.assist_input_manager.update_shortcut({} if shared else assist_shortcut or {})

    def init_local_ipc(self):
        """Listen for local CLI commands such as --toggle."""
        if self.local_command_server.start():
            self.local_command_server.command_received.connect(self._handle_local_command)
        else:
            logging.warning("Failed to start local Prism command server")

    def _tray_geometry(self) -> QRect:
        """Return the tray icon geometry when available."""
        if self.tray_manager:
            return self.tray_manager.geometry()
        return QRect()

    def _show_dashboard_near_tray(self):
        """Show the dashboard using tray geometry when Qt provides it."""
        if self.dashboard:
            self.dashboard.show_near_tray(self._tray_geometry())

    @pyqtSlot(str)
    def _handle_local_command(self, command: str):
        """Handle a local CLI command sent to the running instance."""
        if command == "toggle":
            self._toggle_dashboard()
        elif command == "assist":
            self._open_assist()

    def save_config(self):
        """Save configuration to file via ConfigManager."""
        self.config_manager.save_config()

    def _update_button_shortcuts(self):
        """Sync ButtonShortcutManager with current button configs."""
        buttons = self.config.get('buttons', [])
        self.button_shortcut_manager.update_shortcuts(buttons)

    def _close_orphaned_pips(self):
        """Close the camera PiP windows whose camera no tile uses any more.

        Call it once the final tile list is in self.config. A PiP is meant to
        outlive the dashboard, so only the tiles decide, not whether it is open.
        PiPs opened by Home Assistant or quick search are left alone: they
        aren't tied to a tile.
        The window position stays in the config for when the tile comes back.
        """
        wanted = {pip_camera_entity(cfg) for cfg in self.config.get('buttons', [])}
        for entity_id in self.camera_pip.open_entities():
            if entity_id not in wanted and not self.camera_pip.is_remote(entity_id):
                self.camera_pip.close(entity_id)

    def _on_button_shortcut_triggered(self, config: dict):
        """Fire the button action for a globally triggered button shortcut."""
        self.on_button_clicked(config)

    def init_theme(self):
        """Initialize theming."""
        theme = self.config.get('appearance', {}).get('theme', 'system')
        self.theme_manager.set_theme(theme)

    def init_ha_client(self):
        """Initialize Home Assistant client."""
        ha_config = self.config.get('home_assistant', {})
        self.ha_client.configure(
            url=ha_config.get('url', ''),
            token=ha_config.get('token', ''),
            fallback_url=ha_config.get('fallback_url', ''),
        )

    def _ha_url(self) -> str:
        """The Home Assistant URL in use right now: the primary one or the fallback."""
        return self.ha_client.url or self.config.get('home_assistant', {}).get('url', '')

    def init_ui(self):
        """Initialize UI components."""
        rows = self.config.get('appearance', {}).get('rows', 4)
        cols = self.config.get('appearance', {}).get('cols', 6)
        self.dashboard = Dashboard(
            config=self.config,
            theme_manager=self.theme_manager,
            input_manager=self.input_manager if CAN_RECORD else None,
            version=DISPLAY_VERSION,
            rows=rows,
            cols=cols,
        )
        self.dashboard.set_buttons(self.config.get('buttons', []), self.config.get('appearance', {}))
        self.dashboard.ha_url_provider = self._ha_url
        # Messages that can't wait for the dashboard to open go out as OS notifications.
        self.dashboard.notice_center.system_notify = self.notification_manager.show_app_notification

        # Connect signals
        self._sign_in_task = None
        self.dashboard.connect_screen.connect_requested.connect(self._start_sign_in)
        self.dashboard.connect_screen.cancelled.connect(self._cancel_sign_in)
        self._update_connect_screen()
        self.dashboard.button_clicked.connect(self.on_button_clicked)
        self.dashboard.add_button_clicked.connect(self.on_edit_button_requested)
        self.dashboard.quick_search_opened.connect(self._on_quick_search_opened)
        self.dashboard.edit_button_requested.connect(self.on_edit_button_requested)
        self.dashboard.duplicate_button_requested.connect(self.on_duplicate_button_requested)
        self.dashboard.clear_button_requested.connect(self.on_clear_button_requested)
        self.dashboard.buttons_reordered.connect(self.on_buttons_reordered)

        self.dashboard.settings_saved.connect(self._on_embedded_settings_saved)
        self.dashboard.rows_changed.connect(self.fetch_initial_states)
        self.dashboard.cols_changed.connect(self.fetch_initial_states)
        self.dashboard.edit_button_saved.connect(self.on_edit_button_saved)
        self.dashboard.save_config_requested.connect(self.save_config)
        self.dashboard.volume_scroll_requested.connect(self.on_volume_scroll)
        self.dashboard.media_command_requested.connect(self.on_media_command)
        self.dashboard.weather_forecast_requested.connect(self.on_weather_forecast_requested)
        if not ui.CLASSIC:
            self.dashboard.calendar_events_requested.connect(self.on_calendar_events_requested)
        self.dashboard.move_to_page_requested.connect(self.on_move_to_page_requested)
        self.dashboard.camera_pip_requested.connect(self.camera_pip.open)
        # Quick search can open any camera, so its windows aren't tied to a tile.
        self.dashboard.detached_camera_pip_requested.connect(
            lambda entity_id, title: self.camera_pip.open(entity_id, title, remote=True)
        )

        # Without a manager the record buttons switch themselves off again.
        recorders = (self.input_manager, self.assist_input_manager) if CAN_RECORD else (None, None)
        self.dashboard._init_settings_widget(self.config, *recorders)
        sw = self.dashboard.settings_widget
        sw.shortcut_deleted.connect(self._update_button_shortcuts)
        sw.shortcut_deleted.connect(self.save_config)
        sw.create_power_switch_requested.connect(self._on_create_power_switch_requested)

        self._init_assist()
        self._apply_assist_visibility()

        self.tray_manager = TrayManager(
            on_left_click=self._toggle_dashboard, on_quit=self._quit, theme=self.theme_manager.get_effective_theme()
        )
        self.tray_manager.start()
        self.tray_manager.signals.show_clicked.connect(self._show_dashboard)
        self.tray_manager.signals.reset_position_clicked.connect(self.dashboard.reset_window_position)
        self.tray_manager.set_reset_position_visible(self.dashboard.window_move_available())

        self.theme_manager.theme_changed.connect(self.tray_manager.set_theme)

    def _init_assist(self):
        """Wire the Assist popup (footer button + hotkey) to AssistController."""
        overlay = self.dashboard.assist_overlay
        controller = self.assist_controller
        overlay.text_submitted.connect(controller.submit_text)
        overlay.voice_start_requested.connect(controller.start_voice)
        overlay.voice_stop_requested.connect(controller.stop_voice)
        overlay.cancel_requested.connect(self._on_assist_cancel_requested)
        overlay.stop_speaking_requested.connect(controller.stop_speaking)
        overlay.new_chat_requested.connect(self._on_assist_new_chat)
        overlay.finished.connect(self._on_assist_overlay_closed)

        controller.listening_started.connect(self._on_assist_listening_started)
        controller.listening_stopped.connect(self._on_assist_listening_stopped)
        controller.processing.connect(self._on_assist_processing)
        controller.heard.connect(self._on_assist_heard)
        controller.thinking.connect(self._on_assist_thinking)
        controller.reply_partial.connect(self._on_assist_reply_partial)
        controller.reply_ready.connect(self._on_assist_reply)
        controller.notice.connect(self._on_assist_notice)
        controller.error.connect(self._on_assist_error)
        controller.busy_changed.connect(self._on_assist_busy_changed)
        controller.speaking_changed.connect(self._on_assist_speaking_changed)
        controller.input_level.connect(overlay.set_input_level)

    def _apply_assist_visibility(self):
        """Sync the dashboard with the current assist.enabled/show_in_footer config."""
        if not self.dashboard:
            return
        assist_cfg = self.config.get('assist', {})
        enabled = assist_cfg.get('enabled', False)
        self.dashboard.set_assist_enabled(enabled)
        self.dashboard.set_assist_visible_in_footer(enabled and assist_cfg.get('show_in_footer', True))

    @pyqtSlot()
    def _open_assist(self):
        """Global-hotkey/--assist entry point. Toggles closed if Assist is
        already open; otherwise shows just the Assist popup — no dashboard
        grid entrance animation — bringing the dashboard up quietly if it
        was hidden."""
        if not self.dashboard:
            return
        if not self.config.get('assist', {}).get('enabled', False):
            return
        if self.dashboard.assist_overlay.isVisible():
            self.dashboard.assist_overlay.request_close()
            return
        if not self.dashboard.isVisible():
            self.dashboard.apply_camera_cache(self._camera_cache)
            self.dashboard.show_for_assist(self._tray_geometry())
            self._assist_opened_dashboard = True
            self.dashboard.open_assist_overlay(instant=True)
        else:
            self.dashboard.open_assist_overlay()

        if self.config.get('assist', {}).get('auto_listen', False):
            self.assist_controller.start_voice()

    def _on_assist_listening_started(self):
        if self.dashboard:
            self.dashboard.assist_overlay.set_listening(True)
            self.dashboard.assist_overlay.set_status(t("assist.status.listening"))

    def _on_assist_listening_stopped(self):
        if self.dashboard:
            overlay = self.dashboard.assist_overlay
            overlay.set_listening(False)
            if not self.assist_controller.busy:
                overlay.set_status("")

    def _on_assist_processing(self):
        if self.dashboard:
            self.dashboard.assist_overlay.set_status(t("assist.status.processing"))
            self.dashboard.assist_overlay.show_typing(True)

    def _on_assist_heard(self, text: str):
        if self.dashboard:
            self.dashboard.assist_overlay.add_user_message(text)

    def _on_assist_thinking(self):
        if self.dashboard:
            self.dashboard.assist_overlay.set_status(t("assist.status.thinking"))
            self.dashboard.assist_overlay.show_typing(True)

    def _on_assist_reply_partial(self, text: str):
        if self.dashboard:
            self.dashboard.assist_overlay.update_partial_reply(text)

    def _on_assist_reply(self, text: str, is_error: bool = False):
        if self.dashboard:
            self.dashboard.assist_overlay.add_assistant_message(text, is_error)

    def _on_assist_notice(self, message: str):
        if self.dashboard:
            self.dashboard.assist_overlay.show_typing(False)
            self.dashboard.assist_overlay.set_status(message)

    def _on_assist_error(self, message: str):
        if self.dashboard:
            self.dashboard.assist_overlay.add_error_message(message)

    def _on_assist_busy_changed(self, busy: bool):
        if self.dashboard:
            overlay = self.dashboard.assist_overlay
            overlay.set_busy(busy)
            if not busy and overlay.status_label.text() in (
                t("assist.status.processing"),
                t("assist.status.thinking"),
            ):
                overlay.set_status("")

    def _on_assist_speaking_changed(self, speaking: bool):
        if self.dashboard:
            self.dashboard.assist_overlay.set_speaking(speaking)

    def _on_assist_cancel_requested(self):
        self.assist_controller.cancel()
        if self.dashboard:
            self.dashboard.assist_overlay.set_status(t("assist.status.stopped"))

    def _on_assist_new_chat(self):
        self.assist_controller.cancel()
        self.assist_controller.reset_conversation()

    def _on_assist_overlay_closed(self):
        self.assist_controller.cancel()
        self.assist_controller.reset_conversation()
        if self.dashboard:
            if self._assist_opened_dashboard:
                self.dashboard.hide_instant()
            self.dashboard.restore_grid_size()
        self._assist_opened_dashboard = False

    def start_websocket(self):
        """Start a new WebSocket connection."""
        ha_config = self.config.get('home_assistant', {})
        if not ha_config.get('url') or not ha_config.get('token'):
            return

        # Create fresh WebSocket client
        self._ha_websocket = HAWebSocket(
            url=ha_config.get('url', ''),
            token=ha_config.get('token', ''),
            fallback_url=ha_config.get('fallback_url', ''),
        )

        # Subscribe to configured entities
        for btn in self.config.get('buttons', []):
            for entity_id in button_entity_ids(btn):
                self._ha_websocket.subscribe_entity(entity_id)

        self._ha_websocket.state_changed.connect(self.on_state_changed)
        self._ha_websocket.notification_received.connect(self.on_notification)
        self._ha_websocket.command_received.connect(self.on_command_received)
        self._ha_websocket.connected.connect(self.on_ws_connected)
        self._ha_websocket.disconnected.connect(self.on_ws_disconnected)
        self._ha_websocket.error.connect(self.on_ws_error)

        # Apply any saved webhook_id so it subscribes to push_notification_channel on connect
        saved_webhook_id = self.config.get('mobile_app', {}).get('webhook_id', '')
        if saved_webhook_id:
            self._ha_websocket.set_webhook_id(saved_webhook_id)

        # Keep WS isolated in thread for now
        self._ws_connected = False
        self._ws_task = asyncio.create_task(self._ha_websocket.run_reconnect_loop())

    def stop_websocket(self, on_finished=None):
        """Stop the WebSocket connection."""
        # Detach immediately so start_websocket() can be called right away;
        # the old client is finalized once its task has actually unwound.
        ws = self._ha_websocket
        task = self._ws_task
        self._ha_websocket = None
        self._ws_task = None
        self._ws_connected = False

        if ws:
            try:
                ws.state_changed.disconnect()
                ws.notification_received.disconnect()
                ws.command_received.disconnect()
                ws.connected.disconnect()
                ws.disconnected.disconnect()
                ws.error.disconnect()
            except (TypeError, RuntimeError):
                pass
            ws.request_stop()

        def finalize(_task=None):
            if ws:
                ws.deleteLater()
            if on_finished:
                on_finished()

        if task and not task.done():
            task.add_done_callback(finalize)
            task.cancel()
        else:
            finalize()

    def stop_all_threads(self):
        """Stop all background threads."""
        self._stop_location_loop()
        self._stop_metrics_loop()
        if self._camera_task and not self._camera_task.done():
            self._camera_task.cancel()
        self._camera_task = None
        self.stop_websocket()

        if self.tray_manager:
            self.tray_manager.stop()

        # Async cleanup
        if self.ha_client:
            _create_task_safe(self.ha_client.close())

    async def _camera_refresh_loop(self):
        """Background task to refresh camera images."""
        while True:
            try:
                if self.dashboard and self.dashboard.isVisible():
                    entity_ids = self._visible_camera_entities()
                    if entity_ids:
                        await asyncio.gather(*(self._fetch_camera_image(eid) for eid in entity_ids))
                await asyncio.sleep(self._camera_refresh_interval)
            except Exception:
                logger.exception("Camera loop error")
                await asyncio.sleep(10)

    def _visible_camera_entities(self) -> list[str]:
        """Cameras shown on visible tiles (image.* entities refresh via on_state_changed instead)."""
        entity_ids = []
        for btn in self.dashboard.buttons:
            entity_id = self._camera_to_poll(btn) if btn.isVisible() else None
            if entity_id:
                entity_ids.append(entity_id)
        return entity_ids

    def _camera_to_poll(self, btn) -> str | None:
        btn_type = btn.config.get('type')
        if btn_type == 'camera':
            entity_id = btn.config.get('entity_id')
        elif btn_type == '3d_printer':
            entity_id = btn.config.get('printer_camera_entity')
            # A printer's feed is only pulled while it can be seen: on a 2x2+
            # tile, or in this printer's open overlay.
            if not (btn.span_x >= 2 and btn.span_y >= 2) and not self._printer_overlay_shows(entity_id):
                return None
        else:
            return None
        return entity_id if entity_id and entity_id.startswith('camera.') else None

    def _printer_overlay_shows(self, camera_entity_id) -> bool:
        om = self.dashboard.overlay_manager
        return bool(
            om is not None
            and om.printer_overlay.isVisible()
            and om._active_printer_config
            and om._active_printer_config.get('printer_camera_entity') == camera_entity_id
        )

    @staticmethod
    def _put_cache(cache: dict, key, value, max_size: int = 20) -> None:
        """Insert into a bounded dict, evicting the oldest entry when full."""
        cache[key] = value
        while len(cache) > max_size:
            cache.pop(next(iter(cache)))

    async def _fetch_camera_image(self, entity_id: str):
        """Fetch and update single camera image with caching."""
        # Check cache validity (immediate feedback)
        if entity_id in self._camera_cache:
            _, pixmap = self._camera_cache[entity_id]
            if self.dashboard:
                self.dashboard.update_camera_image(entity_id, pixmap)

        # Fetch fresh data
        data = await self.ha_client.get_camera_image(entity_id)
        if data:
            pixmap = QPixmap()
            if pixmap.loadFromData(data):
                self._put_cache(self._camera_cache, entity_id, (time.time(), pixmap))
                if self.dashboard:
                    self.dashboard.update_camera_image(entity_id, pixmap)

    async def _fetch_image_entity(self, entity_id: str, state: dict):
        """Fetch and update an image.* domain entity's snapshot via entity_picture."""
        pic_path = state.get('attributes', {}).get('entity_picture')
        if not pic_path:
            return

        if self._image_pic_paths.get(entity_id) == pic_path and entity_id in self._camera_cache:
            _, pixmap = self._camera_cache[entity_id]
            if self.dashboard:
                self.dashboard.update_camera_image(entity_id, pixmap)
            return

        data = await self.ha_client.get_entity_image(entity_id, state)
        if data:
            pixmap = QPixmap()
            if pixmap.loadFromData(data):
                self._image_pic_paths[entity_id] = pic_path
                self._put_cache(self._camera_cache, entity_id, (time.time(), pixmap))
                if self.dashboard:
                    self.dashboard.update_camera_image(entity_id, pixmap)

    @pyqtSlot()
    def _toggle_dashboard(self):
        if self.dashboard:
            if not self.dashboard.isVisible():
                # Apply cached images immediately before showing to prevent black flash
                self.dashboard.apply_camera_cache(self._camera_cache)
            self._assist_opened_dashboard = False
            self.dashboard.toggle(self._tray_geometry())

    @pyqtSlot()
    def _show_dashboard(self):
        """The tray menu's "Show": unlike a click on the icon, it never closes an open window."""
        if self.dashboard and self.dashboard.is_open():
            self.dashboard.bring_to_front()
        else:
            self._toggle_dashboard()

    @pyqtSlot()
    def _quit(self):
        """Quit the application."""
        self._push_sensor_state_sync(False)
        # Before stop_all_threads closes the HA session the streams read from.
        self.camera_pip.close_all()
        self.stop_all_threads()
        if self.local_command_server:
            self.local_command_server.close()
        self._remove_pid_file()
        QApplication.instance().quit()

    def _push_sensor_state_sync(self, value: bool):
        """Synchronous logged_in sensor push for use at shutdown (event loop may be closing)."""
        mobile_cfg = self.config.get('mobile_app', {})
        if not mobile_cfg.get('send_logged_in', True):
            return
        webhook_id = mobile_cfg.get('webhook_id', '')
        ha_url = self._ha_url()
        if not (webhook_id and ha_url):
            return
        states = {"logged_in": "logged-in" if value else "logged-out"}
        url = ha_url.rstrip('/') + f'/api/webhook/{webhook_id}'
        payload = {"type": "update_sensor_states", "data": build_sensor_state_payload(states)}
        try:
            requests.post(url, json=payload, timeout=3)
        except (requests.RequestException, OSError, ValueError) as e:
            # Type only: the message quotes the URL, which holds the secret webhook ID.
            logger.debug(f"[Main] logged_in sensor push at shutdown failed: {type(e).__name__}")

    def _watch_session(self):
        """Report logged out when the PC shuts down or sleeps, and logged in on wake-up."""
        self._resume_task = None
        self._session_watcher = create_session_watcher(self._on_pc_leaving, self._on_pc_resumed)

    def _on_pc_leaving(self):
        """The PC is about to shut down or sleep."""
        self._leaving = True
        if self._resume_task:
            self._resume_task.cancel()
        # The system waits for this push, so don't try when Home Assistant is out of reach.
        if self._ws_connected:
            self._push_sensor_state_sync(False)

    def _on_pc_resumed(self):
        self._leaving = False

        def start():
            if self._resume_task:
                self._resume_task.cancel()
            self._resume_task = asyncio.create_task(self._report_resumed())

        QTimer.singleShot(0, start)  # deferred for qasync, as in _create_task_safe

    async def _report_resumed(self):
        # A short sleep may leave the WebSocket up, and then nothing else
        # would report the PC as back.
        for delay in _RESUME_RETRY_DELAYS:
            await asyncio.sleep(delay)
            if await self._push_sensor_state(True):
                return

    @pyqtSlot(dict)
    def on_settings_saved(self, new_config: dict):
        """Handle settings saved. Re-initialize if necessary."""
        # Use asyncio task to handle re-init which might involve network operations
        _create_task_safe(self._process_settings_change(new_config))

    async def _process_settings_change(self, new_config):
        logger.info("Settings saved, reinitializing...")

        new_ha_config = new_config.get('home_assistant', {})
        new_url = new_ha_config.get('url', '').rstrip('/')
        new_fallback_url = new_ha_config.get('fallback_url', '').rstrip('/')
        new_token = new_ha_config.get('token', '')
        # Compare what was configured: ha_client.url may currently be the fallback.
        old_urls = (self.ha_client.primary_url, self.ha_client.fallback_url)
        token_changed = self.ha_client.token != new_token
        ha_changed = token_changed or old_urls != (new_url, new_fallback_url)
        # A long-lived token only works on the Home Assistant that issued it, so an
        # unchanged token means the same instance even at a new address (an IP
        # replaced by a hostname, say). Registering again there would leave a
        # duplicate device whose notify service and sensors shadow the live ones.
        same_instance = not token_changed
        if self.ha_client.token and not new_token:
            # The user emptied the token field. save_config() never writes an empty
            # token, so without this the old one would come back on the next start.
            clear_token()

        glass_was_active = self._glass_ui_active
        glass_ui_enabled = self._adopt_config(new_config)
        # Before a restart of the HA connections, so no stream is restarted just to be closed.
        self._close_orphaned_pips()
        self._apply_layout_settings()
        self._apply_shortcut_settings()
        self._notify_glass_ui_change(glass_was_active, glass_ui_enabled)
        design = self.config.get('appearance', {}).get('design')
        if self.dashboard and design and (design == 'classic') != ui.CLASSIC:
            from ui.notifications import notify_design_restart

            notify_design_restart(self.dashboard)

        if ha_changed:
            await self._restart_ha_connections(keep_registration=same_instance)
            return
        # HA config unchanged, but if the WebSocket isn't live, treat Save as
        # "reconnect" — a stuck or dead connection otherwise has no user-facing
        # recovery short of changing the token or restarting the app (issue #57).
        if new_url and new_token and not self._ws_connected:
            logger.info("HA config unchanged but WebSocket is not connected, forcing reconnect...")
            self.stop_websocket()
            self.start_websocket()
        self.theme_manager.set_theme(self.config.get('appearance', {}).get('theme', 'system'))
        await self._sync_mobile_app_features()
        await self._sync_power_buttons()

    def _adopt_config(self, new_config: dict) -> bool:
        """Make new_config the live config and save it; True if Glass UI was just switched on."""
        new_glass_ui = new_config.get('appearance', {}).get('glass_ui', False)
        glass_ui_enabled = not self._glass_ui_active and new_glass_ui
        self._glass_ui_active = new_glass_ui
        self.config_manager.config = new_config
        self.config = self.config_manager.config
        self._temperature_unit_initialized = 'temperature_unit' in self.config.get('appearance', {})
        self.save_config()
        if self.dashboard:
            self._update_connect_screen()
        return glass_ui_enabled

    def _notify_glass_ui_change(self, was_active: bool, just_enabled: bool):
        """Tell the user what a Glass UI change still needs, or that it is experimental."""
        if not self.dashboard:
            return
        from ui.notifications import notify_glass_ui_restart, notify_glass_ui_warning

        if is_gnome_glass_supported():
            # GNOME blurs native Wayland windows only, and Qt picks its platform at startup.
            running_wayland = QGuiApplication.platformName().startswith('wayland')
            if self._glass_ui_active and not running_wayland:
                notify_glass_ui_restart(self.dashboard, enabling=True)
                return
            if not self._glass_ui_active and running_wayland and was_active:
                notify_glass_ui_restart(self.dashboard, enabling=False)
                return
        if just_enabled:
            notify_glass_ui_warning(self.dashboard)

    def _apply_layout_settings(self):
        if not self.dashboard:
            return
        appearance = self.config.get('appearance', {})
        # A new config has no size yet: keep the one on screen
        self.dashboard.set_rows(appearance.get('rows', self.dashboard.rows))
        self.dashboard.set_cols(appearance.get('cols', self.dashboard.cols))
        self.dashboard.set_buttons(self.config.get('buttons', []), appearance)
        # Re-apply camera images after rebuild
        self.dashboard.apply_camera_cache(self._camera_cache)
        if self.tray_manager:
            self.tray_manager.set_reset_position_visible(self.dashboard.window_move_available())
        if self.dashboard.isVisible():
            self.dashboard.refresh_tray_anchor(move_now=True, tray_geometry=self._tray_geometry())

    def _apply_shortcut_settings(self):
        self._update_global_shortcuts(self.config.get('shortcut', {}))
        self._apply_assist_visibility()
        self._update_button_shortcuts()

    async def _restart_ha_connections(self, keep_registration: bool = False):
        logger.info("HA config changed, restarting connections...")
        if not keep_registration:
            # Clear mobile_app registration and HA-specific switch entry so we re-register with the new HA instance
            self.config.setdefault("mobile_app", {}).pop("webhook_id", None)
            self.config.setdefault("power_control", {}).pop("switch_entry_id", None)
            # The power buttons belong to the old instance
            self.config["power_control"].pop("button_entry_ids", None)
            self.config["power_control"].pop("button_actions", None)
        self._stop_location_loop()
        self._stop_metrics_loop()
        self.stop_websocket()
        await self.ha_client.close()

        self.init_ha_client()
        self.camera_pip.reconnect_all()
        self.start_websocket()
        self.fetch_initial_states()

    async def _sync_mobile_app_features(self):
        """Start or stop the location and sensor loops to match the settings."""
        if self.config.get('mobile_app', {}).get('location_enabled', False):
            self._start_location_loop()
        else:
            self._stop_location_loop()
        # The metrics loop exits at once without a webhook_id, so starting it is always safe.
        if self._metrics_wanted():
            self._start_metrics_loop()
        else:
            self._stop_metrics_loop()
        # Refresh logged_in sensor in case the toggle was just re-enabled
        # (no-op when disabled — _push_sensor_state checks the setting)
        await self._push_sensor_state(True)

    @pyqtSlot(dict)
    def _on_embedded_settings_saved(self, new_config: dict):
        # Redirect to main handler
        self.on_settings_saved(new_config)

    @pyqtSlot(int)
    def on_edit_button_requested(self, slot: int):
        """Open the button editor immediately and refresh entities in the background."""
        # Open editor immediately with cached entities (0ms delay)
        self._open_button_editor(slot)

        # Asynchronously fetch / refresh entities in background without blocking UI
        _create_task_safe(self._async_refresh_entities(slot))

    async def _prefetch_entities(self):
        """Prefetch entities in background so tile editor opens with full entity list."""
        try:
            entities = await self.ha_client.get_entities()
            if entities:
                self._set_available_entities(entities)
                logger.info(f"[Main] Prefetched {len(entities)} entities from Home Assistant.")
        except Exception as e:
            logger.warning(f"[Main] Failed to prefetch entities: {e}")

    async def _async_refresh_entities(self, slot: int):
        """Fetch fresh entities and update the active editor if open."""
        try:
            entities = await self.ha_client.get_entities()
            if entities:
                self._set_available_entities(entities)
                if self.dashboard:
                    self.dashboard.update_edit_entities(entities)
        except Exception as e:
            logger.warning(f"[Main] Failed to refresh entities for slot {slot}: {e}")

    def _set_available_entities(self, entities: list):
        self._available_entities = entities
        if self.dashboard:
            self.dashboard.set_quick_search_entities(entities)

    def _on_quick_search_opened(self):
        # Show the cached list at once, then swap in a fresh one.
        self.dashboard.set_quick_search_entities(self._available_entities)
        _create_task_safe(self._refresh_quick_search_entities())

    async def _refresh_quick_search_entities(self):
        try:
            entities = await self.ha_client.get_entities()
        except Exception as e:
            logger.warning(f"[Main] Failed to refresh entities for quick search: {e}")
            return
        if entities:
            self._set_available_entities(entities)

    def _current_page(self) -> int:
        """Return the active dashboard page index."""
        return self.dashboard.current_page if self.dashboard else 0

    def _open_button_editor(self, slot: int):
        if not self.dashboard:
            return
        if not self.dashboard.isVisible():
            self.dashboard.show()

        # When opened from settings, the dashboard stashes the button's actual
        # page/row/col so we don't recalculate from the live column count (which
        # may have changed since the button was placed).
        stashed = self.dashboard.take_settings_editor_target()
        if stashed is not None:
            page, row, col = stashed
        else:
            row = slot // self.dashboard.cols
            col = slot % self.dashboard.cols
            page = self._current_page()

        # Remember where this edit belongs: the slot index alone can't express a
        # button on another page or one hidden by a narrower column count.
        self._editor_target = (page, row, col)

        buttons = self.config.get('buttons', [])
        existing_config = next(
            (b for b in buttons if b.get('row') == row and b.get('col') == col and b.get('page', 0) == page), None
        )
        self.dashboard.show_edit_button(slot, existing_config, self._available_entities)

    # @pyqtSlot() - Removed to allow flexible arguments
    def on_edit_button_saved(self, slot, new_config):
        """Propagate button edit to config."""
        buttons = self.config.get('buttons', [])

        # Use the position the editor was opened for; fall back to the slot index
        if self._editor_target is not None:
            page, row, col = self._editor_target
            self._editor_target = None
        else:
            row = slot // self.dashboard.cols
            col = slot % self.dashboard.cols
            page = self._current_page()

        # Remove old config at this (row, col, page)
        buttons = [b for b in buttons if not (b.get('row') == row and b.get('col') == col and b.get('page', 0) == page)]

        # Add new with (row, col, page)
        new_config['row'] = row
        new_config['col'] = col
        new_config['page'] = page
        buttons.append(new_config)

        self.config['buttons'] = buttons
        self.save_config()
        self._close_orphaned_pips()

        # Update Dashboard
        if self.dashboard:
            self.dashboard.set_buttons(buttons, self.config.get('appearance', {}))
        self._update_button_shortcuts()

        # Subscribe to the new entities and fetch their state right away
        if self._ha_websocket:
            for entity_id in button_entity_ids(new_config):
                self._ha_websocket.subscribe_entity(entity_id)
                _create_task_safe(self._fetch_single_state(entity_id))

    @pyqtSlot(int)
    def on_duplicate_button_requested(self, slot: int):
        buttons = self.config.get('buttons', [])
        page = self._current_page()
        source_config = self._config_at(*divmod(slot, self.dashboard.cols), page)
        if not source_config:
            return

        # Find empty slot
        span_x = source_config.get('span_x', 1)
        span_y = source_config.get('span_y', 1)

        target_row, target_col = self.dashboard.find_first_empty_slot_on_page(page, span_x, span_y)
        if target_row < 0:
            logger.info("No space to duplicate")
            return

        new_config = source_config.copy()
        new_config['row'] = target_row
        new_config['col'] = target_col
        new_config['page'] = page
        buttons.append(new_config)
        self.config['buttons'] = buttons
        self.save_config()
        self._close_orphaned_pips()

        if self.dashboard:
            self.dashboard.set_buttons(buttons, self.config.get('appearance', {}))

        if self._ha_websocket:
            for entity_id in button_entity_ids(new_config):
                self._ha_websocket.subscribe_entity(entity_id)

    @pyqtSlot(int, int)
    def on_buttons_reordered(self, source: int, target: int):
        """Persist a drag-and-drop move; the dashboard has already moved the tiles."""
        buttons = self.config.get('buttons', [])
        cols = self.dashboard.cols
        page = self._current_page()
        tgt_row, tgt_col = divmod(target, cols)
        source_btn = self._config_at(*divmod(source, cols), page)
        if not source_btn:
            return
        target_btn = self._config_at(tgt_row, tgt_col, page)
        if target_btn is not None and not is_real_button(target_btn):
            target_btn = None  # placeholder config, not a real tile

        # Spans matter: refuse a move that would push a tile off the grid or on
        # top of another tile (the overlapped tile would silently disappear).
        page_cfgs = [b for b in buttons if b.get('page', 0) == page]
        moves = plan_move(page_cfgs, source_btn, target_btn, tgt_row, tgt_col, cols, self.dashboard.rows)
        if moves is None:
            logger.info("Rejected button move: target position is not free")
            return
        for cfg in page_cfgs:
            if id(cfg) in moves:
                cfg['row'], cfg['col'] = moves[id(cfg)]

        self.config['buttons'] = buttons
        self.save_config()
        self._close_orphaned_pips()
        if self.dashboard:
            self._rebuild_dashboard_buttons(buttons)

    def _config_at(self, row: int, col: int, page: int) -> dict | None:
        """The button config at (row, col) on a page, if any."""
        return next(
            (
                b
                for b in self.config.get('buttons', [])
                if b.get('row') == row and b.get('col') == col and b.get('page', 0) == page
            ),
            None,
        )

    def _rebuild_dashboard_buttons(self, buttons: list):
        """Rebuild the tiles, then restore album art and known states without an HTTP round-trip."""
        self.dashboard.set_buttons(buttons, self.config.get('appearance', {}))
        for btn in buttons:
            eid = btn.get('entity_id')
            cached = self._media_art_cache.get(eid) if eid else None
            if cached and cached[1] and not cached[1].isNull():
                self.dashboard.update_media_art(eid, cached[1])
        for eid, state in self.dashboard.entity_states.items():
            self.on_state_changed(eid, state, live=False)

    @pyqtSlot(int)
    def on_clear_button_requested(self, slot):
        buttons = self.config.get('buttons', [])
        row = slot // self.dashboard.cols
        col = slot % self.dashboard.cols
        page = self._current_page()
        button = next(
            (b for b in buttons if b.get('row') == row and b.get('col') == col and b.get('page', 0) == page), None
        )
        if button is not None:
            from ui.notifications import notify_remove_tile

            name = button.get('label') or (entity_label(button) if button.get('entity_id') else '')
            notify_remove_tile(self.dashboard, name, lambda: self._remove_button(button))

    def _remove_button(self, button: dict):
        self.config['buttons'] = [b for b in self.config.get('buttons', []) if b != button]
        self.save_config()
        self._close_orphaned_pips()
        if self.dashboard:
            self.dashboard.set_buttons(self.config['buttons'], self.config.get('appearance', {}))

    @pyqtSlot(int, int)
    def on_move_to_page_requested(self, slot: int, target_page: int):
        buttons = self.config.get('buttons', [])
        row = slot // self.dashboard.cols
        col = slot % self.dashboard.cols
        current_page = self._current_page()

        source = next(
            (b for b in buttons if b.get('row') == row and b.get('col') == col and b.get('page', 0) == current_page),
            None,
        )
        if not source:
            return

        orig_sx = source.get('span_x', 1)
        orig_sy = source.get('span_y', 1)

        # Try at original span
        tgt_row, tgt_col = self.dashboard.find_first_empty_slot_on_page(target_page, orig_sx, orig_sy)
        final_sx, final_sy = orig_sx, orig_sy

        if tgt_row < 0:
            # Try 1×1 fallback
            tgt_row, tgt_col = self.dashboard.find_first_empty_slot_on_page(target_page, 1, 1)
            if tgt_row < 0:
                from ui.notifications import notify_page_full

                notify_page_full(self.dashboard, target_page + 1)
                return

            def _do_move_as_1x1():
                # Re-read config to avoid stale state
                btns = self.config.get('buttons', [])
                btns = [
                    b
                    for b in btns
                    if not (b.get('row') == row and b.get('col') == col and b.get('page', 0) == current_page)
                ]
                new_cfg = source.copy()
                new_cfg['row'] = tgt_row
                new_cfg['col'] = tgt_col
                new_cfg['page'] = target_page
                new_cfg['span_x'] = 1
                new_cfg['span_y'] = 1
                btns.append(new_cfg)
                self.config['buttons'] = btns
                self.save_config()
                self._close_orphaned_pips()
                self.dashboard.set_buttons(btns, self.config.get('appearance', {}))

            from ui.notifications import notify_move_as_1x1

            notify_move_as_1x1(self.dashboard, orig_sx, orig_sy, target_page + 1, _do_move_as_1x1)
            return

        # Perform the move (original span fits)
        buttons = [
            b for b in buttons if not (b.get('row') == row and b.get('col') == col and b.get('page', 0) == current_page)
        ]
        new_config = source.copy()
        new_config['row'] = tgt_row
        new_config['col'] = tgt_col
        new_config['page'] = target_page
        new_config['span_x'] = final_sx
        new_config['span_y'] = final_sy
        buttons.append(new_config)

        self.config['buttons'] = buttons
        self.save_config()
        self._close_orphaned_pips()
        self.dashboard.set_buttons(buttons, self.config.get('appearance', {}))

    @pyqtSlot(dict)
    def on_button_clicked(self, config):
        _create_task_safe(self._click(config))

    async def _click(self, config):
        try:
            await self._handle_button_click(config)
        finally:
            if 'when_done' in config:  # a slider waits for the answer before it sends the next value
                config['when_done']()

    async def _handle_button_click(self, config):
        if config.get('type') == 'pin_window':
            async with self._pin_lock:
                current = self.config.get('appearance', {}).get('pin_window', False)
                self.config.setdefault('appearance', {})['pin_window'] = not current
            self.save_config()
            if self.dashboard:
                self.dashboard.refresh_pin_buttons()
            return

        entity_id = config.get('entity_id', '')
        if entity_id:
            state = await self.ha_client.get_state(entity_id)
            label = config.get('label') or entity_label({'entity_id': entity_id})
            # Stateless trigger entities (scenes, buttons) report 'unknown' until
            # first used, so only 'unavailable' means they can't be triggered.
            blocked = (
                ('unavailable',) if entity_id.split('.', 1)[0] in SETTABLE_WHILE_UNKNOWN else ('unavailable', 'unknown')
            )
            if state and state.get('state') in blocked:
                from ui.notifications import notify_entity_unavailable

                notify_entity_unavailable(self.dashboard, label)
                return
            if config.get('type') == 'lock' and config.get('action') != 'lock' and not config.get('held'):
                # Shortcuts and quick search can lock but never unlock: a stray
                # key press must not open a door. That takes holding the tile.
                if not state:
                    logger.warning("Lock skipped: could not read state of %s", entity_id)
                    return
                if config.get('action') == 'unlock' or state.get('state') == 'locked':
                    from ui.notifications import notify_hold_to_unlock

                    notify_hold_to_unlock(self.dashboard, label)
                    return
                config = {**config, 'action': 'lock'}
        await self._run_action(self.service_dispatcher.handle_button_click(config), config)

    async def _run_action(self, action, config: dict):
        """Say so when Home Assistant refuses: the tile alone would just stay as it is."""
        if await action is False:
            from ui.notifications import notify_action_failed

            notify_action_failed(self.dashboard, config.get('label') or entity_label(config))

    @pyqtSlot(str, float)
    def on_volume_scroll(self, entity_id, volume):
        action = self.service_dispatcher.handle_volume_scroll(entity_id, volume)
        _create_task_safe(self._run_action(action, {'entity_id': entity_id}))

    @pyqtSlot(int, str)
    def on_media_command(self, slot, command):
        # Find entity by (row, col)
        buttons = self.config.get('buttons', [])
        cols = self.dashboard.cols if self.dashboard else 4
        row = slot // cols
        col = slot % cols
        page = self._current_page()
        btn = next(
            (b for b in buttons if b.get('row') == row and b.get('col') == col and b.get('page', 0) == page), None
        )
        if btn and btn.get('entity_id'):
            action = self.service_dispatcher.handle_media_command(btn['entity_id'], command)
            _create_task_safe(self._run_action(action, btn))

    @pyqtSlot(str)
    def on_weather_forecast_requested(self, entity_id: str):
        """The weather card opened: it shows what is known until this is in."""
        _create_task_safe(self._refresh_weather(entity_id))

    async def _refresh_weather(self, entity_id: str):
        state, _ = await asyncio.gather(self.ha_client.get_state(entity_id), self._fetch_forecast(entity_id))
        if state:
            self.on_state_changed(entity_id, state, live=False)

    async def _fetch_forecast(self, entity_id: str):
        self._forecast_times[entity_id] = time.monotonic()
        forecasts = await self.ha_client.get_weather_forecast(entity_id, "daily")
        if not forecasts:
            self._forecast_times.pop(entity_id, None)  # try again at the next change
        if self.dashboard:
            self.dashboard.set_forecast(entity_id, forecasts)

    @pyqtSlot(str)
    def on_calendar_events_requested(self, entity_id: str, changed: bool = False):
        """Fetch a calendar's events if the last ones are too old, or if it changed."""
        # Not time.monotonic(): on Linux and macOS that stands still while the computer sleeps.
        age = time.time() - self._event_times.get(entity_id, 0)
        if changed or not 0 <= age <= EVENTS_MAX_AGE:
            self._event_times[entity_id] = time.time()  # here, as opening the dashboard asks twice in a row
            _create_task_safe(self._fetch_events(entity_id))

    async def _fetch_events(self, entity_id: str):
        start = datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
        entries = await self.ha_client.get_calendar_events(entity_id, start, start + timedelta(days=CALENDAR_DAYS))
        if entries is None:
            self._event_times.pop(entity_id, None)  # try again within a minute
        if self.dashboard:
            self.dashboard.set_events(entity_id, entries)

    def _shows_history(self, entity_id: str) -> bool:
        return not ui.CLASSIC and any(
            b.get('entity_id') == entity_id and b.get('display_style') == 'history'
            for b in self.config.get('buttons', [])
        )

    async def _fetch_history(self, entity_id: str):
        self._history_times[entity_id] = time.monotonic()
        history = await self.ha_client.get_last_day(entity_id)
        if history is None:
            self._history_times[entity_id] -= HISTORY_MAX_AGE - 60  # try again in a minute, not at every reading
        elif self.dashboard:
            self.dashboard.set_history(entity_id, history)

    @pyqtSlot(str, dict)
    def on_state_changed(self, entity_id, new_state, live=True):
        """Handle a state update for a subscribed entity.

        `live` distinguishes a genuine push from Home Assistant (the direct
        websocket signal target, hence the default) from an internal refetch
        or replay of already-known state — initial load, reconnect, a single
        entity refresh after editing a button, or a post-rebuild replay —
        which must stay silent for the opt-in per-tile refresh indicator.
        """
        if self.dashboard:
            self.dashboard.update_entity_state(entity_id, new_state, live=live)

            if entity_id.startswith('weather.'):
                fetched = self._forecast_times.get(entity_id)
                if fetched is None or time.monotonic() - fetched > FORECAST_MAX_AGE:
                    _create_task_safe(self._fetch_forecast(entity_id))
            elif entity_id.startswith('calendar.') and not ui.CLASSIC:
                self.on_calendar_events_requested(entity_id, changed=live)
            elif entity_id.startswith('sensor.'):
                fetched = self._history_times.get(entity_id)
                old = fetched is None or time.monotonic() - fetched > HISTORY_MAX_AGE
                if old and self._shows_history(entity_id):
                    _create_task_safe(self._fetch_history(entity_id))
            elif entity_id.startswith('camera.'):
                _create_task_safe(self._fetch_camera_image(entity_id))
            elif entity_id.startswith('image.'):
                _create_task_safe(self._fetch_image_entity(entity_id, new_state))
            else:
                pic_path = new_state.get('attributes', {}).get('entity_picture')
                if pic_path:
                    _create_task_safe(self._fetch_album_art(entity_id, new_state))
                elif new_state.get('attributes', {}).get('media_content_type'):
                    # Is media player but no picture -> Clear it
                    # We only clear if it's actually a media player (has content type or state)
                    # to avoid clearing on random sensor updates if we reuse this logic
                    self.dashboard.update_media_art(entity_id, None)

    @pyqtSlot(dict)
    def on_notification(self, payload: dict):
        self.notification_manager.show_ha_notification(payload)

    @pyqtSlot(str, dict)
    def on_command_received(self, command: str, data: dict):
        if isinstance(command, str) and command.strip().lower() in CAMERA_PIP_COMMANDS:
            pip_cmd = parse_camera_pip_command(command, data)
            if pip_cmd is not None:
                self._handle_camera_pip_command(pip_cmd)
            return
        action = parse_power_command(command)
        if not action:
            logger.debug(f"[PowerControl] Ignoring unknown mobile_app command: {command!r}")
            return
        if not is_action_allowed(self.config, action):
            logger.warning(f"[PowerControl] Refused '{action}' command — disabled in settings")
            return
        _create_task_safe(self._run_power_command(action))

    def _handle_camera_pip_command(self, cmd: CameraPipCommand):
        if cmd.action == "close":
            if cmd.entity_id:
                self.camera_pip.close(cmd.entity_id)
            else:
                self.camera_pip.close_all()
        elif cmd.entity_id:
            title = cmd.title or self._resolve_camera_title(cmd.entity_id)
            self.camera_pip.open(cmd.entity_id, title, duration=cmd.duration, remote=True)

    def _resolve_camera_title(self, entity_id: str) -> str:
        """The tile's label for a camera, else its friendly name in Home Assistant, else ''."""
        for cfg in self.config.get('buttons', []):
            label = cfg.get('label')
            if pip_camera_entity(cfg) == entity_id and isinstance(label, str) and label.strip():
                return label.strip()
        for entry in getattr(self, '_available_entities', ()):
            if entry.get('entity_id') == entity_id:
                name = _friendly_name(entry)
                if name:
                    return name
        states = getattr(self.dashboard, '_entity_states', None) or getattr(self.dashboard, 'entity_states', None)
        return _friendly_name((states or {}).get(entity_id))

    async def _run_power_command(self, action: str):
        offline = action in OFFLINE_ACTIONS
        if offline:
            await self._push_sensor_state(False)
        started = time.time()
        ok, detail = await asyncio.to_thread(execute_power_action, action)
        if not ok:
            logger.error(f"[PowerControl] Failed to run '{action}': {detail}")
            if offline:
                await self._push_sensor_state(True)  # the PC is still on: undo the logged-out push
            return
        if action in ("sleep", "hibernate"):
            # The WebSocket may survive a short sleep, and then nothing else
            # would report the PC as back.
            if time.time() - started < _RESUME_GAP:  # some platforms block until resume
                await self._wait_for_resume()
            await self._push_sensor_state(True)
        elif action in ("shutdown", "restart"):
            # A shutdown that goes through ends Prism long before this. One that was
            # stopped would otherwise leave the PC showing as logged out.
            await asyncio.sleep(_SHUTDOWN_GRACE)
            logger.warning(
                f"[PowerControl] Still running {_SHUTDOWN_GRACE} s after '{action}'; it was likely cancelled"
            )
            await self._push_sensor_state(True)

    @staticmethod
    async def _wait_for_resume():
        """Return once the PC has slept and woken up, or after _RESUME_WATCH if it never slept.

        A suspend freezes the event loop, so a short sleep that takes far longer
        in wall-clock time means the PC has just resumed.
        """
        deadline = time.monotonic() + _RESUME_WATCH
        while time.monotonic() < deadline:
            before = time.time()
            await asyncio.sleep(2)
            if time.time() - before > _RESUME_GAP:
                return

    @pyqtSlot(str)
    def _on_create_power_switch_requested(self, mac_text: str):
        _create_task_safe(self._create_power_switch(mac_text))

    async def _create_power_switch(self, mac_text: str):
        had_webhook = bool(self.config.get('mobile_app', {}).get('webhook_id'))
        result = await create_ha_power_switch(
            self.ha_client,
            self.config,
            self.save_config,
            mac_address=mac_text,
        )
        # If switch creation also performed a brand-new mobile_app registration,
        # reconnect the WS so it subscribes to push_notification_channel.
        new_webhook = self.config.get('mobile_app', {}).get('webhook_id', '')
        if not had_webhook and new_webhook and self._ha_websocket and not self._ha_websocket._webhook_id:
            self._ha_websocket.set_webhook_id(new_webhook)
            self.stop_websocket()
            self.start_websocket()
        if result.ok:
            # Creating the switch turns send_logged_in on; report the state now
            # so the switch doesn't read off until the next reconnect.
            await self._push_sensor_state(True)

        if self.dashboard:
            if getattr(self.dashboard, 'settings_widget', None):
                self.dashboard.settings_widget.on_power_switch_result(result)
            from ui.notifications import notify_power_switch_result

            notify_power_switch_result(self.dashboard, result)

        if result.ok:
            # The switch button also repairs the command buttons; after the
            # result is shown, so the switch button doesn't wait for them.
            await self._sync_power_buttons(refresh=True)

    @pyqtSlot()
    def on_ws_connected(self):
        logger.info("WS Connected")
        self._ws_connected = True
        self._offline_timer.stop()
        self._show_connection_lost(False)
        # First, so every request below goes to the URL that is reachable now.
        self._follow_websocket_url()
        _create_task_safe(self._ensure_temperature_unit_default())
        self.fetch_initial_states()
        # Prefetch entities in background so tile editor opens instantly
        _create_task_safe(self._prefetch_entities())
        # Register as a Mobile App so HA exposes notify.mobile_app_prism_desktop
        _create_task_safe(self._register_mobile_app())

    def _follow_websocket_url(self):
        """Point REST requests and camera streams at the URL the WebSocket reached."""
        url = self._ha_websocket.active_url if self._ha_websocket else ""
        if not url or url == self.ha_client.url:
            return
        which = "fallback" if url == self.ha_client.fallback_url else "primary"
        logger.info(f"Using the {which} Home Assistant URL")
        self.ha_client.use_url(url)
        self.camera_pip.reconnect_all()

    async def _ensure_temperature_unit_default(self):
        """Initialize the temperature unit from HA once, unless the user already saved a preference."""
        appearance = self.config.setdefault('appearance', {})
        if self._temperature_unit_initialized or appearance.get('temperature_unit'):
            self._temperature_unit_initialized = True
            return

        ha_config = await self.ha_client.get_config()
        if not ha_config:
            return

        ha_temp_unit = normalize_temperature_unit(ha_config.get('unit_system', {}).get('temperature'))
        if not ha_temp_unit:
            return

        appearance['temperature_unit'] = 'fahrenheit' if ha_temp_unit == 'F' else 'celsius'
        self._temperature_unit_initialized = True
        self.save_config()

        if self.dashboard:
            self.dashboard.set_buttons(self.config.get('buttons', []), self.config.get('appearance', {}))
            if getattr(self.dashboard, 'settings_widget', None):
                self.dashboard.settings_widget.load_config()

    async def _register_mobile_app(self):
        ha_config = self.config.get('home_assistant', {})
        ha_url = self._ha_url()
        old_webhook_id = self.config.get('mobile_app', {}).get('webhook_id', '')
        webhook_id = await register_mobile_app(
            ha_url=ha_url,
            ha_token=ha_config.get('token', ''),
            config=self.config,
            save_config_fn=self.save_config,
        )
        # If this was a brand-new registration, update the running WS client
        # and reconnect so it subscribes to the push_notification_channel
        if webhook_id and self._ha_websocket:
            was_already_subscribed = bool(self._ha_websocket._webhook_id)
            self._ha_websocket.set_webhook_id(webhook_id)
            if not was_already_subscribed:
                # Force a reconnect so the connect() flow re-runs with the webhook_id set
                logger.info("[MobileApp] New registration — reconnecting WS for push channel subscription")
                self.stop_websocket()
                self.start_websocket()

        # Register sensors and push initial state
        if webhook_id:
            # Registering again overwrites each sensor's state in HA, so register
            # logged_in with its real value: this runs on every reconnect.
            await register_sensors(ha_url, webhook_id, self._logged_in_state)
            await self._push_sensor_state(True)
            # A new registration means a new device and notify service for the buttons.
            await self._sync_power_buttons(refresh=webhook_id != old_webhook_id)

        # Start location loop if enabled
        if self.config.get('mobile_app', {}).get('location_enabled', False):
            self._start_location_loop()

        # Start periodic CPU/RAM metrics reporting
        self._start_metrics_loop()

    async def _sync_power_buttons(self, refresh: bool = False):
        """Give each enabled remote command its button in Home Assistant (services/power_buttons.py)."""
        async with self._power_buttons_lock:
            if not refresh and not power_buttons_need_sync(self.config):
                return
            try:
                await sync_power_buttons(self.ha_client, self.config, self.save_config, refresh=refresh)
            except Exception as e:
                logger.warning(f"[PowerButtons] Sync failed: {type(e).__name__}: {e}")

    def _logged_in_state(self) -> dict:
        """The state to register logged_in with; empty for its default, logged-out."""
        if self._leaving or not self.config.get('mobile_app', {}).get('send_logged_in', True):
            return {}
        return {"logged_in": "logged-in"}

    async def _push_sensor_state(self, value: bool) -> bool:
        """Push the logged_in sensor state to HA. Best-effort — errors are swallowed.

        False only if there was something to send and it did not get through.
        """
        if value and self._leaving:
            return True  # _on_pc_resumed reports it once the PC is back
        mobile_cfg = self.config.get('mobile_app', {})
        if not mobile_cfg.get('send_logged_in', True):
            return True
        webhook_id = mobile_cfg.get('webhook_id', '')
        ha_url = self._ha_url()
        if not (webhook_id and ha_url):
            return True
        states = {"logged_in": "logged-in" if value else "logged-out"}
        return await update_sensor_states(ha_url, webhook_id, states)

    def _start_location_loop(self):
        """Start (or restart) the periodic location update task."""
        if self._location_task and not self._location_task.done():
            self._location_task.cancel()
        QTimer.singleShot(0, lambda: setattr(self, '_location_task', asyncio.create_task(self._location_update_loop())))

    def _stop_location_loop(self):
        """Cancel the location update task if running."""
        if self._location_task and not self._location_task.done():
            self._location_task.cancel()
            self._location_task = None

    async def _location_update_loop(self):
        """Periodically fetch device location and send it to Home Assistant."""
        webhook_id = self.config.get('mobile_app', {}).get('webhook_id', '')
        if not self._ha_url() or not webhook_id:
            return
        while True:
            location = await get_location()
            if location:
                await send_location_update(self._ha_url(), webhook_id, location)
            await asyncio.sleep(900)  # 15 minutes

    def _start_metrics_loop(self):
        """Start (or restart) the periodic sensor reporting task."""
        if self._metrics_task and not self._metrics_task.done():
            self._metrics_task.cancel()
        QTimer.singleShot(0, lambda: setattr(self, '_metrics_task', asyncio.create_task(self._metrics_update_loop())))

    def _stop_metrics_loop(self):
        """Cancel the sensor reporting task if running."""
        if self._metrics_task and not self._metrics_task.done():
            self._metrics_task.cancel()
            self._metrics_task = None

    def _metrics_wanted(self) -> bool:
        """True if any periodically-reported sensor is switched on."""
        mobile_cfg = self.config.get('mobile_app', {})
        return bool(
            mobile_cfg.get('send_cpu', False) or mobile_cfg.get('send_ram', False) or enabled_sensor_ids(mobile_cfg)
        )

    async def _metrics_update_loop(self):
        """Periodically read sensors and push their states to Home Assistant.

        CPU/RAM and the slow system/presence sensors go out every 30s. The
        lock/mic/camera sensors are polled every 10s but only pushed on change,
        so automations react quickly without constant traffic.
        """
        webhook_id = self.config.get('mobile_app', {}).get('webhook_id', '')
        if not self._ha_url() or not webhook_id:
            return
        fast_sensors = set(FAST_SENSORS)
        last_fast = {}
        last_slow = float('-inf')
        while True:
            mobile_cfg = self.config.get('mobile_app', {})
            extra_ids = enabled_sensor_ids(mobile_cfg)
            fast_ids = extra_ids & fast_sensors
            states = {}
            if time.monotonic() - last_slow >= 30:
                last_slow = time.monotonic()
                states.update(await self._slow_sensor_states(mobile_cfg, extra_ids - fast_sensors))

            # Forget fast sensors that were switched off so they re-push when re-enabled
            last_fast = {k: v for k, v in last_fast.items() if k in fast_ids}
            fast_changed = await self._changed_sensor_states(fast_ids, last_fast)
            states.update(fast_changed)

            if states and await update_sensor_states(self._ha_url(), webhook_id, states):
                last_fast.update(fast_changed)
            await asyncio.sleep(10 if fast_ids else 30)

    @staticmethod
    async def _slow_sensor_states(mobile_cfg: dict, slow_ids: set) -> dict:
        """CPU/RAM (when switched on) and the slow system/presence sensors."""
        metrics = get_system_metrics()
        states = {
            key: metrics[key]
            for key, setting in (('cpu_usage', 'send_cpu'), ('ram_usage', 'send_ram'))
            if mobile_cfg.get(setting, False)
        }
        if slow_ids:
            loop = asyncio.get_running_loop()
            states.update(await loop.run_in_executor(None, collect_system_sensors, slow_ids))
        return states

    @staticmethod
    async def _changed_sensor_states(sensor_ids: set, last_sent: dict) -> dict:
        """Current values of the given sensors that differ from what was last sent."""
        if not sensor_ids:
            return {}
        now = await asyncio.get_running_loop().run_in_executor(None, collect_system_sensors, sensor_ids)
        return {k: v for k, v in now.items() if k not in last_sent or last_sent[k] != v}

    @pyqtSlot()
    def on_ws_disconnected(self):
        logger.info("WS Disconnected")
        self._ws_connected = False
        if not self._offline_timer.isActive():  # also called after every failed retry
            self._offline_timer.start()
        # Nothing about logged_in: the PC is still on. _watch_session reports when it isn't.

    def _make_offline_timer(self) -> QTimer:
        """Waits a moment before the tiles say "offline": most dropped connections are back within seconds."""
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.setInterval(5000)
        timer.timeout.connect(lambda: self._show_connection_lost(True))
        return timer

    def _show_connection_lost(self, lost: bool):
        if self.dashboard:
            self.dashboard.set_connection_lost(lost)

    @pyqtSlot(str)
    def on_ws_error(self, error):
        logger.warning(f"WS Error: {error}")

    def fetch_initial_states(self):
        _create_task_safe(self._async_fetch_initial_states())

    async def _async_fetch_initial_states(self):
        entity_ids = list({eid for b in self.config.get('buttons', []) for eid in button_entity_ids(b)})
        if not entity_ids:
            return

        results = await asyncio.gather(
            *[self.ha_client.get_state(eid) for eid in entity_ids],
            return_exceptions=True,
        )
        for eid, state in zip(entity_ids, results, strict=True):  # gather keeps order and length
            if isinstance(state, dict):
                self.on_state_changed(eid, state, live=False)

    async def _fetch_single_state(self, entity_id):
        state = await self.ha_client.get_state(entity_id)
        if state:
            self.on_state_changed(entity_id, state, live=False)

    async def _fetch_album_art(self, entity_id, state):
        pic_path = state.get('attributes', {}).get('entity_picture')
        if not pic_path:
            return

        # Check cache: (path, QPixmap)
        cached = self._media_art_cache.get(entity_id)
        if cached:
            cached_path, cached_pixmap = cached
            if cached_path == pic_path and cached_pixmap and not cached_pixmap.isNull():
                # Even if cached, we MUST push it to dashboard because
                # dashboard buttons might have been rebuilt (re-layout)
                if self.dashboard:
                    self.dashboard.update_media_art(entity_id, cached_pixmap)
                return

        # Not cached or path changed -> Fetch
        data = await self.ha_client.get_media_image(pic_path)
        if data:
            pixmap = QPixmap()
            if pixmap.loadFromData(data):
                self._put_cache(self._media_art_cache, entity_id, (pic_path, pixmap))
                if self.dashboard:
                    self.dashboard.update_media_art(entity_id, pixmap)

    @pyqtSlot()
    def _on_mdi_mapping_loaded(self):
        if self.dashboard and self.dashboard.all_button_configs:
            for button in self.dashboard.buttons:
                button.invalidate_style_cache()  # it knows the icon's name, not that its picture has come
            self.dashboard.set_buttons(
                self.dashboard.all_button_configs,
                self.dashboard.config.get('appearance', {}),
                update_height=False,
            )

    def check_for_updates(self):
        """Check for updates in background; runs the post-update sanity check when a flag is present."""
        from services.auto_updater import consume_update_flag

        self._just_updated_from = consume_update_flag()
        if self._just_updated_from:
            logger.info(f"Post-update sanity check (was {self._just_updated_from})…")
        else:
            logger.info("Checking for updates…")

        self._update_thread = UpdateCheckerThread(APP_VERSION)
        self._update_thread.update_available.connect(self.on_update_available)
        self._update_thread.up_to_date.connect(self._on_update_check_up_to_date)
        self._update_thread.error_occurred.connect(self._on_update_check_error)
        self._update_thread.start()

    @pyqtSlot(str)
    def _on_update_check_error(self, error: str):
        logger.warning(f"Update check failed: {error}")
        # The post-update sanity check can't conclude without a network result;
        # don't leave it armed for a later unrelated check.
        self._just_updated_from = None

    @pyqtSlot()
    def _on_update_check_up_to_date(self):
        if self._just_updated_from:
            from ui.notifications import notify_update_success

            notify_update_success(self.dashboard, APP_VERSION)
            self._just_updated_from = None

    @pyqtSlot(str)
    def on_update_available(self, new_version):
        if self._just_updated_from:
            # Sanity check: the update did not change the running version.
            from ui.notifications import notify_update_sanity_failed

            notify_update_sanity_failed(self.dashboard, new_version)
            self._just_updated_from = None
            return

        logger.info(f"Update available: {new_version}")
        from ui.notifications import notify_update_available

        notify_update_available(
            self.dashboard,
            new_version,
            on_confirm=self._run_auto_update,
        )

    def _run_auto_update(self):
        from services.auto_updater import AutoUpdateThread

        # Replacing the reference to a running QThread aborts the process.
        if self._auto_update_thread is not None and self._auto_update_thread.isRunning():
            return
        self._auto_update_thread = AutoUpdateThread()
        self._auto_update_thread.progress.connect(self.dashboard.update_toast)
        self._auto_update_thread.success.connect(self._on_auto_update_success)
        self._auto_update_thread.error.connect(self._on_auto_update_error)
        self._auto_update_thread.start()

    @pyqtSlot(str)
    def _on_auto_update_success(self, result):
        if result == "already_up_to_date":
            return
        from ui.notifications import notify_update_restart
        from services.auto_updater import restart_app

        notify_update_restart(self.dashboard)
        QTimer.singleShot(1500, restart_app)

    @pyqtSlot(str)
    def _on_auto_update_error(self, error):
        logger.error(f"Auto-update error: {error}")
        if error.startswith("Download failed:"):
            from ui.notifications import notify_download_error

            notify_download_error(self.dashboard, error[len("Download failed:") :].strip())
        else:
            from ui.notifications import notify_update_error

            notify_update_error(self.dashboard, error)


def _read_language_from_config() -> str:
    try:
        from core.utils import get_config_path

        cfg_path = get_config_path("config.json")
        if cfg_path.exists():
            with open(cfg_path, "r", encoding="utf-8") as f:
                return json.load(f).get("appearance", {}).get("language", "en")
    except (OSError, ValueError, AttributeError):  # unreadable, invalid or oddly shaped config
        pass
    return "en"


if __name__ == '__main__':
    print(
        r"""
  ____       _
 |  _ \ _ __(_)___ _ __ ___
 | |_) | '__| / __| '_ ` _ \
 |  __/| |  | \__ \ | | | | |
 |_|   |_|  |_|___/_| |_| |_|

 Home Assistant Desktop  v"""
        + DISPLAY_VERSION
        + """
 ----------------------------------------------------
"""
    )

    # Bootstrap
    qt_argv = list(sys.argv)
    qt_argv[0] = "prism-desktop"
    app = QApplication(qt_argv)
    app.setQuitOnLastWindowClosed(False)

    # Use qasync Event Loop
    loop = qasync.QEventLoop(app)
    asyncio.set_event_loop(loop)

    with loop:
        load_mdi_font()
        init_localization(_read_language_from_config())
        # Mirror the UI for right-to-left languages (e.g. Hebrew). Must be set on
        # the application before any widgets are created so they inherit it.
        if is_rtl():
            app.setLayoutDirection(Qt.LayoutDirection.RightToLeft)

        # macOS: The pynput Carbon TIS monkey-patch in services/input_manager.py
        # must run on the main thread BEFORE any Listener is created.  Importing
        # the module here ensures the patch is applied early enough.
        if sys.platform == "darwin":
            import services.input_manager  # noqa: F401  — triggers the keycode_context cache

        if prefers_reduced_motion():
            motion.reduce()  # before anything that reads its durations is made

        controller = PrismDesktopApp()
        loop.run_forever()
