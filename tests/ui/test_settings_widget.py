import copy
import sys
from types import SimpleNamespace

import pytest

from ui import settings_widget as sw_mod
from ui.settings_widget import SettingsWidget, _ShortcutRow
from ui.theme_manager import ThemeManager
from core import localization_manager as loc

CONFIG = {
    'home_assistant': {'url': 'http://ha.local:8123', 'token': 'secret-token'},
    'appearance': {
        'theme': 'light',
        'tray_position': 'top',
        'temperature_unit': 'fahrenheit',
        'border_effect': 'Aurora Borealis',
        'button_style': 'Flat',
        'show_dimming': True,
        'refresh_indicators': True,
        'pin_window': True,
        'pages': 2,
        'language': 'en',
    },
    'mobile_app': {
        'send_logged_in': False,
        'send_cpu': True,
        'send_ram': True,
        'send_system': True,
        'send_presence': True,
    },
    'shortcut': {'value': '<ctrl>+<alt>+p'},
    'assist': {'enabled': True, 'show_in_footer': False, 'auto_listen': True},
    'buttons': [
        {
            'type': 'switch',
            'entity_id': 'light.a',
            'row': 0,
            'col': 0,
            'custom_shortcut': {'enabled': True, 'value': '<ctrl>+k'},
        },
        {
            'type': 'switch',
            'entity_id': 'light.b',
            'row': 0,
            'col': 1,
            'custom_shortcut': {'enabled': False, 'value': 'x'},
        },
    ],
}


class FakeInput:
    def __init__(self):
        from PyQt6.QtCore import QObject, pyqtSignal

        class Sig(QObject):
            recorded = pyqtSignal(dict)

        self._sig = Sig()
        self.recorded = self._sig.recorded
        self.calls = []

    def start_recording(self):
        self.calls.append('start')

    def restore_shortcut(self):
        self.calls.append('restore')

    def update_shortcut(self, sc):
        self.calls.append(('update', sc))


@pytest.fixture(autouse=True)
def isolate(monkeypatch):
    monkeypatch.setattr(SettingsWidget, '_trigger_auto_test', lambda self: None)
    monkeypatch.setattr(sw_mod, 'is_kde_wayland_session', lambda: False)
    monkeypatch.setattr(sw_mod, 'is_wayland_session', lambda: False)
    monkeypatch.setattr(sw_mod, 'supports_wayland_global_shortcuts', lambda: False)
    monkeypatch.setattr(SettingsWidget, '_refresh_assist_devices', lambda self: None)
    monkeypatch.setattr(sw_mod, 'detect_mac_address', lambda url='': 'AA:BB:CC:DD:EE:FF')
    monkeypatch.setattr(sw_mod, 'macos_permission_needed', lambda action: None)
    yield
    loc.init_localization('en')


@pytest.fixture
def make(qtbot):
    def _make(config=None, **kw):
        w = SettingsWidget(copy.deepcopy(CONFIG if config is None else config), **kw)
        qtbot.addWidget(w)
        return w

    return _make


def test_load_config_populates_controls(make):
    w = make()
    assert w.url_input.text() == 'http://ha.local:8123' and w.token_input.text() == 'secret-token'
    assert w.theme_combo.currentIndex() == 1 and w.tray_position_combo.currentIndex() == 1
    assert w.temperature_unit_combo.currentIndex() == 1 and w.button_style_combo.currentIndex() == 1
    assert w.border_effect_combo.currentText() == 'Aurora Borealis'
    assert w.show_dimming_check.isChecked() and w.refresh_indicator_check.isChecked() and w.pin_check.isChecked()
    assert w.pages_combo.currentIndex() == 1
    assert not w.send_logged_in_check.isChecked() and w.send_cpu_check.isChecked()
    assert w.shortcut_display.text() == '<ctrl>+<alt>+p'
    assert w.assist_enabled_check.isChecked() and not w.assist_show_footer_check.isChecked()


def test_empty_config_uses_defaults(make):
    w = make({})
    assert w.url_input.text() == '' and w.theme_combo.currentIndex() == 0
    assert w.border_effect_combo.currentText() == 'Rainbow'
    assert w.send_logged_in_check.isChecked() and not w.pin_check.isChecked()


def test_a_newer_border_effect_is_saved_and_shown_again(make):
    w = make()
    w.border_effect_combo.setCurrentText('Silver Thread')
    w.save_settings()
    assert w.config['appearance']['border_effect'] == 'Aurora Borealis'  # for Classic
    assert make(w.config).border_effect_combo.currentText() == 'Silver Thread'


def test_unknown_values_fall_back(make):
    w = make(
        {
            'appearance': {
                'theme': 'neon',
                'border_effect': 'Nope',
                'button_style': 'weird',
                'pages': 99,
                'tray_position': 'left',
            }
        }
    )
    assert w.theme_combo.currentIndex() == 0 and w.tray_position_combo.currentIndex() == 0
    assert w.button_style_combo.currentIndex() == 0
    assert w.pages_combo.currentIndex() == w.pages_combo.count() - 1


def test_save_round_trips_values_and_emits(make, qtbot):
    w = make()
    with qtbot.waitSignal(w.settings_saved) as sig:
        w.save_settings()
    saved = sig.args[0]
    assert saved is w.config
    assert saved['home_assistant'] == {'url': 'http://ha.local:8123', 'token': 'secret-token'}
    ap = saved['appearance']
    assert (ap['theme'], ap['tray_position'], ap['temperature_unit'], ap['button_style']) == (
        'light',
        'top',
        'fahrenheit',
        'Flat',
    )
    assert ap['border_effect'] == 'Aurora Borealis' and ap['pages'] == 2 and ap['pin_window'] is True
    assert saved['mobile_app']['send_logged_in'] is False and saved['mobile_app']['send_cpu'] is True
    assert saved['assist']['enabled'] is True and saved['assist']['show_in_footer'] is False


def test_save_reflects_edits(make, qtbot):
    w = make()
    w.url_input.setText('  http://other:8123  ')
    w.token_input.setText(' tok ')
    w.theme_combo.setCurrentIndex(2)
    w.tray_position_combo.setCurrentIndex(0)
    w.temperature_unit_combo.setCurrentIndex(0)
    w.button_style_combo.setCurrentIndex(0)
    w.pages_combo.setCurrentIndex(0)
    w.send_ram_check.setChecked(False)
    w.assist_auto_listen_check.setChecked(False)
    with qtbot.waitSignal(w.settings_saved) as sig:
        w.save_settings()
    cfg = sig.args[0]
    assert cfg['home_assistant'] == {'url': 'http://other:8123', 'token': 'tok'}
    assert cfg['appearance']['theme'] == 'dark' and cfg['appearance']['pages'] == 1
    assert cfg['appearance']['tray_position'] == 'bottom' and cfg['appearance']['button_style'] == 'Gradient'
    assert cfg['mobile_app']['send_ram'] is False and cfg['assist']['auto_listen'] is False


def test_show_on_startup_defaults_off_and_round_trips(make, qtbot):
    w = make({})
    assert not w.show_on_startup_check.isChecked()
    w.show_on_startup_check.setChecked(True)
    with qtbot.waitSignal(w.settings_saved) as sig:
        w.save_settings()
    assert sig.args[0]['appearance']['show_on_startup'] is True
    assert make(sig.args[0]).show_on_startup_check.isChecked()


def test_save_applies_theme_to_theme_manager(make):
    tm = ThemeManager()
    w = make(theme_manager=tm)
    w.theme_combo.setCurrentIndex(1)
    w.save_settings()
    assert tm.get_effective_theme() == 'light'


def test_language_change_shows_restart_note(make):
    w = make()
    idx = next(i for i, c in enumerate(w._language_codes) if c != 'en')
    w.language_combo.setCurrentIndex(idx)
    assert not w._language_restart_note.isHidden()


def test_save_with_new_language_schedules_restart_toast(make, qtbot, monkeypatch):
    from ui import notifications

    toasts = []
    monkeypatch.setattr(notifications, 'notify_language_restart', lambda win: toasts.append(win))
    w = make()
    other = next(i for i, c in enumerate(w._language_codes) if c != 'en')
    w.language_combo.blockSignals(True)
    w.language_combo.setCurrentIndex(other)
    w.language_combo.blockSignals(False)
    w.save_settings()
    qtbot.waitUntil(lambda: bool(toasts), timeout=3000)


@pytest.mark.skipif(
    not sys.platform.startswith(('win', 'linux')), reason="location setting exists only on Windows and Linux"
)
def test_location_flag_round_trip(make, monkeypatch):
    monkeypatch.setattr(SettingsWidget, '_check_geoclue2_and_setup', lambda self: None)
    w = make({'mobile_app': {'location_enabled': True}})
    assert w.location_check.isChecked()
    w.save_settings()
    assert w.config['mobile_app']['location_enabled'] is True


def test_connection_status_labels(make):
    w = make()
    w._set_conn_status('ok')
    assert 'Connected' in w._conn_status_label.text() and not w._conn_status_label.isHidden()
    w._set_conn_status('error', 'bad token')
    assert 'bad token' in w._conn_status_label.text()
    w._set_conn_status('error')
    assert 'connect' in w._conn_status_label.text()
    w._set_conn_status('checking')
    assert 'Checking' in w._conn_status_label.text()
    w._set_conn_status('idle')
    assert w._conn_status_label.isHidden()


def test_test_complete_updates_status_and_notifies_failure(make, monkeypatch):
    from ui import notifications

    seen = []
    monkeypatch.setattr(notifications, 'notify_connection_test_result', lambda d, ok, msg: seen.append((ok, msg)))

    class Dash:
        pass

    w = make(dashboard=Dash())
    w.on_test_complete(True, 'fine')
    assert seen == []
    w.on_test_complete(False, 'unauthorized')
    assert seen == [(False, 'unauthorized')] and 'unauthorized' in w._conn_status_label.text()


def test_credential_edit_debounces_and_clearing_hides_status(make):
    w = make()
    w._debounce_timer.stop()
    w.url_input.setText('http://x')
    assert w._debounce_timer.isActive()
    w.token_input.setText('')
    assert not w._debounce_timer.isActive() and w._conn_status_label.isHidden()


@pytest.mark.parametrize(
    "raw,expected",
    [
        ('', ''),
        ('<ctrl>+<alt>+p', 'Ctrl+Alt+p'),
        ('<cmd>+<shift>+a', 'Cmd+Shift+a'),
        ('<super>+<f5>', 'Super+f5'),
        ('<meta>+x', 'Meta+x'),
    ],
)
def test_format_shortcut(raw, expected):
    assert SettingsWidget._format_shortcut(raw) == expected


def test_switching_panels_shows_one_and_refreshes_shortcuts(make, qtbot):
    w = make()
    w.show()
    n = len(w._panels)
    assert n >= 3
    with qtbot.waitSignal(w.content_height_changed, timeout=2000):
        w._switch_panel(2)
    assert [p.isVisibleTo(w) for p in w._panels].count(True) == 1
    assert w._active_panel_idx == 2


def test_shortcut_list_contains_only_enabled_assigned_buttons(make):
    w = make()
    w._refresh_button_shortcuts()
    rows = [w._btn_shortcuts_layout.itemAt(i).widget() for i in range(w._btn_shortcuts_layout.count())]
    assert len(rows) == 1 and isinstance(rows[0], _ShortcutRow)
    assert rows[0].btn_cfg['entity_id'] == 'light.a'


def test_shortcut_list_hint_when_none_assigned(make):
    w = make({'buttons': []})
    w._refresh_button_shortcuts()
    assert w._btn_shortcuts_layout.count() == 1


def test_row_buttons_forward_to_open_editor_and_delete_request(make, qtbot):
    w = make()
    w._refresh_button_shortcuts()
    row = w._btn_shortcuts_layout.itemAt(0).widget()
    with qtbot.waitSignal(w.open_button_editor_requested) as s1:
        row.edit_clicked.emit(row.btn_cfg)
    with qtbot.waitSignal(w.request_delete_shortcut) as s2:
        row.delete_clicked.emit(row.btn_cfg)
    assert s1.args[0] is row.btn_cfg and s2.args[0] is row.btn_cfg


def test_apply_shortcut_delete_clears_matching_button_only(make, qtbot):
    w = make()
    w._refresh_button_shortcuts()
    target = w.config['buttons'][0]
    with qtbot.waitSignal(w.shortcut_deleted):
        w.apply_shortcut_delete(dict(target))
    assert target['custom_shortcut'] == {'enabled': False, 'value': ''}
    assert w.config['buttons'][1]['custom_shortcut']['value'] == 'x'
    qtbot.waitUntil(lambda: not w._delete_anims, timeout=3000)


def test_apply_shortcut_delete_unknown_button_just_refreshes(make, qtbot):
    w = make()
    with qtbot.waitSignal(w.shortcut_deleted):
        w.apply_shortcut_delete({'row': 9, 'col': 9})
    assert w.config['buttons'][0]['custom_shortcut']['enabled'] is True


def test_recording_flow_updates_config_and_input_manager(make):
    im = FakeInput()
    w = make(input_manager=im)
    w.record_btn.setEnabled(True)
    w.record_btn.click()
    assert im.calls == ['start'] and w.record_btn.isChecked()
    im.recorded.emit({'value': '<ctrl>+j', 'enabled': True})
    assert w.config['shortcut']['value'] == '<ctrl>+j'
    assert ('update', {'value': '<ctrl>+j', 'enabled': True}) in im.calls
    assert not w.record_btn.isChecked()


def test_recorded_shortcut_ignored_when_not_recording(make):
    im = FakeInput()
    w = make(input_manager=im)
    w.record_btn.setChecked(False)
    before = copy.deepcopy(w.config['shortcut'])
    w.on_shortcut_recorded({'value': 'z'})
    assert w.config['shortcut'] == before and im.calls == []


def test_recording_without_input_manager_unchecks(make):
    w = make()
    w.toggle_recording(True)
    assert not w.record_btn.isChecked()
    w.toggle_assist_recording(True)
    assert not w.assist_record_btn.isChecked()


def test_assist_recording_flow(make):
    im = FakeInput()
    w = make(assist_input_manager=im)
    w.assist_record_btn.setEnabled(True)
    w.assist_record_btn.click()
    assert im.calls == ['start']
    im.recorded.emit({'value': '<alt>+a'})
    assert w.config['assist_shortcut'] == {'value': '<alt>+a'}


def test_kde_wayland_delegates_shortcuts(make, monkeypatch):
    monkeypatch.setattr(sw_mod, 'is_kde_wayland_session', lambda: True)
    monkeypatch.setattr(sw_mod, 'supports_wayland_global_shortcuts', lambda: True)
    monkeypatch.setattr(sw_mod.sys, 'platform', 'linux')
    w = make(input_manager=FakeInput())
    assert w._should_delegate_shortcuts_to_kde() is True
    w.record_btn.setChecked(True)
    w.toggle_recording(True)
    assert not w.record_btn.isChecked()


def test_content_height_positive_and_max_not_smaller(make):
    w = make()
    assert w.get_content_height() > 0
    assert w.get_max_content_height() >= w.get_content_height() - 1


def test_widget_renders(make):
    w = make()
    w.resize(380, 600)
    assert not w.grab().isNull()


def test_cleanup_threads_stops_timers(make):
    w = make()
    w._debounce_timer.start()
    w._poll_timer.start()
    w._cleanup_threads()
    assert not w._debounce_timer.isActive() and not w._poll_timer.isActive()


def test_version_label_toggle(make):
    w = make()
    w._set_version_label_collapsed()
    w._set_version_label_expanded()


def test_power_control_defaults_off_and_round_trips(make, qtbot):
    w = make({})
    assert not w.power_shutdown_check.isChecked()
    assert not w.power_restart_check.isChecked()
    assert not w.power_sleep_check.isChecked()
    assert not w.power_hibernate_check.isChecked()
    assert not w.power_lock_check.isChecked()
    # Detected off the GUI thread, so it arrives a moment later.
    qtbot.waitUntil(lambda: w.power_mac_input.text() == 'AA:BB:CC:DD:EE:FF', timeout=2000)

    w.power_shutdown_check.setChecked(True)
    w.power_lock_check.setChecked(True)
    w.power_mac_input.setText('11:22:33:44:55:66')
    with qtbot.waitSignal(w.settings_saved) as sig:
        w.save_settings()
    pc = sig.args[0]['power_control']
    assert pc['allow_shutdown'] is True
    assert pc['allow_restart'] is False
    assert pc['allow_sleep'] is False
    assert pc['allow_lock'] is True
    assert pc['wol_mac'] == '11:22:33:44:55:66'


def test_detected_mac_never_overwrites_typed_one(make, qtbot, monkeypatch):
    import threading

    import ui.settings_widget as sw_mod

    release = threading.Event()

    def slow_detect(url=''):
        release.wait(2)
        return 'AA:BB:CC:DD:EE:FF'

    monkeypatch.setattr(sw_mod, 'detect_mac_address', slow_detect)
    w = make({})
    assert w.power_mac_input.text() == ''  # load_config didn't wait for the lookup
    w.power_mac_input.setText('11:22:33:44:55:66')
    with qtbot.waitSignal(w._mac_detected):
        release.set()
    assert w.power_mac_input.text() == '11:22:33:44:55:66'


def test_create_power_switch_button_emits_and_handles_results(make, qtbot):
    from services.power_control import PowerSwitchResult

    w = make({})
    w.power_mac_input.setText(' 11:22:33:44:55:66 ')
    with qtbot.waitSignal(w.create_power_switch_requested) as sig:
        w.create_power_switch_btn.click()
    assert sig.args == ['11:22:33:44:55:66']
    assert not w.create_power_switch_btn.isEnabled()

    w.on_power_switch_result(PowerSwitchResult(ok=False, error='Forbidden'))
    assert w.create_power_switch_btn.isEnabled()
    assert not w.power_shutdown_check.isChecked()
    assert 'Forbidden' in w._power_switch_status_label.text()

    w.config.setdefault('power_control', {})['switch_entry_id'] = 'e1'
    w.on_power_switch_result(
        PowerSwitchResult(
            ok=True, created=True, entry_id='e1', switch_name='MyPC', mac='11:22:33:44:55:66', wol_available=True
        )
    )
    assert w.power_shutdown_check.isChecked()
    assert 'MyPC' in w._power_switch_status_label.text()
    assert 'Update' in w.create_power_switch_btn.text()

    w.on_power_switch_result(
        PowerSwitchResult(
            ok=True, updated=True, entry_id='e1', switch_name='MyPC', mac='11:22:33:44:55:66', wol_available=False
        )
    )
    assert 'wake_on_lan' in w._power_switch_status_label.text()


# -- Glass UI ----------------------------------------------------------------


@pytest.fixture
def glass(monkeypatch):
    """Control what the desktop offers and which Qt platform is running."""

    def _set(supported=True, gnome=True, platform='xcb'):
        monkeypatch.setattr(sw_mod, 'is_glass_ui_supported', lambda: supported)
        monkeypatch.setattr(sw_mod, 'is_gnome_glass_supported', lambda: gnome)
        monkeypatch.setattr(sw_mod.QGuiApplication, 'platformName', staticmethod(lambda: platform))

    return _set


def glass_config(enabled):
    config = copy.deepcopy(CONFIG)
    config['appearance']['glass_ui'] = enabled
    return config


@pytest.mark.parametrize('supported', [True, False])
def test_glass_toggle_is_offered_only_where_supported(make, glass, supported):
    glass(supported=supported, gnome=supported)
    w = make(glass_config(True))
    assert w.glass_ui_check.isHidden() is not supported
    assert w.glass_ui_check.isChecked() is supported
    w.save_settings()
    assert w.config['appearance']['glass_ui'] is supported


@pytest.mark.parametrize(
    'platform, enabled, note',
    [
        ('xcb', False, False),
        ('xcb', True, True),
        ('wayland', True, False),
        ('wayland', False, True),
    ],
)
def test_glass_restart_note_follows_the_running_platform(make, glass, platform, enabled, note):
    glass(platform=platform)
    w = make(glass_config(enabled))
    assert w._glass_restart_note.isHidden() is not note
    w.glass_ui_check.setChecked(not enabled)
    assert w._glass_restart_note.isHidden() is note


def test_glass_restart_note_stays_hidden_off_gnome(make, glass):
    glass(gnome=False, platform='windows')
    w = make(glass_config(False))
    w.glass_ui_check.setChecked(True)
    assert w._glass_restart_note.isHidden()


def test_glass_restart_note_asks_for_a_new_height(make, glass, qtbot):
    glass()
    w = make(glass_config(False))
    qtbot.wait(10)
    with qtbot.waitSignal(w.content_height_changed, timeout=1000):
        w.glass_ui_check.setChecked(True)


def test_max_height_reserves_room_for_the_glass_note(make, glass):
    glass(gnome=False)
    without = make(glass_config(False))
    without._switch_panel(1)
    plain = without.get_content_height()
    glass()
    w = make(glass_config(False))
    w._switch_panel(1)
    reserved = w.get_max_content_height()
    assert w._glass_restart_note.isHidden()
    w.glass_ui_check.setChecked(True)
    w._set_glass_note_visible(True)
    with_note = w.get_content_height()
    assert with_note > plain and reserved >= with_note


def test_fallback_url_is_saved_only_when_filled_in(make):
    w = make()
    w.fallback_url_input.setText('  https://remote.example  ')
    w.save_settings()
    assert w.config['home_assistant']['fallback_url'] == 'https://remote.example'
    w.load_config()
    assert w.fallback_url_input.text() == 'https://remote.example'
    w.fallback_url_input.setText('')
    w.save_settings()
    assert 'fallback_url' not in w.config['home_assistant']


def _fake_macos(monkeypatch, granted):
    import ui.settings_widget as sw_mod

    asked = []
    needs = {'shutdown': 'automation', 'restart': 'automation', 'lock': 'accessibility'}
    monkeypatch.setattr(sw_mod, 'macos_permission_needed', lambda action: needs.get(action))

    def request(permission):
        asked.append(permission)
        return (granted, '' if granted else '-1743')

    monkeypatch.setattr(sw_mod, 'request_macos_permission', request)
    return asked


def test_clicking_a_power_toggle_on_asks_macos_for_permission(make, qtbot, monkeypatch):
    asked = _fake_macos(monkeypatch, granted=False)
    w = make({'power_control': {'allow_shutdown': True, 'allow_lock': True}})
    assert asked == []  # load_config's setChecked never asks
    w.show()

    with qtbot.waitSignal(w._macos_permission_checked):
        w.power_restart_check.click()
    assert asked == ['automation']
    assert 'Automation' in w._power_cmd_status_label.text()
    assert not w._power_cmd_status_label.isHidden()

    w.power_restart_check.click()  # turning it off asks nothing
    w.power_sleep_check.click()  # sleep needs no permission
    assert asked == ['automation']


def test_granted_macos_permission_hides_the_status(make, qtbot, monkeypatch):
    asked = _fake_macos(monkeypatch, granted=True)
    w = make({})
    w.show()
    with qtbot.waitSignal(w._macos_permission_checked):
        w.power_lock_check.click()
    assert asked == ['accessibility']
    assert w._power_cmd_status_label.isHidden()


def test_created_switch_asks_macos_for_shutdown_permission(make, qtbot, monkeypatch):
    from services.power_control import PowerSwitchResult

    asked = _fake_macos(monkeypatch, granted=True)
    w = make({})
    with qtbot.waitSignal(w._macos_permission_checked):
        w.on_power_switch_result(PowerSwitchResult(ok=True, created=True, switch_name='PC', mac='AA:BB:CC:DD:EE:FF'))
    assert asked == ['automation']


def test_unsupported_hibernate_row_is_hidden(make, monkeypatch):
    import ui.settings_widget as sw_mod

    monkeypatch.setattr(sw_mod, 'is_action_supported', lambda action: action != 'hibernate')
    w = make({})
    assert w.power_hibernate_check.isHidden()
    assert not w.power_lock_check.isHidden()


def test_recorded_shortcut_is_saved_at_once(make, qtbot):
    saves = []
    w = make()
    w.dashboard = SimpleNamespace(save_config_requested=SimpleNamespace(emit=lambda: saves.append(dict(w.config))))
    w._store_shortcut('assist_shortcut', {'value': '<alt>+a'})
    assert saves[0]['assist_shortcut'] == {'value': '<alt>+a'}
    w.load_config()  # what leaving Settings does
    assert w.config['assist_shortcut'] == {'value': '<alt>+a'}
