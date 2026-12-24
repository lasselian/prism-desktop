"""The notice drawer: the dashboard grows to show a notice and shrinks back.

The core property: a notice must never leave the window a different size or
place than the same sequence of actions without one. Checked for every way
the dashboard resizes itself, at every stage of the drawer's animation, for
both tray anchors.
"""

import pytest
from PyQt6.QtCore import QRect

from ui.dashboard import Dashboard
from ui.theme_manager import ThemeManager
from ui.widgets.notification_pill import Notice

BUTTONS = [
    {"type": "switch", "entity_id": f"light.l{i}", "label": f"L{i}", "row": i // 4, "col": i % 4} for i in range(6)
]


def _geo(d):
    return (d.x(), d.y(), d.width(), d.height())


def _settled(d):
    nc = d.notice_center
    pill = nc.pill
    pill_moving = pill.isVisible() and (
        pill._reveal_anim.state() != pill._reveal_anim.State.Stopped
        or pill._slide_anim.state() != pill._slide_anim.State.Stopped
    )
    return (
        not d._window_busy()
        and not nc.drawer.moving
        and nc._ride is None
        and not nc._pump_timer.isActive()
        and not pill_moving
    )


def settle(d, qtbot):
    qtbot.waitUntil(lambda: _settled(d), timeout=6000)
    qtbot.wait(30)
    qtbot.waitUntil(lambda: _settled(d), timeout=6000)


@pytest.fixture(params=["top", "bottom"])
def anchor(request):
    return request.param


@pytest.fixture
def make(qtbot, anchor):
    made = []

    def _make(room=True):
        cfg = {"appearance": {"pin_window": True}, "assist": {"enabled": True}}
        d = Dashboard(cfg, ThemeManager(), None, "1.0", rows=2, cols=4)
        qtbot.addWidget(d)
        d._is_top_anchored = lambda: anchor == "top"
        d.set_buttons([dict(b) for b in BUTTONS], {"pages": 1})
        if room:
            d.notice_center.drawer.room_for = lambda h: True
        else:
            d.notice_center.drawer.room_for = lambda h: False
        d._init_settings_widget(cfg, input_manager=None)
        d.show_near_tray()
        settle(d, qtbot)
        made.append(d)
        return d

    yield _make
    for d in made:
        d.hide()


def dismiss_all(d, qtbot):
    """Close whatever notice is up (and anything queued behind it) and wait for the drawer to close."""
    nc = d.notice_center
    for _ in range(10):
        settle(d, qtbot)
        cur = nc.current
        if cur is None and not nc.queued:
            break
        if cur is not None:
            button = nc.pill.cancel_button if cur.is_confirm else nc.pill.close_button
            button.click()
    settle(d, qtbot)
    assert nc.current is None and not nc.queued
    assert nc.drawer.height == 0, "drawer left open with nothing in it"


def sticky(d, message="Updated to Prism Desktop 1.8.1"):
    d.notify(Notice(message, kind="success", duration_ms=0))


# ── Basic open / close ──────────────────────────────────────────────────────


def test_opening_grows_the_window_away_from_the_tray(make, qtbot, anchor):
    d = make()
    x, y, w, h = _geo(d)
    sticky(d)
    settle(d, qtbot)
    nc = d.notice_center
    drawer_h = nc.drawer.height
    assert drawer_h == nc.pill.height() + nc.DRAWER_MARGIN
    assert d.height() == h + drawer_h and d.width() == w and d.x() == x
    if anchor == "top":
        assert d.y() == y, "top edge moved"
    else:
        assert d.y() + d.height() == y + h, "bottom edge moved"
    holder = nc.pill.parentWidget()
    assert holder.geometry().contains(
        QRect(nc.pill.mapTo(d, nc.pill.rect().topLeft()), nc.pill.size())
    ), "pill still clipped after opening"
    assert nc.pill.get_reveal() == pytest.approx(1.0)
    assert d.container.geometry().contains(QRect(nc.pill.mapTo(d, nc.pill.rect().topLeft()), nc.pill.size()))


def test_content_does_not_move_on_screen_while_the_drawer_opens(make, qtbot, anchor):
    d = make()
    footer_screen_y = d.footer_widget.mapToGlobal(d.footer_widget.rect().topLeft()).y()
    grid_screen_y = d.grid_widget.mapToGlobal(d.grid_widget.rect().topLeft()).y()
    seen = []
    d.notice_center.drawer.changed.connect(
        lambda h: seen.append(
            (
                d.footer_widget.mapToGlobal(d.footer_widget.rect().topLeft()).y(),
                d.grid_widget.mapToGlobal(d.grid_widget.rect().topLeft()).y(),
            )
        )
    )
    sticky(d)
    settle(d, qtbot)
    assert len(seen) > 3, "drawer opened without animating"
    assert all(g == grid_screen_y for _, g in seen), "grid moved while the drawer opened"
    if anchor == "top":
        assert all(f == footer_screen_y for f, _ in seen), "footer moved while the drawer opened"


def test_pill_never_draws_outside_the_container(make, qtbot, anchor):
    d = make()
    nc = d.notice_center
    bad = []

    def check(_h):
        pill = nc.pill
        if not pill.isVisible() or pill.get_reveal() <= 0.0:
            return
        # What can be seen of the pill: its rect clipped by its holder, in dashboard coordinates.
        holder = pill.parentWidget()
        shown = QRect(pill.mapTo(d, pill.rect().topLeft()), pill.size()).intersected(holder.geometry())
        if shown.isEmpty():
            return
        if not d.container.geometry().contains(shown):
            bad.append((shown, d.container.geometry()))
        if anchor == "top":
            footer_bottom = d.footer_widget.mapTo(d, d.footer_widget.rect().bottomLeft()).y()
            if shown.top() <= footer_bottom - 12:
                bad.append(("over footer", shown, footer_bottom))

    nc.drawer.changed.connect(check)
    sticky(d)
    settle(d, qtbot)
    nc.pill.close_button.click()
    settle(d, qtbot)
    assert not bad, bad[:3]


def test_animation_is_monotonic_and_ends_exactly(make, qtbot, anchor):
    d = make()
    nc = d.notice_center
    opening, closing = [], []
    nc.drawer.changed.connect(lambda h: (closing if nc._ride == "close" else opening).append(h))
    sticky(d)
    settle(d, qtbot)
    target = nc.drawer.height
    nc.pill.close_button.click()
    settle(d, qtbot)
    assert opening == sorted(opening) and opening[-1] == target
    assert closing == sorted(closing, reverse=True) and closing[-1] == 0


def test_dismiss_restores_the_exact_geometry(make, qtbot, anchor):
    d = make()
    before = _geo(d)
    sticky(d)
    settle(d, qtbot)
    dismiss_all(d, qtbot)
    assert _geo(d) == before


def test_back_to_back_notices_keep_the_drawer_out(make, qtbot, anchor):
    d = make()
    nc = d.notice_center
    sticky(d, "first")
    settle(d, qtbot)
    sticky(d, "second")
    heights = []
    nc.drawer.changed.connect(heights.append)
    nc.pill.close_button.click()
    qtbot.waitUntil(lambda: nc.current is not None and nc.current.message == "second", timeout=3000)
    settle(d, qtbot)
    assert all(h > 0 for h in heights), "drawer closed between two queued notices"
    assert nc.pill.get_reveal() == pytest.approx(1.0)


def test_taller_message_resizes_the_open_drawer(make, qtbot, anchor):
    d = make()
    nc = d.notice_center
    d.notify(Notice("short", duration_ms=0, key="k"))
    settle(d, qtbot)
    one_line = nc.drawer.height
    d.notify(Notice("a much longer message " * 12, duration_ms=0, key="k"))
    settle(d, qtbot)
    assert nc.drawer.height > one_line
    assert nc.drawer.height == nc.pill.height() + nc.DRAWER_MARGIN
    dismiss_all(d, qtbot)


def test_no_room_floats_over_the_content(make, qtbot, anchor):
    d = make(room=False)
    before = _geo(d)
    sticky(d)
    settle(d, qtbot)
    nc = d.notice_center
    assert nc._mode == "float" and nc.drawer.height == 0
    assert _geo(d) == before
    dismiss_all(d, qtbot)
    assert _geo(d) == before


def test_assist_measures_its_ceiling_without_the_drawer(make, qtbot, anchor):
    d = make()
    base = d.height()
    sticky(d)
    settle(d, qtbot)
    d.open_assist_overlay(instant=True)
    assert d._assist_ceiling_height == base
    assert d.notice_center.drawer.height == 0 and not d.notice_center.pill.isVisible()


def test_hidden_dashboard_reopens_at_normal_size(make, qtbot, anchor):
    d = make()
    base_h = d.height()
    sticky(d)
    settle(d, qtbot)
    d.hide()
    assert d.height() == base_h and d.notice_center.drawer.height == 0
    d.show_near_tray()
    settle(d, qtbot)
    assert d.notice_center.current is not None, "unread notice not shown again"
    dismiss_all(d, qtbot)
    assert d.height() == base_h


# ── Differential matrix ─────────────────────────────────────────────────────


def _settings_roundtrip(d, qtbot):
    d.show_settings()
    settle(d, qtbot)
    d.hide_settings()


def _rows_up(d, qtbot):
    d.set_rows(d._rows + 1)


def _rows_down(d, qtbot):
    d.set_rows(d._rows - 1)


def _cols_up(d, qtbot):
    d.set_cols(d._cols + 1)


def _hide_and_show(d, qtbot):
    d.hide()
    d.show_near_tray()


def _toggle_mid_close(d, qtbot):
    d.close_animated()
    qtbot.wait(60)
    d.show_near_tray()


def _settings_panel_switch(d, qtbot):
    d.show_settings()
    settle(d, qtbot)
    for idx in (1, 2, 0):
        d.settings_widget._switch_panel(idx)
        qtbot.wait(40)
        settle(d, qtbot)
    d.hide_settings()


def _button_editor(d, qtbot):
    d.show_edit_button(0, dict(BUTTONS[0]))
    settle(d, qtbot)
    d.transition_to('grid')


def _assist_round_trip(d, qtbot):
    d.open_assist_overlay(instant=True)
    qtbot.wait(400)  # Assist keeps the window busy until it closes
    d.assist_overlay.hide()
    d.restore_grid_size()


PATHS = {
    "settings": _settings_roundtrip,
    "rows+1": _rows_up,
    "rows-1": _rows_down,
    "cols+1": _cols_up,
    "hide/show": _hide_and_show,
    "toggle-mid-close": _toggle_mid_close,
    "settings-panels": _settings_panel_switch,
    "button-editor": _button_editor,
    "assist": _assist_round_trip,
}
STATES = ["opening", "open", "closing"]


def _drive(d, qtbot, path, state):
    nc = d.notice_center
    if state == "opening":
        sticky(d)
        qtbot.waitUntil(lambda: 0 < nc.drawer.height, timeout=3000)
    elif state == "open":
        sticky(d)
        settle(d, qtbot)
    elif state == "closing":
        sticky(d)
        settle(d, qtbot)
        nc.pill.close_button.click()
        qtbot.waitUntil(lambda: 0 < nc.drawer.height < nc._ride_h, timeout=3000)
    PATHS[path](d, qtbot)
    settle(d, qtbot)
    if nc.current is not None:
        # While a notice is up, the window is exactly the content plus the drawer.
        assert nc.drawer.slot.height() == nc.drawer.height
    dismiss_all(d, qtbot)


@pytest.mark.parametrize("path", list(PATHS))
@pytest.mark.parametrize("state", STATES)
def test_a_notice_never_changes_where_the_window_ends_up(make, qtbot, anchor, path, state):
    plain = make()
    PATHS[path](plain, qtbot)
    settle(plain, qtbot)
    expected = _geo(plain)
    plain_grid = plain.grid_widget.size()

    d = make()
    _drive(d, qtbot, path, state)
    assert _geo(d) == expected, f"{path} with the drawer {state}: {_geo(d)} != {expected}"
    assert d.grid_widget.size() == plain_grid
    assert d.notice_center.drawer.slot.height() == 0


def test_view_change_drops_an_urgent_question_without_a_jump(make, qtbot, anchor):
    d = make()
    nc = d.notice_center
    d.show_confirm("Move as 1×1?", urgent=True)
    settle(d, qtbot)
    heights = []
    d._animation_timer.timeout.connect(lambda: heights.append(d.height()))
    start = d.height()
    d.show_settings()
    settle(d, qtbot)
    assert nc.current is None and nc.drawer.height == 0
    # The settings morph runs straight from the drawer-inclusive height to its target:
    # no instant shrink (or grow) before it starts, no reversal along the way.
    final = d.height()
    path = [start] + heights
    steps = [b - a for a, b in zip(path, path[1:], strict=False)]
    assert heights, "no morph frames"
    assert all(s >= 0 for s in steps) or all(s <= 0 for s in steps), path
    assert min(start, final) <= heights[0] <= max(start, final)


def test_rows_drag_math_ignores_the_drawer(make, qtbot, anchor):
    d = make()
    rows = d._rows
    base = d.height()
    sticky(d)
    settle(d, qtbot)
    assert d._get_rows_at_height(d.height()) == rows
    assert d._get_rows_at_height(base + d.notice_center.drawer.height) == rows


def test_slot_is_docked_on_the_far_side(make, qtbot, anchor):
    d = make()
    sticky(d)
    settle(d, qtbot)
    slot = d.notice_center.drawer.slot
    layout = d.content_layout
    index = layout.indexOf(slot)
    if anchor == "top":
        assert index == layout.count() - 1
    else:
        assert index == 0
    assert isinstance(d.notice_center.drawer.slot_rect(), QRect)


# ── Interruptions ───────────────────────────────────────────────────────────


def test_dismiss_mid_open_fades_out_without_a_flash(make, qtbot, anchor):
    d = make()
    nc = d.notice_center
    sticky(d)
    qtbot.waitUntil(lambda: nc.drawer.height >= 25, timeout=3000)
    reveal_then = nc.pill.get_reveal()
    reveals = []
    nc.drawer.changed.connect(lambda h: reveals.append(nc.pill.get_reveal()))
    nc.pill.close_button.click()
    settle(d, qtbot)
    assert reveals and max(reveals) <= reveal_then + 0.05, (reveal_then, reveals[:5])
    assert nc.drawer.height == 0


def test_notice_arriving_mid_close_turns_the_drawer_around(make, qtbot, anchor):
    d = make()
    nc = d.notice_center
    before = _geo(d)
    sticky(d, "first")
    settle(d, qtbot)
    nc.pill.close_button.click()
    qtbot.waitUntil(lambda: 0 < nc.drawer.height < 40, timeout=3000)
    lowest = nc.drawer.height
    sticky(d, "second")
    settle(d, qtbot)
    assert nc.current is not None and nc.current.message == "second"
    assert nc.drawer.height == nc.pill.height() + nc.DRAWER_MARGIN
    assert nc.pill.get_reveal() == pytest.approx(1.0)
    assert lowest > 0
    dismiss_all(d, qtbot)
    assert _geo(d) == before


def test_urgent_notice_over_an_open_drawer(make, qtbot, anchor):
    d = make()
    nc = d.notice_center
    sticky(d, "background")
    settle(d, qtbot)
    d.show_toast("Page 2 is full", urgent=True, duration_ms=0)
    settle(d, qtbot)
    assert nc.current.message == "Page 2 is full"
    assert [n.message for n in nc.queued] == ["background"]
    dismiss_all(d, qtbot)


def test_message_rewraps_when_settings_changes_the_width(make, qtbot, anchor):
    d = make()
    nc = d.notice_center
    d.notify(Notice("a long message that wraps differently at different widths " * 4, duration_ms=0))
    settle(d, qtbot)
    for step in (d.show_settings, d.hide_settings):
        step()
        settle(d, qtbot)
        assert nc.drawer.height == nc.pill.height() + nc.DRAWER_MARGIN, step.__name__
        holder = nc.pill.parentWidget()
        assert holder.geometry().contains(QRect(nc.pill.mapTo(d, nc.pill.rect().topLeft()), nc.pill.size()))
    dismiss_all(d, qtbot)


def test_open_tile_panel_keeps_the_content_still(make, qtbot, anchor, monkeypatch):
    d = make()
    nc = d.notice_center
    monkeypatch.setattr(d.overlay_manager, "any_overlay_open", lambda: True)
    before = _geo(d)
    sticky(d)
    settle(d, qtbot)
    if anchor == "top":
        assert nc._mode == "drawer"  # the drawer grows below; nothing inside the window moves
    else:
        assert nc._mode == "float" and _geo(d) == before
    dismiss_all(d, qtbot)
    assert _geo(d) == before


def test_a_notice_leaves_the_open_card_alone(make, qtbot, anchor):
    d = make()
    button = d.buttons[0]
    d.overlay_manager.start_dimmer(
        button.slot, QRect(button.mapToGlobal(button.rect().topLeft()), button.size()), button.config
    )
    card = d.overlay_manager.dimmer_overlay
    assert card.isVisible()
    sticky(d)
    settle(d, qtbot)
    dismiss_all(d, qtbot)
    assert card.isVisible() and not card._is_closing


def test_drawer_that_cannot_open_falls_back_to_floating(make, qtbot, anchor, monkeypatch):
    d = make()
    nc = d.notice_center
    monkeypatch.setattr(nc, "DRAWER_WAIT_MS", 200)
    d._is_resizing_window = True  # a drag that never ends
    sticky(d)
    qtbot.waitUntil(lambda: nc._mode == "float", timeout=2000)
    assert nc.pill.isVisible() and nc.drawer.height == 0
    d._is_resizing_window = False
    dismiss_all(d, qtbot)


def test_rows_or_cols_changed_in_settings_do_not_block_notices(make, qtbot, anchor):
    d = make()
    nc = d.notice_center
    d.show_settings()
    settle(d, qtbot)
    d.set_cols(d._cols + 1)  # deferred until Settings closes
    d.set_rows(d._rows + 1)
    sticky(d)
    settle(d, qtbot)
    assert nc._mode == "drawer" and nc.drawer.height > 0
    dismiss_all(d, qtbot)
