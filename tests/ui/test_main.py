import asyncio
import contextlib
import json
import runpy
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from PyQt6.QtCore import QObject, QRect

from ui.settings_widget import SettingsWidget
from ui.theme_manager import ThemeManager


@pytest.fixture(scope="module")
def main_mod(tmp_path_factory):
    import core.utils as cu

    original = cu.get_config_path
    cfg_dir = tmp_path_factory.mktemp("maincfg")
    cu.get_config_path = lambda filename="config.json": cfg_dir / filename
    try:
        import main
    finally:
        cu.get_config_path = original
    return main


class FakeConnectScreen:
    def __init__(self):
        self.hidden = True
        self.said = []

    def isHidden(self):
        return self.hidden

    def show_waiting(self):
        self.said.append('waiting')

    def show_ready(self, reason=''):
        self.said.append(reason or 'ready')


class FakeDash:
    def __init__(self, cols=4, rows=2, page=0):
        self.cols, self.rows, self.current_page = cols, rows, page
        self.entity_states = {}
        self.set_calls = []
        self.media = []
        self.updates = []
        self.empty = {}
        self.focus = []
        self.refreshed = 0
        self.toggled = []
        self.raised = 0
        self.cache_applied = 0
        self._visible = False
        self.connect_screen = FakeConnectScreen()

    def show_connect_screen(self, show, address=''):
        self.connect_screen.hidden = not show

    def set_buttons(self, buttons, appearance):
        self.set_calls.append((list(buttons), appearance))

    def update_media_art(self, eid, pm):
        self.media.append((eid, pm))

    def update_entity_state(self, eid, state, live=False):
        self.updates.append((eid, live))

    def find_first_empty_slot_on_page(self, page, sx, sy):
        return self.empty.get((page, sx, sy), (-1, -1))

    def refresh_pin_buttons(self):
        self.refreshed += 1

    def set_ignore_focus_loss(self, v):
        self.focus.append(v)

    def isVisible(self):
        return self._visible

    def apply_camera_cache(self, cache):
        self.cache_applied += 1

    def toggle(self, geo):
        self.toggled.append(geo)

    def is_open(self):
        return self._visible

    def bring_to_front(self):
        self.raised += 1

    show_toast = show_confirm = lambda *a, **k: None


class FakePip:
    def __init__(self):
        self.entities, self.remote = [], set()
        self.opened, self.closed, self.closed_all = [], [], 0

    def open(self, entity_id, title="", *, duration=None, remote=False):
        self.opened.append((entity_id, title, duration, remote))

    def close(self, entity_id):
        self.closed.append(entity_id)

    def close_all(self):
        self.closed_all += 1

    def open_entities(self):
        return list(self.entities)

    def is_remote(self, entity_id):
        return entity_id in self.remote


@pytest.fixture
def app(main_mod, qapp, tmp_path, monkeypatch):
    obj = main_mod.PrismDesktopApp.__new__(main_mod.PrismDesktopApp)
    QObject.__init__(obj)
    obj.config = {'buttons': [], 'appearance': {}}
    obj.ha_client = main_mod.HAClient()
    obj.saved = 0
    obj.config_manager = SimpleNamespace(save_config=lambda: setattr(obj, 'saved', obj.saved + 1))
    obj.dashboard = FakeDash()
    obj.tray_manager = None
    obj._pin_lock = asyncio.Lock()
    obj._media_art_cache = {}
    obj._forecast_times = {}
    obj._event_times = {}
    obj._history_times = {}
    obj._camera_cache = {}
    obj._image_pic_paths = {}
    obj._welcome_banner = None
    obj._sign_in_task = None
    obj._leaving = False
    obj._assist_opened_dashboard = True
    obj.camera_pip = FakePip()
    obj._available_entities = []
    # Power buttons are tested in services/test_power_buttons.py
    from unittest.mock import AsyncMock

    obj._sync_power_buttons = AsyncMock()
    monkeypatch.setattr(main_mod.PrismDesktopApp, '_pid_file_path', lambda self: tmp_path / "prism.pid")
    return obj


def test_arg_constants(main_mod):
    assert (main_mod.TOGGLE_ARG, main_mod.ASSIST_ARG, main_mod.WELCOME_ARG) == ("--toggle", "--assist", "--welcome")
    assert 'entity_id' in main_mod.PRINTER_ENTITY_KEYS
    assert 'scene' in main_mod.STATELESS_TRIGGER_DOMAINS


@pytest.mark.parametrize(
    "arg,cmd,sent,code",
    [
        ("--toggle", "toggle", True, 0),
        ("--toggle", "toggle", False, 1),
        ("--assist", "assist", True, 0),
        ("--assist", "assist", False, 1),
    ],
)
def test_cli_args_forward_command_without_starting_ui(main_mod, monkeypatch, tmp_path, capsys, arg, cmd, sent, code):
    import core.utils as cu
    import services.local_ipc as ipc

    calls = []
    monkeypatch.setattr(ipc, 'send_local_command', lambda c: calls.append(c) or sent)
    monkeypatch.setattr(cu, 'get_config_path', lambda filename="config.json": tmp_path / filename)
    monkeypatch.setattr(sys, 'argv', ['main.py', arg])
    with pytest.raises(SystemExit) as exc:
        runpy.run_path(str(Path(main_mod.__file__)), run_name='__main__')
    assert exc.value.code == code
    assert calls == [cmd]
    assert ("No running" in capsys.readouterr().out) is (not sent)


def test_read_language_from_config(main_mod, monkeypatch, tmp_path):
    import core.utils as cu

    path = tmp_path / "config.json"
    monkeypatch.setattr(cu, 'get_config_path', lambda filename="config.json": path)
    assert main_mod._read_language_from_config() == "en"
    path.write_text(json.dumps({'appearance': {'language': 'de'}}))
    assert main_mod._read_language_from_config() == "de"
    path.write_text(json.dumps({'appearance': {}}))
    assert main_mod._read_language_from_config() == "en"
    path.write_text("{broken")
    assert main_mod._read_language_from_config() == "en"


def test_put_cache_evicts_oldest(main_mod):
    cache = {}
    for i in range(5):
        main_mod.PrismDesktopApp._put_cache(cache, i, i, max_size=3)
    assert list(cache) == [2, 3, 4]
    main_mod.PrismDesktopApp._put_cache(cache, 2, "new", max_size=3)
    assert cache[2] == "new" and len(cache) == 3


def test_create_task_safe_defers_to_event_loop(main_mod, monkeypatch):
    seen = []
    monkeypatch.setattr(main_mod.QTimer, 'singleShot', staticmethod(lambda ms, fn: seen.append((ms, fn))))
    created = []

    class _FakeTask:
        def __init__(self):
            self.callbacks = []

        def add_done_callback(self, cb):
            self.callbacks.append(cb)

    task = _FakeTask()
    monkeypatch.setattr(main_mod.asyncio, 'create_task', lambda coro: created.append(coro) or task)
    main_mod._create_task_safe("coro")
    assert seen[0][0] == 0 and created == []
    seen[0][1]()
    assert created == ["coro"]
    assert task.callbacks  # kept alive via keep_task until it finishes


def test_local_commands_route(app, monkeypatch):
    calls = []
    monkeypatch.setattr(type(app), '_toggle_dashboard', lambda self: calls.append("t"))
    monkeypatch.setattr(type(app), '_open_assist', lambda self: calls.append("a"), raising=False)
    app._handle_local_command("toggle")
    app._handle_local_command("assist")
    app._handle_local_command("bogus")
    assert calls == ["t", "a"]


def test_show_in_the_tray_menu_never_closes_an_open_window(app):
    app._show_dashboard()
    assert len(app.dashboard.toggled) == 1
    app.dashboard._visible = True
    app._show_dashboard()
    assert len(app.dashboard.toggled) == 1 and app.dashboard.raised == 1


def test_toggle_dashboard_applies_camera_cache_only_when_hidden(app):
    app._toggle_dashboard()
    assert app.dashboard.cache_applied == 1 and app._assist_opened_dashboard is False
    app.dashboard._visible = True
    app._toggle_dashboard()
    assert app.dashboard.cache_applied == 1 and len(app.dashboard.toggled) == 2


@pytest.mark.parametrize(
    "welcome_shown, show_on_startup, argv, expected",
    [
        (False, False, [], True),  # first launch after install
        (True, False, [], False),  # later launches stay in the tray
        (True, True, [], True),  # opted in to open every time
        (True, False, ["--welcome"], True),  # replaying the walkthrough
        (True, False, ["--show"], True),  # relaunched from a "Restart now" toast
    ],
)
def test_should_show_on_startup(app, main_mod, monkeypatch, welcome_shown, show_on_startup, argv, expected):
    app.config["welcome_shown"] = welcome_shown
    app.config["appearance"]["show_on_startup"] = show_on_startup
    monkeypatch.setattr(main_mod.sys, "argv", ["prism", *argv])
    monkeypatch.setattr(main_mod.QSystemTrayIcon, "isSystemTrayAvailable", staticmethod(lambda: True))
    assert app._should_show_on_startup() is expected


def test_shows_on_startup_without_a_system_tray(app, main_mod, monkeypatch):
    app.config["welcome_shown"] = True
    monkeypatch.setattr(main_mod.sys, "argv", ["prism"])
    monkeypatch.setattr(main_mod.QSystemTrayIcon, "isSystemTrayAvailable", staticmethod(lambda: False))
    assert app._should_show_on_startup() is True


def test_tray_geometry_defaults_to_empty_rect(app):
    assert app._tray_geometry() == QRect()
    app.tray_manager = SimpleNamespace(geometry=lambda: QRect(1, 2, 3, 4))
    assert app._tray_geometry() == QRect(1, 2, 3, 4)


def test_pid_file_written_and_removed(app, tmp_path):
    app._write_pid_file()
    assert (tmp_path / "prism.pid").read_text().isdigit()
    app._remove_pid_file()
    assert not (tmp_path / "prism.pid").exists()
    app._remove_pid_file()


@pytest.mark.parametrize(
    "mobile,expected",
    [
        ({}, False),
        ({'send_cpu': True}, True),
        ({'send_ram': True}, True),
    ],
)
def test_metrics_wanted(app, mobile, expected):
    app.config['mobile_app'] = mobile
    assert app._metrics_wanted() is expected


def test_sensor_push_skipped_without_webhook_or_when_disabled(app, main_mod, monkeypatch):
    posts = []
    monkeypatch.setattr(main_mod.requests, 'post', lambda *a, **k: posts.append((a, k)))
    app._push_sensor_state_sync(False)
    app.config.update(mobile_app={'webhook_id': 'w', 'send_logged_in': False}, home_assistant={'url': 'http://ha'})
    app._push_sensor_state_sync(False)
    app.config['mobile_app'] = {'webhook_id': 'w'}
    app.config['home_assistant'] = {'url': ''}
    app._push_sensor_state_sync(False)
    assert posts == []


def test_sensor_push_posts_to_webhook_and_tolerates_errors(app, main_mod, monkeypatch):
    posts = []
    monkeypatch.setattr(
        main_mod.requests, 'post', lambda url, json=None, timeout=None: posts.append((url, json, timeout))
    )
    app.config.update(mobile_app={'webhook_id': 'abc'}, home_assistant={'url': 'http://ha:8123/'})
    app._push_sensor_state_sync(False)
    url, payload, timeout = posts[0]
    assert url == 'http://ha:8123/api/webhook/abc' and timeout == 3
    assert payload['type'] == 'update_sensor_states'

    def boom(*a, **k):
        raise OSError("net")

    monkeypatch.setattr(main_mod.requests, 'post', boom)
    app._push_sensor_state_sync(True)


def run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


class FakeClient:
    def __init__(self, state):
        self.state = state
        self.asked = []

    async def get_state(self, eid):
        self.asked.append(eid)
        return self.state


class FakeDispatcher:
    def __init__(self):
        self.clicks = []

    async def handle_button_click(self, cfg):
        self.clicks.append(cfg)


@pytest.fixture
def clickable(app, monkeypatch):
    from ui import notifications

    app.toasts = []
    monkeypatch.setattr(notifications, 'notify_entity_unavailable', lambda d, label: app.toasts.append(label))
    app.service_dispatcher = FakeDispatcher()
    return app


def test_pin_window_click_toggles_and_saves(clickable):
    clickable.ha_client = FakeClient(None)
    run(clickable._handle_button_click({'type': 'pin_window'}))
    assert clickable.config['appearance']['pin_window'] is True
    run(clickable._handle_button_click({'type': 'pin_window'}))
    assert clickable.config['appearance']['pin_window'] is False
    assert clickable.saved == 2 and clickable.dashboard.refreshed == 2
    assert clickable.service_dispatcher.clicks == []


@pytest.mark.parametrize(
    "entity,state,blocked",
    [
        ("light.k", "unavailable", True),
        ("light.k", "unknown", True),
        ("light.k", "on", False),
        ("scene.s", "unknown", False),
        ("select.s", "unknown", False),
        ("water_heater.w", "unknown", False),
        ("scene.s", "unavailable", True),
        ("button.b", "unknown", False),
    ],
)
def test_click_blocked_for_unavailable_entities(clickable, entity, state, blocked):
    clickable.ha_client = FakeClient({'state': state})
    cfg = {'entity_id': entity, 'label': ''}
    run(clickable._handle_button_click(cfg))
    assert bool(clickable.toasts) is blocked
    assert (clickable.service_dispatcher.clicks == []) is blocked


@pytest.mark.parametrize("fails", [False, True])
def test_a_slider_hears_when_its_command_is_answered(clickable, monkeypatch, fails):
    heard = []

    async def handle(config):
        assert heard == []
        if fails:
            raise RuntimeError

    monkeypatch.setattr(clickable, '_handle_button_click', handle)
    with contextlib.suppress(RuntimeError):
        run(clickable._click({'when_done': lambda: heard.append(1)}))
    assert heard == [1]


def test_blocked_label_falls_back_to_the_entity_name(clickable):
    clickable.ha_client = FakeClient({'state': 'unavailable'})
    run(clickable._handle_button_click({'entity_id': 'light.living_room'}))
    assert clickable.toasts == ['Living room']


@pytest.mark.parametrize(
    "extra,state,sent",
    [
        # A shortcut or quick search: may lock, never unlock.
        ({}, 'locked', None),
        ({}, 'unlocked', 'lock'),
        ({}, 'jammed', 'lock'),
        ({'action': 'toggle'}, 'locked', None),
        ({'action': 'lock'}, 'locked', 'lock'),
        ({'action': 'unlock'}, 'locked', None),
        ({'action': 'unlock'}, 'unlocked', None),
        # The tile, held until the ring closed.
        ({'action': 'unlock', 'held': True}, 'locked', 'unlock'),
    ],
)
def test_only_a_held_tile_can_unlock(clickable, monkeypatch, extra, state, sent):
    from ui import notifications

    hints = []
    monkeypatch.setattr(notifications, 'notify_hold_to_unlock', lambda d, label: hints.append(label))
    clickable.ha_client = FakeClient({'state': state})
    run(clickable._handle_button_click({'type': 'lock', 'entity_id': 'lock.front_door', **extra}))
    assert [c['action'] for c in clickable.service_dispatcher.clicks] == ([sent] if sent else [])
    assert hints == ([] if sent else ['Front door'])


def test_lock_shortcut_does_nothing_when_the_state_cannot_be_read(clickable):
    clickable.ha_client = FakeClient(None)
    run(clickable._handle_button_click({'type': 'lock', 'entity_id': 'lock.front_door'}))
    assert clickable.service_dispatcher.clicks == []


def test_click_without_entity_dispatches_directly(clickable):
    clickable.ha_client = FakeClient(None)
    cfg = {'type': 'script'}
    run(clickable._handle_button_click(cfg))
    assert clickable.service_dispatcher.clicks == [cfg] and clickable.ha_client.asked == []


def tile(row, col, page=0, **extra):
    return {'type': 'switch', 'entity_id': f'light.r{row}c{col}p{page}', 'row': row, 'col': col, 'page': page, **extra}


def test_reorder_swaps_positions_and_saves(app):
    a, b = tile(0, 0), tile(0, 1)
    app.config['buttons'] = [a, b]
    app.on_buttons_reordered(0, 1)
    assert (a['row'], a['col']) == (0, 1) and (b['row'], b['col']) == (0, 0)
    assert app.saved == 1 and len(app.dashboard.set_calls) == 1


def test_reorder_moves_to_empty_cell(app):
    a = tile(0, 0)
    app.config['buttons'] = [a]
    app.on_buttons_reordered(0, 5)
    assert (a['row'], a['col']) == (1, 1)


def test_reorder_rejected_when_it_would_overlap(app):
    wide, other = tile(0, 0, span_x=2), tile(0, 2)
    app.config['buttons'] = [wide, other]
    app.on_buttons_reordered(0, 1)
    assert (wide['row'], wide['col']) == (0, 0) and app.saved == 0


def test_reorder_with_no_source_tile_is_noop(app):
    app.config['buttons'] = [tile(1, 1)]
    app.on_buttons_reordered(0, 1)
    assert app.saved == 0 and app.dashboard.set_calls == []


def test_reorder_replays_known_states_silently(app, monkeypatch):
    app.config['buttons'] = [tile(0, 0)]
    app.dashboard.entity_states = {'light.x': {'state': 'on', 'attributes': {}}}
    app.on_buttons_reordered(0, 1)
    assert app.dashboard.updates == [('light.x', False)]


def test_clear_removes_only_tile_on_current_page(app):
    keep, drop, other_page = tile(0, 1), tile(0, 0), tile(0, 0, page=1)
    app.config['buttons'] = [keep, drop, other_page]
    questions = []
    app.dashboard.show_confirm = lambda message, on_confirm, **fields: questions.append((on_confirm, fields))
    app.on_clear_button_requested(0)
    (on_confirm, fields) = questions.pop()
    assert app.config['buttons'] == [keep, drop, other_page] and fields['destructive']  # asks first
    on_confirm()
    assert app.config['buttons'] == [keep, other_page] and app.saved == 1


def test_move_to_page_moves_with_original_span(app):
    src = tile(0, 0, span_x=2)
    app.config['buttons'] = [src]
    app.dashboard.empty[(1, 2, 1)] = (1, 0)
    app.on_move_to_page_requested(0, 1)
    moved = app.config['buttons'][0]
    assert (moved['page'], moved['row'], moved['col'], moved['span_x']) == (1, 1, 0, 2)


def test_move_to_full_page_notifies_and_keeps_tile(app, monkeypatch):
    from ui import notifications

    pages = []
    monkeypatch.setattr(notifications, 'notify_page_full', lambda d, n: pages.append(n))
    app.config['buttons'] = [tile(0, 0)]
    app.on_move_to_page_requested(0, 1)
    assert pages == [2] and app.config['buttons'][0]['page'] == 0


def test_move_as_1x1_fallback_asks_for_confirmation(app, monkeypatch):
    from ui import notifications

    asked = []
    monkeypatch.setattr(notifications, 'notify_move_as_1x1', lambda d, w, h, p, cb: asked.append((w, h, p, cb)))
    app.config['buttons'] = [tile(0, 0, span_x=2, span_y=2)]
    app.dashboard.empty[(1, 1, 1)] = (0, 3)
    app.on_move_to_page_requested(0, 1)
    assert asked[0][:3] == (2, 2, 2) and app.config['buttons'][0]['page'] == 0
    asked[0][3]()
    moved = app.config['buttons'][0]
    assert (moved['page'], moved['span_x'], moved['span_y'], moved['col']) == (1, 1, 1, 3)


def test_state_change_routes_media_art_and_images(app, monkeypatch, main_mod):
    tasks = []
    monkeypatch.setattr(main_mod, '_create_task_safe', lambda coro: (tasks.append(coro), coro.close()))
    monkeypatch.setattr(type(app), '_fetch_camera_image', lambda self, e: _noop(), raising=False)
    monkeypatch.setattr(type(app), '_fetch_image_entity', lambda self, e, s: _noop(), raising=False)
    monkeypatch.setattr(type(app), '_fetch_album_art', lambda self, e, s: _noop(), raising=False)
    app.on_state_changed('camera.door', {'state': 'idle', 'attributes': {}})
    app.on_state_changed('image.pic', {'state': 'x', 'attributes': {}})
    app.on_state_changed('media_player.tv', {'state': 'on', 'attributes': {'entity_picture': '/p'}})
    app.on_state_changed('media_player.tv2', {'state': 'on', 'attributes': {'media_content_type': 'music'}})
    app.on_state_changed('sensor.t', {'state': '1', 'attributes': {}}, live=False)
    assert len(tasks) == 3
    assert app.dashboard.media == [('media_player.tv2', None)]
    assert app.dashboard.updates[-1] == ('sensor.t', False) and app.dashboard.updates[0][1] is True


async def test_history_is_fetched_every_hour_for_the_tiles_that_show_it(app, monkeypatch, main_mod):
    asked, shown, clock, answer = [], [], [1000.0], ([1.0, 2.0], False)

    async def get_last_day(entity_id):
        asked.append(entity_id)
        return answer

    app.ha_client = SimpleNamespace(get_last_day=get_last_day)
    app.dashboard.set_history = lambda entity_id, history: shown.append((entity_id, history))
    app.config['buttons'] = [
        {'type': 'widget', 'entity_id': 'sensor.power', 'display_style': 'history'},
        {'type': 'widget', 'entity_id': 'sensor.plain', 'display_style': 'bar'},
    ]
    tasks = []
    monkeypatch.setattr(main_mod, '_create_task_safe', tasks.append)
    monkeypatch.setattr(main_mod.time, 'monotonic', lambda: clock[0])

    async def update(after=0, entity_id='sensor.power'):
        clock[0] += after
        app.on_state_changed(entity_id, {'state': '5', 'attributes': {}})
        while tasks:
            await tasks.pop()
        return len(asked)

    assert await update(entity_id='sensor.plain') == 0
    assert await update() == 1 and shown == [('sensor.power', answer)]
    assert await update(after=main_mod.HISTORY_MAX_AGE - 1) == 1
    answer = None  # the request fails: once more in a minute, not at every reading
    assert await update(after=2) == 2 and await update(after=30) == 2 and len(shown) == 1
    assert await update(after=31) == 3
    monkeypatch.setattr(main_mod.ui, 'CLASSIC', True)
    assert await update(after=2 * main_mod.HISTORY_MAX_AGE) == 3


async def test_forecast_is_fetched_once_in_a_while(app, monkeypatch, main_mod):
    asked, forecasts, clock = [], [{'condition': 'sunny'}], [1000.0]

    async def get_weather_forecast(entity_id, kind):
        asked.append(entity_id)
        return forecasts

    app.ha_client = SimpleNamespace(get_weather_forecast=get_weather_forecast)
    app.dashboard.set_forecast = lambda entity_id, days: app.dashboard.updates.append((entity_id, days))
    tasks = []
    monkeypatch.setattr(main_mod, '_create_task_safe', tasks.append)
    monkeypatch.setattr(main_mod.time, 'monotonic', lambda: clock[0])

    async def change(seconds_later):
        clock[0] += seconds_later
        app.on_state_changed('weather.home', {'state': 'sunny', 'attributes': {}})
        while tasks:
            await tasks.pop()

    await change(0)
    assert app.dashboard.updates[-1] == ('weather.home', forecasts)
    await change(60)
    assert len(asked) == 1
    forecasts = []  # Home Assistant isn't ready
    await change(main_mod.FORECAST_MAX_AGE)
    await change(1)
    assert len(asked) == 3  # so it was asked again at the next change


async def test_events_are_fetched_when_old_or_when_the_calendar_changes(app, monkeypatch, main_mod):
    asked, entries, clock = [], [{'summary': 'Dentist'}], [1_000_000.0]

    async def get_calendar_events(entity_id, start, end):
        asked.append((entity_id, start, end))
        return entries

    app.ha_client = SimpleNamespace(get_calendar_events=get_calendar_events)
    app.dashboard.set_events = lambda entity_id, events: app.dashboard.updates.append((entity_id, events))
    tasks = []
    monkeypatch.setattr(main_mod, '_create_task_safe', tasks.append)
    monkeypatch.setattr(main_mod.time, 'time', lambda: clock[0])

    async def look(after=0, times=1):
        clock[0] += after
        for _ in range(times):
            app.on_calendar_events_requested('calendar.home')
        while tasks:
            await tasks.pop()
        return len(asked)

    assert await look(times=2) == 1  # the dashboard asks more than once as it opens
    assert app.dashboard.updates == [('calendar.home', entries)]
    entity_id, start, end = asked[0]
    assert entity_id == 'calendar.home' and (end - start).days == main_mod.CALENDAR_DAYS
    assert start.tzinfo and (start.hour, start.minute) == (0, 0)  # events of today that are over are on the day line
    assert await look(after=main_mod.EVENTS_MAX_AGE - 1) == 1
    assert await look(after=2) == 2
    assert await look(after=-3600) == 3  # the clock was set back

    state = {'state': 'on', 'attributes': {}}
    app.on_state_changed('calendar.home', state, live=False)  # as after connecting: nothing new
    assert await look() == 3
    app.on_state_changed('calendar.home', state)
    assert await look() == 4

    entries = None  # Home Assistant isn't ready
    assert await look(after=main_mod.EVENTS_MAX_AGE + 1) == 5 and await look(after=60) == 6
    monkeypatch.setattr(main_mod.ui, 'CLASSIC', True)
    app.on_state_changed('calendar.home', state)
    assert not tasks


async def _noop():
    return None


def test_quit_closes_camera_pips_before_the_session(app, main_mod, monkeypatch, qapp):
    order = []
    app.camera_pip = SimpleNamespace(close_all=lambda: order.append("pip"))
    app.local_command_server = None
    monkeypatch.setattr(app, "_push_sensor_state_sync", lambda v: None)
    monkeypatch.setattr(app, "stop_all_threads", lambda: order.append("threads"))
    monkeypatch.setattr(app, "_remove_pid_file", lambda: None)
    monkeypatch.setattr(qapp, "quit", lambda: order.append("quit"))
    app._quit()
    assert order == ["pip", "threads", "quit"]


def test_dashboard_pip_signal_is_wired_to_the_manager(main_mod):
    import inspect

    src = inspect.getsource(main_mod.PrismDesktopApp.init_ui)
    assert "camera_pip_requested.connect(self.camera_pip.open)" in src


def test_settings_change_reconnects_camera_pips(main_mod):
    import inspect

    assert "self._restart_ha_connections(" in inspect.getsource(main_mod.PrismDesktopApp._process_settings_change)
    src = inspect.getsource(main_mod.PrismDesktopApp._restart_ha_connections)
    assert src.index("self.init_ha_client()") < src.index("self.camera_pip.reconnect_all()")


async def test_slow_and_changed_sensor_states(main_mod, monkeypatch):
    monkeypatch.setattr(main_mod, 'get_system_metrics', lambda: {'cpu_usage': 12, 'ram_usage': 34})
    monkeypatch.setattr(main_mod, 'collect_system_sensors', lambda ids: {i: f"v-{i}" for i in ids})
    app = main_mod.PrismDesktopApp
    states = await app._slow_sensor_states({'send_cpu': True}, {'disk_usage'})
    assert states == {'cpu_usage': 12, 'disk_usage': 'v-disk_usage'}
    assert await app._slow_sensor_states({}, set()) == {}
    assert await app._changed_sensor_states(set(), {}) == {}
    changed = await app._changed_sensor_states({'mic_in_use', 'camera_in_use'}, {'mic_in_use': 'v-mic_in_use'})
    assert changed == {'camera_in_use': 'v-camera_in_use'}


def test_camera_to_poll_by_tile_type_and_size(main_mod):
    from types import SimpleNamespace as NS

    app = main_mod.PrismDesktopApp
    overlay_open = {'value': False}
    fake = NS(_printer_overlay_shows=lambda eid: overlay_open['value'])

    def btn(config, span=(1, 1)):
        return NS(config=config, span_x=span[0], span_y=span[1])

    assert app._camera_to_poll(fake, btn({'type': 'camera', 'entity_id': 'camera.door'})) == 'camera.door'
    assert app._camera_to_poll(fake, btn({'type': 'camera', 'entity_id': 'image.snap'})) is None
    printer = {'type': '3d_printer', 'printer_camera_entity': 'camera.printer'}
    assert app._camera_to_poll(fake, btn(printer)) is None  # 1x1 and no overlay: not shown
    assert app._camera_to_poll(fake, btn(printer, (2, 2))) == 'camera.printer'
    overlay_open['value'] = True
    assert app._camera_to_poll(fake, btn(printer)) == 'camera.printer'
    assert app._camera_to_poll(fake, btn({'type': 'switch'})) is None


class _Recorder:
    """A stand-in self: every attribute is a callable that records its call."""

    def __init__(self, **attrs):
        self.calls = []
        self.__dict__.update(attrs)

    def __getattr__(self, name):
        def record(*args, **kwargs):
            self.calls.append(name)
            return None

        return record


_POWER_IDS = {'switch_entry_id': 'e', 'button_entry_ids': {'lock': 'b1'}, 'button_actions': ['lock']}


async def test_restart_ha_connections_order(main_mod):
    from unittest import mock

    rec = _Recorder(
        config={'mobile_app': {'webhook_id': 'abc'}, 'power_control': dict(_POWER_IDS, allow_lock=True)},
        ha_client=mock.Mock(close=mock.AsyncMock()),
        camera_pip=mock.Mock(),
    )
    rec.camera_pip.reconnect_all.side_effect = lambda: rec.calls.append('reconnect_all')
    await main_mod.PrismDesktopApp._restart_ha_connections(rec)
    assert 'webhook_id' not in rec.config['mobile_app']
    # The switch and buttons belong to the old instance; the settings stay.
    assert rec.config['power_control'] == {'allow_lock': True}
    assert rec.calls == [
        '_stop_location_loop',
        '_stop_metrics_loop',
        'stop_websocket',
        'init_ha_client',
        'reconnect_all',
        'start_websocket',
        'fetch_initial_states',
    ]
    rec.ha_client.close.assert_awaited_once()


@pytest.mark.parametrize(
    'new, restart',
    [
        ({'url': 'http://a', 'token': 't'}, None),  # unchanged, although the fallback is not in use
        ({'url': 'http://a', 'fallback_url': 'https://b/', 'token': 't'}, True),  # fallback added
        ({'url': 'https://b', 'fallback_url': 'http://a', 'token': 't'}, True),  # moved around
        ({'url': 'http://other', 'token': 't'}, True),  # same token: same instance at a new address
        ({'url': 'http://other', 'token': 'new'}, False),
        ({'url': 'http://a', 'token': 'new'}, False),
    ],
)
async def test_settings_change_keeps_registration_for_the_same_instance(main_mod, new, restart):
    from types import SimpleNamespace as NS
    from unittest.mock import AsyncMock

    client = main_mod.HAClient('http://a', 't')
    rec = _Recorder(
        _glass_ui_active=False,
        config={'appearance': {}},
        ha_client=client,
        _ws_connected=True,
        theme_manager=NS(set_theme=lambda *_: None),
        _sync_mobile_app_features=AsyncMock(),
        _sync_power_buttons=AsyncMock(),
        _restart_ha_connections=AsyncMock(),
    )
    rec._adopt_config = lambda cfg: False
    await main_mod.PrismDesktopApp._process_settings_change(rec, {'home_assistant': new})
    if restart is None:
        rec._restart_ha_connections.assert_not_awaited()
    else:
        rec._restart_ha_connections.assert_awaited_once_with(keep_registration=restart)


async def test_restart_keeping_registration(main_mod):
    from unittest import mock

    rec = _Recorder(
        config={'mobile_app': {'webhook_id': 'abc'}, 'power_control': dict(_POWER_IDS)},
        ha_client=mock.Mock(close=mock.AsyncMock()),
        camera_pip=mock.Mock(),
    )
    await main_mod.PrismDesktopApp._restart_ha_connections(rec, keep_registration=True)
    assert rec.config['mobile_app'] == {'webhook_id': 'abc'}
    assert rec.config['power_control'] == _POWER_IDS


def test_follow_websocket_url_switches_and_restarts_streams(main_mod):
    from types import SimpleNamespace as NS
    from unittest import mock

    client = main_mod.HAClient('http://a', 't', 'https://b')
    fake = NS(_ha_websocket=NS(active_url='https://b'), ha_client=client, camera_pip=mock.Mock())
    main_mod.PrismDesktopApp._follow_websocket_url(fake)
    main_mod.PrismDesktopApp._follow_websocket_url(fake)
    assert (client.url, client.primary_url) == ('https://b', 'http://a')
    fake.camera_pip.reconnect_all.assert_called_once()
    fake._ha_websocket.active_url = 'http://a'
    main_mod.PrismDesktopApp._follow_websocket_url(fake)
    assert client.url == 'http://a'


async def test_sync_mobile_app_features_starts_and_stops_loops(main_mod):
    for location, metrics, expected in (
        (True, True, ['_start_location_loop', '_start_metrics_loop']),
        (False, False, ['_stop_location_loop', '_stop_metrics_loop']),
    ):
        pushed = []

        async def push(value, pushed=pushed):
            pushed.append(value)

        rec = _Recorder(
            config={'mobile_app': {'location_enabled': location}},
            _metrics_wanted=lambda m=metrics: m,
            _push_sensor_state=push,
        )
        await main_mod.PrismDesktopApp._sync_mobile_app_features(rec)
        assert rec.calls == expected and pushed == [True]


@pytest.mark.parametrize(
    'enabled, shared, for_portal, for_assist_manager',
    [
        (True, False, {'value': 'x'}, {'value': 'x'}),
        (True, True, {'value': 'x'}, {}),  # KDE: the main shortcut's portal session has both
        (False, False, None, {}),
    ],
)
def test_assist_shortcut_is_registered_once_and_only_when_enabled(
    main_mod, enabled, shared, for_portal, for_assist_manager
):
    from unittest import mock

    rec = _Recorder(
        config={'assist': {'enabled': enabled}, 'assist_shortcut': {'value': 'x'}},
        input_manager=mock.Mock(),
        assist_input_manager=mock.Mock(),
    )
    rec.input_manager.registers_assist.return_value = shared
    seen = []
    rec.input_manager.update_shortcut.side_effect = lambda sc: seen.append((sc, rec.input_manager.assist_shortcut))
    main_mod.PrismDesktopApp._update_global_shortcuts(rec, {'value': 's'})
    assert seen == [({'value': 's'}, for_portal)]  # set before the portal session starts
    rec.assist_input_manager.update_shortcut.assert_called_once_with(for_assist_manager)


def test_apply_shortcut_settings_updates_every_shortcut(main_mod):
    rec = _Recorder(config={'shortcut': {'value': 's'}})
    main_mod.PrismDesktopApp._apply_shortcut_settings(rec)
    assert rec.calls == ['_update_global_shortcuts', '_apply_assist_visibility', '_update_button_shortcuts']


def test_adopt_config_reports_glass_ui_switching_on(main_mod):
    from types import SimpleNamespace as NS

    rec = _Recorder(_glass_ui_active=False, config_manager=NS(config=None))
    assert (
        main_mod.PrismDesktopApp._adopt_config(rec, {'appearance': {'glass_ui': True, 'temperature_unit': 'f'}}) is True
    )
    assert rec._glass_ui_active is True and rec._temperature_unit_initialized is True and 'save_config' in rec.calls
    assert main_mod.PrismDesktopApp._adopt_config(rec, {'appearance': {'glass_ui': True}}) is False  # already on


def test_on_command_received_respects_default_off_and_per_command_opt_in(app, main_mod, monkeypatch):
    scheduled = []
    monkeypatch.setattr(main_mod, '_create_task_safe', lambda coro: (scheduled.append(coro), coro.close()))

    # Off by default
    app.on_command_received('command_shutdown', {})
    app.on_command_received('command_unknown', {})
    assert scheduled == []

    # Enable lock only — shutdown still blocked, lock runs
    app.config['power_control'] = {'allow_lock': True}
    app.on_command_received('command_shutdown', {})
    assert scheduled == []
    app.on_command_received('command_lock', {})
    assert len(scheduled) == 1


def test_camera_pip_command_opens_a_remote_window(app, main_mod, monkeypatch):
    monkeypatch.setattr(main_mod, 'parse_power_command', lambda _c: pytest.fail("not a power command"))
    app.on_command_received(' COMMAND_CAMERA_PIP ', {'entity_id': 'camera.front', 'duration': '30'})
    assert app.camera_pip.opened == [('camera.front', '', 30.0, True)]


def test_camera_pip_title_precedence(app):
    app.config['buttons'] = [
        {'type': 'switch', 'entity_id': 'camera.front', 'label': 'Not a camera tile'},
        {'type': 'camera', 'entity_id': 'camera.front', 'label': ' Tile label '},
    ]
    app._available_entities = [{'entity_id': 'camera.front', 'attributes': {'friendly_name': ' From list '}}]
    app.dashboard.entity_states = {'camera.front': {'attributes': {'friendly_name': ' From state '}}}

    def title(**data):
        app.on_command_received('command_camera_pip', {'entity_id': 'camera.front', **data})
        return app.camera_pip.opened[-1][1]

    assert title(title=' Explicit ') == 'Explicit'
    assert title() == 'Tile label'
    app.config['buttons'][1]['label'] = '  '
    assert title() == 'From list'
    app._available_entities = [{'entity_id': 'camera.front', 'attributes': {}}]
    assert title() == 'From state'
    app.dashboard.entity_states = {}
    assert title() == ''
    app.dashboard = None
    assert title() == ''


def test_camera_pip_title_from_a_printer_tile(app):
    app.config['buttons'] = [{'type': '3d_printer', 'printer_camera_entity': 'camera.printer', 'label': 'Printer'}]
    app.on_command_received('command_camera_pip', {'entity_id': 'camera.printer'})
    assert app.camera_pip.opened == [('camera.printer', 'Printer', None, True)]


def test_camera_pip_close_command(app):
    app.on_command_received('command_camera_pip_close', {'entity_id': 'camera.front'})
    assert app.camera_pip.closed == ['camera.front'] and app.camera_pip.closed_all == 0
    app.on_command_received('command_camera_pip_close', {})
    assert app.camera_pip.closed == ['camera.front'] and app.camera_pip.closed_all == 1


@pytest.mark.parametrize(
    'command, data',
    [
        ('command_camera_pip', {}),
        ('command_camera_pip', {'entity_id': 'light.kitchen'}),
        ('command_camera_pip_close', {'entity_id': 'light.kitchen'}),
    ],
)
def test_invalid_camera_pip_commands_are_ignored(app, main_mod, monkeypatch, command, data):
    monkeypatch.setattr(main_mod, 'parse_power_command', lambda _c: pytest.fail("not a power command"))
    app.on_command_received(command, data)
    assert app.camera_pip.opened == [] and app.camera_pip.closed == [] and app.camera_pip.closed_all == 0


def test_orphaned_pips_are_closed_but_remote_ones_stay(app):
    app.config['buttons'] = [{'type': 'camera', 'entity_id': 'camera.tile'}]
    app.camera_pip.entities = ['camera.tile', 'camera.gone', 'camera.remote']
    app.camera_pip.remote = {'camera.remote'}
    app._close_orphaned_pips()
    assert app.camera_pip.closed == ['camera.gone']


async def test_run_power_command_pushes_logged_out_only_for_offline_actions(app, main_mod, monkeypatch):
    pushed = []
    executed = []

    async def fake_push(val):
        pushed.append(val)

    monkeypatch.setattr(app, '_push_sensor_state', fake_push)
    monkeypatch.setattr(main_mod, 'execute_power_action', lambda action: executed.append(action) or (True, ''))
    monkeypatch.setattr(main_mod, '_SHUTDOWN_GRACE', 0)

    await app._run_power_command('lock')
    assert pushed == [] and executed == ['lock']

    await app._run_power_command('shutdown')
    # Prism still running after the grace period: the shutdown was cancelled.
    assert pushed == [False, True] and executed == ['lock', 'shutdown']


async def test_shutdown_waits_the_grace_period_before_reporting_logged_in(app, main_mod, monkeypatch):
    pushed, slept = [], []

    async def fake_push(val):
        pushed.append(val)

    async def fake_sleep(seconds):
        slept.append((seconds, pushed[:]))

    monkeypatch.setattr(app, '_push_sensor_state', fake_push)
    monkeypatch.setattr(main_mod, 'execute_power_action', lambda action: (True, ''))
    monkeypatch.setattr(main_mod.asyncio, 'sleep', fake_sleep)
    await app._run_power_command('restart')
    assert slept == [(main_mod._SHUTDOWN_GRACE, [False])] and pushed == [False, True]


async def test_failed_offline_power_command_reports_the_pc_on_again(app, main_mod, monkeypatch):
    pushed = []

    async def fake_push(val):
        pushed.append(val)

    monkeypatch.setattr(app, '_push_sensor_state', fake_push)
    monkeypatch.setattr(main_mod, 'execute_power_action', lambda action: (False, 'polkit denied'))
    await app._run_power_command('shutdown')
    assert pushed == [False, True]


async def test_sleep_reports_logged_in_again_after_resume(app, main_mod, monkeypatch):
    pushed, waited = [], []

    async def fake_push(val):
        pushed.append(val)

    async def fake_wait():
        waited.append(pushed[:])

    monkeypatch.setattr(app, '_push_sensor_state', fake_push)
    monkeypatch.setattr(app, '_wait_for_resume', fake_wait)
    monkeypatch.setattr(main_mod, 'execute_power_action', lambda action: (True, ''))
    await app._run_power_command('sleep')
    assert waited == [[False]] and pushed == [False, True]


async def test_wait_for_resume_returns_on_a_wall_clock_jump(main_mod, monkeypatch):
    clock = {"wall": 0.0, "mono": 0.0}
    monkeypatch.setattr(main_mod, 'time', SimpleNamespace(time=lambda: clock["wall"], monotonic=lambda: clock["mono"]))

    async def fake_sleep(_s):
        clock["wall"] += 3600  # the event loop froze while the PC slept
        clock["mono"] += 2

    monkeypatch.setattr(main_mod.asyncio, 'sleep', fake_sleep)
    await asyncio.wait_for(main_mod.PrismDesktopApp._wait_for_resume(), 1)
    assert clock["mono"] == 2


async def test_create_power_switch_wires_result_to_settings_and_toast(app, main_mod, monkeypatch):
    from services.power_control import PowerSwitchResult
    from ui import notifications

    res = PowerSwitchResult(ok=True, created=True, entry_id='e1', switch_name='PC', mac='AA:BB:CC:DD:EE:FF')

    async def fake_create(client, cfg, save_fn, mac_address=None):
        return res

    results = []
    toasts = []
    app.ha_client = SimpleNamespace(url='http://ha', token='t')
    app._ha_websocket = None
    app.dashboard.settings_widget = SimpleNamespace(on_power_switch_result=results.append)
    monkeypatch.setattr(main_mod, 'create_ha_power_switch', fake_create)
    monkeypatch.setattr(notifications, 'notify_power_switch_result', lambda dash, r: toasts.append((dash, r)))
    # The buttons are repaired only once the result is shown.
    app._sync_power_buttons.side_effect = lambda **kw: toasts.append('buttons')

    await app._create_power_switch('AA:BB:CC:DD:EE:FF')
    assert results == [res]
    assert toasts == [(app.dashboard, res), 'buttons']
    app._sync_power_buttons.assert_awaited_once_with(refresh=True)


# -- Glass UI ----------------------------------------------------------------


@pytest.mark.parametrize(
    'gnome, platform, was, now, expected',
    [
        # GNOME on XWayland: switching on, or saving again before restarting
        (True, 'xcb', False, True, [('restart', True)]),
        (True, 'xcb', True, True, [('restart', True)]),
        (True, 'xcb', True, False, []),
        (True, 'xcb', False, False, []),
        # GNOME on native Wayland
        (True, 'wayland', True, False, [('restart', False)]),
        (True, 'wayland', False, False, []),
        (True, 'wayland', False, True, [('warning', None)]),
        (True, 'wayland', True, True, []),
        # Windows / macOS
        (False, 'windows', False, True, [('warning', None)]),
        (False, 'windows', True, True, []),
        (False, 'cocoa', True, False, []),
    ],
)
async def test_settings_change_announces_what_glass_ui_needs(
    main_mod, monkeypatch, gnome, platform, was, now, expected
):
    from types import SimpleNamespace as NS
    from unittest.mock import AsyncMock
    import ui.notifications as notes

    seen = []
    monkeypatch.setattr(notes, 'notify_glass_ui_restart', lambda d, enabling=True: seen.append(('restart', enabling)))
    monkeypatch.setattr(notes, 'notify_glass_ui_warning', lambda d: seen.append(('warning', None)))
    monkeypatch.setattr(main_mod, 'is_gnome_glass_supported', lambda: gnome)
    monkeypatch.setattr(main_mod.QGuiApplication, 'platformName', staticmethod(lambda: platform))
    rec = _Recorder(
        _glass_ui_active=was,
        config_manager=NS(config=None),
        dashboard=object(),
        ha_client=NS(url='', primary_url='', fallback_url='', token=''),
        _ws_connected=True,
        theme_manager=NS(set_theme=lambda *_: None),
        _sync_mobile_app_features=AsyncMock(),
        _sync_power_buttons=AsyncMock(),
    )
    rec._adopt_config = lambda cfg: main_mod.PrismDesktopApp._adopt_config(rec, cfg)
    rec._notify_glass_ui_change = lambda *a: main_mod.PrismDesktopApp._notify_glass_ui_change(rec, *a)
    await main_mod.PrismDesktopApp._process_settings_change(rec, {'appearance': {'glass_ui': now}})
    assert seen == expected


def test_glass_notice_without_a_dashboard(main_mod):
    from types import SimpleNamespace as NS

    main_mod.PrismDesktopApp._notify_glass_ui_change(NS(dashboard=None, _glass_ui_active=True), False, True)


@pytest.mark.parametrize('enabling', [True, False])
def test_glass_restart_toast_offers_a_restart(qtbot, monkeypatch, enabling):
    from core.localization_manager import t
    from services import auto_updater
    from ui import notifications

    monkeypatch.setattr(notifications.QTimer, 'singleShot', staticmethod(lambda _ms, fn: fn()))
    shown = []
    dashboard = type('D', (), {'show_toast': lambda self, msg, **kw: shown.append((msg, kw))})()
    notifications.notify_glass_ui_restart(dashboard, enabling=enabling)
    message, fields = shown[0]
    key = 'enable' if enabling else 'disable'
    assert message == t(f'notifications.glass_ui_restart_{key}')
    assert fields['on_action'] is auto_updater.relaunch_app
    assert fields['action_text'] == t('notifications.restart_now')
    assert (fields['duration_ms'], fields['icon'], fields['key']) == (10000, 'restart', 'glass_ui_restart')


def test_tiles_go_offline_only_when_the_connection_stays_away(app, main_mod, monkeypatch):
    shown = []
    app.dashboard = SimpleNamespace(set_connection_lost=shown.append)
    app._ha_websocket = None
    monkeypatch.setattr(main_mod, '_create_task_safe', lambda coro: coro.close())
    timer = app._offline_timer = app._make_offline_timer()

    app.on_ws_disconnected()
    assert timer.isActive() and shown == []  # not yet: it may be back in a second
    app.on_ws_connected()
    assert not timer.isActive() and shown == [False]

    app.on_ws_disconnected()
    timer.setInterval(60_000)  # restarts the countdown, so a second drop must not do it again
    left = timer.remainingTime()
    app.on_ws_disconnected()  # a failed retry
    assert timer.remainingTime() <= left
    timer.timeout.emit()
    assert shown == [False, True]


@pytest.fixture
def signing_in(app, main_mod, monkeypatch):
    """The app before it is connected, with a stand-in for the browser part of the sign-in."""
    app.config['home_assistant'] = {'url': '', 'token': ''}
    app.outcome = ('http://ha:8123', 'long-lived')
    app.opened, app.welcomed, app.dashboard._visible = [], 0, True
    app.dashboard.raise_ = app.dashboard.activateWindow = lambda: None

    async def sign_in(address, open_browser):
        open_browser(f'http://{address}/auth')
        await asyncio.sleep(0)
        if isinstance(app.outcome, Exception):
            raise app.outcome
        return app.outcome

    async def adopt(new_config):
        app._update_connect_screen()

    monkeypatch.setattr(main_mod, 'sign_in', sign_in)
    monkeypatch.setattr(main_mod, 'open_in_browser', app.opened.append)
    monkeypatch.setattr(app, '_process_settings_change', adopt)
    monkeypatch.setattr(app, '_maybe_show_welcome', lambda: setattr(app, 'welcomed', app.welcomed + 1))
    app._update_connect_screen()
    return app


async def test_signing_in_connects_and_then_shows_the_walkthrough(signing_in):
    app = signing_in
    assert not app.dashboard.connect_screen.hidden and app.welcomed == 0
    await app._sign_in('ha')
    assert app.config['home_assistant'] == {'url': 'http://ha:8123', 'token': 'long-lived'}
    assert app.opened == ['http://ha/auth'] and app.dashboard.focus == [True, False]
    assert app.dashboard.connect_screen.hidden and app.welcomed == 1


async def test_saving_settings_after_signing_in_keeps_the_sign_in(signing_in, qtbot):
    app = signing_in
    app.dashboard.settings_widget = settings = SettingsWidget(app.config, ThemeManager())
    qtbot.addWidget(settings)
    await app._sign_in('ha')
    settings.save_settings()
    assert app.config['home_assistant'] == {'url': 'http://ha:8123', 'token': 'long-lived'}


@pytest.mark.parametrize("error,reason", [('timeout', 'timeout'), (None, 'failed')])
async def test_a_failed_sign_in_says_why_and_changes_nothing(signing_in, main_mod, error, reason):
    app = signing_in
    app.outcome = main_mod.SignInError(error) if error else OSError('no port')
    await app._sign_in('ha')
    assert app.dashboard.connect_screen.said == ['waiting', reason] and not app.dashboard.connect_screen.hidden
    assert app.config['home_assistant'] == {'url': '', 'token': ''} and app.dashboard.focus == [True, False]


async def test_a_sign_in_can_be_cancelled(signing_in):
    app = signing_in
    task = asyncio.ensure_future(app._sign_in('ha'))
    await asyncio.sleep(0)
    app._cancel_sign_in()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert app.dashboard.connect_screen.said[-1] == 'ready' and app._sign_in_task is None
    assert app.config['home_assistant']['token'] == '' and app.dashboard.focus == [True, False]


def test_the_walkthrough_waits_for_a_connection(app, main_mod, monkeypatch):
    monkeypatch.setattr(main_mod.sys, 'argv', ['prism'])
    app.dashboard.btn_settings = None  # touching it would fail
    app._maybe_show_welcome()
    assert app.dashboard.focus == []


def test_connecting_keeps_the_grid_size_of_a_new_config(app):
    sizes = []
    app.dashboard.cols, app.dashboard.rows = 6, 2
    app.dashboard.set_cols, app.dashboard.set_rows = sizes.append, sizes.append
    app._apply_layout_settings()
    assert sizes == [2, 6]


@pytest.mark.parametrize("answer,told", [(False, True), (None, False), (True, False)])
def test_a_refused_action_is_said(app, monkeypatch, answer, told):
    from ui import notifications

    labels = []
    monkeypatch.setattr(notifications, 'notify_action_failed', lambda d, label: labels.append(label))

    async def action():
        return answer

    run(app._run_action(action(), {'entity_id': 'light.living_room'}))
    assert labels == (['Living room'] if told else [])
