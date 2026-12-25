import sys
import json
import copy
import logging
import os
import tempfile
from core.utils import get_config_path
from core.quick_search import DEFAULT_QUICK_SEARCH_SHORTCUT
from core.token_storage import store_token, load_token

logger = logging.getLogger(__name__)


class ConfigManager:
    """Manages application configuration and secure token storage."""

    def __init__(self, config_filename: str = "config.json"):
        self.config_path = get_config_path(config_filename)
        self.config = self.load_config()
        self.save_config()  # Scrub sensitive data (tokens) from disk immediately

    def load_config(self) -> dict:
        """Load configuration from file, or the defaults when there is none or it is corrupt."""
        if self.config_path.exists():
            try:
                with open(self.config_path, 'r', encoding='utf-8') as f:
                    config = json.load(f)
                self._apply_stored_token(config.get('home_assistant', {}))
                self._migrate_buttons(config)
                return config
            except Exception:
                logger.exception("Error loading config")
                self._backup_corrupt_config()
        return self._default_config()

    @staticmethod
    def _apply_stored_token(ha_config: dict) -> None:
        """Take the token from secure storage, migrating a legacy plaintext one there first."""
        stored_token = load_token()  # keyring or encrypted file
        token_in_file = ha_config.get('token', '')
        if stored_token:
            ha_config['token'] = stored_token
        elif token_in_file:
            logger.info("[ConfigManager] Migrating plaintext token to secure storage...")
            store_token(token_in_file)
            ha_config['token'] = token_in_file

    @staticmethod
    def _migrate_buttons(config: dict) -> None:
        """Give legacy buttons a (row, col) position and a page, and in the new design the new standard blue."""
        cols = config.get('appearance', {}).get('cols', 4)
        new_design = config.get('appearance', {}).get('design') == 'new'
        for btn_cfg in config.get('buttons', []):
            if 'row' not in btn_cfg and 'slot' in btn_cfg:
                slot = btn_cfg['slot']
                btn_cfg['row'] = slot // cols
                btn_cfg['col'] = slot % cols
            btn_cfg.setdefault('page', 0)
            # Every tile was saved with the old blue unless another was chosen. Classic still uses it.
            if new_design and btn_cfg.get('color') == '#4285F4':
                btn_cfg['color'] = '#0078d4'

    @staticmethod
    def _default_config() -> dict:
        return {
            "home_assistant": {"url": "", "token": ""},
            "appearance": {
                "theme": "system",
                "design": "new",
                "language": "en",
                "rows": 2,
                "button_style": "Gradient",
                "border_effect": "Liquid Mercury",
                # macOS menu bar is located at the top of the screen;
                # Windows and Linux taskbars conventionally default to the bottom.
                "tray_position": "top" if sys.platform == "darwin" else "bottom",
                "pages": 1,
                "pin_window": False,
                "show_on_startup": False,
            },
            "shortcut": {"type": "keyboard", "value": "<ctrl>+<alt>+h"},
            "assist_shortcut": {},
            "quick_search_shortcut": {"type": "keyboard", "value": DEFAULT_QUICK_SEARCH_SHORTCUT},
            "assist": {
                "enabled": False,
                "show_in_footer": True,
                "mic_device_id": "",
                "speaker_device_id": "",
                "auto_listen": False,
                "speak_replies": True,
            },
            "power_control": {
                "allow_shutdown": False,
                "allow_restart": False,
                "allow_sleep": False,
                "allow_hibernate": False,
                "allow_lock": False,
                "wol_mac": "",
                "switch_entry_id": "",
            },
            "buttons": [],
            "welcome_shown": False,
        }

    def _backup_corrupt_config(self):
        """Preserve an unreadable config file so a failed load never destroys user data."""
        backup_path = self.config_path.with_suffix('.json.bak')
        try:
            os.replace(self.config_path, backup_path)
            logger.warning(f"Corrupt config backed up to {backup_path}")
        except OSError:
            logger.exception("Could not back up corrupt config")

    def save_raw_config(self, config_to_save: dict):
        """Save a specific config dict without modifying self.config."""
        try:
            # Write to a temp file then atomically replace, so a crash mid-write
            # can never leave a truncated config.json behind.
            fd, tmp_path = tempfile.mkstemp(dir=str(self.config_path.parent), prefix='.config_', suffix='.tmp')
            try:
                with os.fdopen(fd, 'w', encoding='utf-8') as f:
                    json.dump(config_to_save, f, indent=2)
                os.replace(tmp_path, self.config_path)
            except BaseException:
                os.unlink(tmp_path)
                raise
        except Exception:
            logger.exception("Error saving raw config")

    def save_config(self):
        """Save current configuration to file."""
        try:
            config_to_save = copy.deepcopy(self.config)
            ha_config = config_to_save.get('home_assistant', {})
            token = ha_config.get('token', '')

            if token:
                # Store token securely (keyring or encrypted file)
                store_token(token)
                ha_config['token'] = ''  # Always scrub from config.json

            self.save_raw_config(config_to_save)
        except Exception:
            logger.exception("Error saving config")
