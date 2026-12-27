"""The interface, in two designs: New, and Classic (the look of 1.9), chosen in Settings > Appearance.

ui/classic/ has the old version of each file that the new design changed. With Classic, importing ui.x gives
ui.classic.x where there is one, so nothing else needs to know. The choice is made once, before the first import.
"""

import importlib
import importlib.abc
import importlib.machinery
import importlib.util
import json
import os
import sys

from core.utils import get_config_path


def _classic_chosen() -> bool:
    """A config without a choice is from before there was one: that user keeps the look they know."""
    if 'PRISM_DESIGN' in os.environ:  # for the tests
        return os.environ['PRISM_DESIGN'] == 'classic'
    try:
        config = json.loads(get_config_path('config.json').read_text(encoding='utf-8'))
        return config.get('appearance', {}).get('design', 'classic') == 'classic'
    except (OSError, ValueError, AttributeError):
        return False  # the first start


class _ClassicFinder(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    def find_spec(self, name, path=None, target=None):
        if not name.startswith('ui.') or name.startswith('ui.classic'):
            return None
        try:
            old = importlib.util.find_spec('ui.classic.' + name[3:])
        except ModuleNotFoundError:  # its folder has no old files
            return None
        if old is None or old.submodule_search_locations is not None:
            return None
        return importlib.machinery.ModuleSpec(name, self)

    def create_module(self, spec):
        return importlib.import_module('ui.classic.' + spec.name[3:])

    def exec_module(self, module):
        pass  # already run under its own name


CLASSIC = _classic_chosen()
if CLASSIC:
    sys.meta_path.insert(0, _ClassicFinder())


def _packed():
    """Never called: PyInstaller packs only what it sees imported."""
    from ui.classic import button_edit_widget, constants, dashboard, icons, old_styles, settings_widget, tray_manager  # noqa: F401
    from ui.classic.managers import notice_center, notice_drawer, overlay_manager  # noqa: F401
    from ui.classic.widgets import (  # noqa: F401
        assist_overlay,
        dashboard_button,
        dashboard_button_painter,
        dashboard_button_styles,
        effect_combobox,
        footer_button,
        notification_pill,
        overlays,
        page_indicator_button,
        quick_search,
        toggle_switch,
    )
