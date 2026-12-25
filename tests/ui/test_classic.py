"""The choice between the new design and Classic, the look of 1.9 (see ui/__init__.py)."""

import ast
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import ui

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize(
    "config,classic",
    [
        (None, False),  # the first start
        ('{broken', False),
        ('{"appearance": {}}', True),  # from before there was a choice
        ('{}', True),
        ('{"appearance": {"design": "classic"}}', True),
        ('{"appearance": {"design": "new"}}', False),
    ],
)
def test_who_gets_classic(tmp_path, monkeypatch, config, classic):
    path = tmp_path / 'config.json'
    if config is not None:
        path.write_text(config)
    monkeypatch.delenv('PRISM_DESIGN')
    monkeypatch.setattr(ui, 'get_config_path', lambda _name: path)
    assert ui._classic_chosen() is classic


def test_a_new_config_has_the_new_design():
    from core.config_manager import ConfigManager

    assert ConfigManager._default_config()['appearance']['design'] == 'new'


@pytest.mark.parametrize("appearance,color", [({}, '#4285F4'), ({'design': 'new'}, '#0078d4')])
def test_classic_keeps_the_old_standard_blue(appearance, color):
    from core.config_manager import ConfigManager

    config = {'appearance': appearance, 'buttons': [{'row': 0, 'col': 0, 'color': '#4285F4'}]}
    ConfigManager._migrate_buttons(config)
    assert config['buttons'][0]['color'] == color


def test_every_classic_file_is_packed():
    """PyInstaller leaves out what nothing imports, and Classic would then be missing only in the installed app."""
    packed = {
        f'{node.module}.{alias.name}'
        for node in ast.walk(ast.parse((ROOT / 'ui/__init__.py').read_text(encoding='utf-8')))
        if isinstance(node, ast.ImportFrom) and node.module.startswith('ui.classic')
        for alias in node.names
    }
    files = {p.relative_to(ROOT).with_suffix('') for p in (ROOT / 'ui/classic').rglob('*.py') if p.stem != '__init__'}
    assert packed == {'.'.join(f.parts) for f in files}


def test_classic_works():
    """tests/classic, in a process that starts with Classic."""
    run = subprocess.run(
        [sys.executable, '-m', 'pytest', '-c', 'tests/pytest.ini', '-o', 'addopts=', '-p', 'no:cacheprovider', '-q']
        + ['tests/classic'],
        cwd=ROOT,
        env={**os.environ, 'PRISM_DESIGN': 'classic'},
        capture_output=True,
        text=True,
        timeout=110,
    )
    assert run.returncode == 0, run.stdout[-3000:] + run.stderr[-1000:]


@pytest.fixture
def app(monkeypatch):
    import main
    from ui import notifications

    app = main.PrismDesktopApp.__new__(main.PrismDesktopApp)
    app.config = {'welcome_shown': True, 'appearance': {}}
    app.dashboard = object()
    app.save_config = lambda: app.saved.append(json.loads(json.dumps(app.config)))
    app.saved, app.offers = [], []
    monkeypatch.setattr(notifications, 'notify_new_design', lambda _dash, yes, no: app.offers.append((yes, no)))
    monkeypatch.setattr(ui, 'CLASSIC', True)
    return app


def test_new_design_is_offered_until_answered(app, monkeypatch):
    from services import auto_updater

    restarts = []
    monkeypatch.setattr(auto_updater, 'relaunch_app', lambda: restarts.append(app.saved[-1]['appearance']['design']))
    app._maybe_offer_new_design()
    app._maybe_offer_new_design()  # a later start: not answered yet
    assert len(app.offers) == 2 and app.saved == []
    yes, no = app.offers[0]
    no()
    app._maybe_offer_new_design()
    assert len(app.offers) == 2 and app.saved[-1]['appearance']['design'] == 'classic' and not restarts
    yes()
    assert restarts == ['new']  # saved before the restart
    no()  # the offer was replaced after choosing the new design in Settings
    assert app.saved[-1]['appearance']['design'] == 'new'


def test_new_design_is_not_offered_to_new_users(app, monkeypatch):
    app.config['welcome_shown'] = False
    app._maybe_offer_new_design()
    app.config['welcome_shown'] = True
    monkeypatch.setattr(ui, 'CLASSIC', False)
    app._maybe_offer_new_design()
    assert app.offers == []


@pytest.mark.parametrize("design,notices", [('classic', 1), ('new', 0), (None, 0)])
def test_another_design_in_settings_needs_a_restart(monkeypatch, design, notices):
    import asyncio
    from unittest.mock import AsyncMock, MagicMock

    import main
    from ui import notifications

    shown = []
    monkeypatch.setattr(notifications, 'notify_design_restart', shown.append)
    app = MagicMock(config={'appearance': {'design': design}} if design else {})
    app._sync_mobile_app_features = app._sync_power_buttons = app._restart_ha_connections = AsyncMock()
    asyncio.run(main.PrismDesktopApp._process_settings_change(app, app.config))
    assert len(shown) == notices
