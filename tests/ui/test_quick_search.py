"""QuickSearchBar: a background entity refresh must not move the selection."""

import pytest

from ui.widgets.quick_search import _ENTITY_ROLE, QuickSearchBar

ENTITIES = [
    {'entity_id': f'light.lamp_{i}', 'state': 'off', 'attributes': {'friendly_name': f'Lamp {i}'}} for i in range(6)
]


@pytest.fixture
def bar(qtbot):
    b = QuickSearchBar()
    qtbot.addWidget(b)
    b.set_entities(ENTITIES)
    b.open()
    return b


def selected_id(bar):
    return bar.results.currentItem().data(_ENTITY_ROLE)['entity_id']


def test_refresh_keeps_the_selected_entity(bar):
    bar._move_selection(2)
    chosen = selected_id(bar)
    bar.set_entities([{'entity_id': 'light.new', 'state': 'on', 'attributes': {'friendly_name': 'A New'}}, *ENTITIES])
    assert selected_id(bar) == chosen


def test_refresh_selects_the_first_row_when_the_entity_is_gone(bar):
    bar._move_selection(2)
    chosen = selected_id(bar)
    bar.set_entities([e for e in ENTITIES if e['entity_id'] != chosen])
    assert bar.results.currentRow() == 0


def test_typing_resets_the_selection(bar):
    bar._move_selection(2)
    bar.input.setText('lamp')
    assert bar.results.currentRow() == 0


def test_scene_and_button_rows_hide_their_timestamp_state(bar):
    from ui.widgets.quick_search import _STATE_ROLE

    bar.set_entities(
        [
            {
                'entity_id': 'scene.movie_night',
                'state': '2026-11-29T20:15:00+00:00',
                'attributes': {'friendly_name': 'Movie Night'},
            },
            {
                'entity_id': 'button.restart_router',
                'state': '2026-11-30T06:30:00+00:00',
                'attributes': {'friendly_name': 'Restart Router'},
            },
            {'entity_id': 'light.desk', 'state': 'on', 'attributes': {'friendly_name': 'Desk'}},
        ]
    )
    states = {
        bar.results.item(i).data(_ENTITY_ROLE)['entity_id']: bar.results.item(i).data(_STATE_ROLE)
        for i in range(bar.results.count())
    }
    assert states == {'scene.movie_night': '', 'button.restart_router': '', 'light.desk': 'on'}
