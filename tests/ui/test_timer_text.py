from datetime import datetime, timedelta, timezone

import pytest

from core.localization_manager import init_localization
from ui.widgets import timer_text

NOW = datetime(2026, 6, 21, 12, 0, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def english():
    init_localization('en')


def active(left: float, duration='0:10:00'):
    return {'duration': duration, 'remaining': duration, 'finishes_at': (NOW + timedelta(seconds=left)).isoformat()}


@pytest.mark.parametrize(
    "state,attrs,time,part",
    [
        ('active', active(300), '5:00', 0.5),
        ('active', active(299.2), '5:00', 0.5),  # like a clock that counts down: 0:00 is when it is over
        ('active', active(-3), '0:00', 0.0),
        ('active', active(5400, '3:00:00'), '1:30:00', 0.5),
        ('paused', {'duration': '0:10:00', 'remaining': '0:02:30'}, '2:30', 0.25),
        ('idle', {'duration': '0:10:00'}, '10:00', None),
        ('active', {'duration': '0:10:00'}, '10:00', None),
        ('unknown', {}, '--', None),
        ('paused', {'duration': '0:00:00', 'remaining': 'x'}, '--', None),
    ],
)
def test_countdown(state, attrs, time, part):
    left = timer_text.countdown(state, attrs, NOW)
    assert (left.time, left.part) == (time, part) and all(left.note)


def test_it_wakes_up_right_after_the_second_that_shows():
    for left, wait in ((300, 1000), (299.2, 200), (0.5, 500)):
        assert timer_text.next_change('active', active(left), NOW) == wait
    for state, attrs in (('active', active(-1)), ('active', {}), ('paused', active(300)), ('idle', {})):
        assert timer_text.next_change(state, attrs, NOW) is None
