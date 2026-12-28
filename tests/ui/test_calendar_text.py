import json
import re
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from core.localization_manager import init_localization
from ui.widgets import calendar_text, tile_text
from ui.widgets.calendar_text import agenda, day_line, parse_events

MONDAY = date(2026, 12, 28)
CAN_SET_ZONE = hasattr(time, 'tzset')  # not on Windows


@pytest.fixture(autouse=True)
def danish_time(monkeypatch):
    """An hour ahead of UTC in winter, two in summer; clock times as 14:30, whatever the computer's own are."""
    if CAN_SET_ZONE:
        monkeypatch.setenv('TZ', 'CET-1CEST,M3.5.0,M10.5.0/3')
        time.tzset()
    for module in (tile_text, calendar_text):
        monkeypatch.setattr(module, 'clock', lambda local: local.strftime('%H:%M'))
    init_localization('en')
    yield
    monkeypatch.undo()
    if CAN_SET_ZONE:
        time.tzset()


def at(text='12:00', day=0) -> datetime:
    return datetime.fromisoformat(f'{MONDAY + timedelta(days=day)}T{text}').astimezone()


def timed(title, start, end, day=0, days=0):
    """As Home Assistant sends it."""
    return {'summary': title, 'start': at(start, day).isoformat(), 'end': at(end, day + days).isoformat()}


def whole_days(title, day=0, days=1):
    first = MONDAY + timedelta(days=day)
    return {'summary': title, 'start': first.isoformat(), 'end': (first + timedelta(days=days)).isoformat()}


def tile(entries, now='12:00', day=0):
    return calendar_text.tile_text(parse_events(entries), at(now, day))


def card(entries, now='12:00', day=0):
    return agenda(parse_events(entries), at(now, day))


# --- what Home Assistant sends ---


def test_a_timed_event_is_in_local_time():
    (event,) = parse_events([timed('Dentist', '14:30', '15:15')])
    assert (event.title, event.all_day) == ('Dentist', False)
    assert (event.start, event.end) == (at('14:30'), at('15:15'))


@pytest.mark.skipif(not CAN_SET_ZONE, reason="the time zone can't be set")
@pytest.mark.parametrize(
    "start,local",
    [
        ('2026-12-28T14:30:00+01:00', '2026-12-28 14:30'),
        ('2026-12-28T13:30:00+00:00', '2026-12-28 14:30'),
        ('2026-12-28T13:30:00Z', '2026-12-28 14:30'),
        ('2026-12-28T19:30:00-05:00', '2026-12-29 01:30'),  # already the next day here
        ('2026-12-28T00:30:00+09:00', '2026-12-27 16:30'),
        ('2026-07-01T12:00:00+00:00', '2026-07-01 14:00'),  # summer time
    ],
)
def test_times_of_another_time_zone(start, local):
    (event,) = parse_events([{'summary': 'x', 'start': start, 'end': start}])
    assert f'{event.start:%Y-%m-%d %H:%M}' == local


def test_whole_days_are_the_same_days_in_every_time_zone():
    (event,) = parse_events([whole_days('Holiday', days=3)])
    assert event.all_day and (event.start, event.end) == (at('00:00'), at('00:00', 3))


@pytest.mark.parametrize("nothing", [None, [], [{}], [None], ['x'], [{'start': '2026-12-28'}]])
def test_nothing_to_read(nothing):
    assert parse_events(nothing) == []


@pytest.mark.parametrize("start", [None, '', 'soon', 5, {'date': '2026-12-28'}, '2026-13-41'])
def test_an_event_that_cannot_be_read_does_not_take_the_others_with_it(start):
    bad = {'summary': 'Bad', 'start': start, 'end': '2026-12-28'}
    assert [event.title for event in parse_events([bad, whole_days('Good')])] == ['Good']


@pytest.mark.parametrize("summary,title", [(None, ''), ('', ''), ('  Paper\n bin ', 'Paper bin')])
def test_titles_are_one_line(summary, title):
    assert parse_events([{**whole_days(''), 'summary': summary}])[0].title == title


# --- the tile ---


def test_an_event_later_today():
    text = tile([timed('Dinner', '18:00', '21:00'), timed('Dentist', '14:30', '15:15')])
    assert not text.is_on
    assert (text.short, text.long) == (('14:30',), '14:30 Dentist')
    assert text.large == ('14:30', 'Dentist', 'Then 18:00 Dinner')


@pytest.mark.parametrize("now,on", [('14:29', False), ('14:30', True), ('15:14', True), ('15:15', False)])
def test_a_tile_is_on_from_the_start_up_to_the_end(now, on):
    text = tile([timed('Dentist', '14:30', '15:15')], now)
    assert text.is_on is on
    if on:
        assert (text.short[0], text.long) == ('Until 15:15', 'Dentist until 15:15')
        assert text.large == ('Now', 'Dentist', 'Until 15:15')


def test_whole_days_never_colour_the_tile_and_give_way_to_a_time():
    holiday = whole_days("New Year's Eve")
    text = tile([holiday])
    assert not text.is_on
    assert (text.short, text.long) == (('Today',), "Today: New Year's Eve")
    assert text.large == ('Today', "New Year's Eve", '')
    text = tile([holiday, timed('Party', '19:00', '23:00')])
    assert text.long == '19:00 Party'
    assert text.large == ('19:00', 'Party', "All day: New Year's Eve")


def test_events_of_other_days():
    swimming, service = timed('Swimming', '09:00', '10:00', day=1), timed('Service', '16:45', '17:30', day=2)
    text = tile([service, swimming, whole_days('Paper bin', day=1)])
    assert (text.short, text.long) == (('Tomorrow',), 'Tomorrow 09:00 Swimming')
    assert text.large == ('Tomorrow', '09:00 Swimming', 'All day: Paper bin')
    text = tile([service])
    assert (text.short, text.long, text.large) == (('Wed 30',), 'Wed 30 16:45 Service', ('Wed 30', '16:45 Service', ''))


def test_of_overlapping_events_the_first_to_end_is_shown():
    events = [timed('Conference', '09:00', '17:00'), timed('Call', '11:30', '12:30'), timed('Lunch', '12:00', '13:00')]
    assert tile(events, '12:10').long == 'Call until 12:30'
    assert tile(events, '12:40').long == 'Lunch until 13:00'
    assert tile(events, '14:00').long == 'Conference until 17:00'


def test_an_event_over_midnight():
    train = [timed('Night train', '22:00', '07:00', days=1)]
    assert tile(train).long == '22:00 Night train'
    assert tile(train, '23:59').long == 'Night train until 07:00'
    assert tile(train, '00:00', day=1).long == 'Night train until 07:00'
    assert not tile(train, '07:00', day=1).is_on


def test_an_end_more_than_a_day_away_is_a_day():
    assert tile([timed('Conference', '09:00', '16:00', days=2)]).long == 'Conference until Wed 30'


def test_empty_and_not_known_are_not_the_same():
    empty, unknown = tile([]), calendar_text.tile_text(None, at())
    assert (empty.short, empty.long, empty.large) == (('Free',), 'Nothing planned', ('Free', '', 'Nothing planned'))
    assert (unknown.short, unknown.long, unknown.large) == (('--',), '--', ('', '', '--'))
    assert tile([timed('Over', '09:00', '10:00')]) == empty


def test_an_event_without_a_length_is_there_until_it_starts():
    reminder = [timed('Reminder', '17:00', '17:00')]
    assert tile(reminder, '17:00').long == '17:00 Reminder'
    assert tile(reminder, '17:01').long == 'Nothing planned'
    assert card(reminder) == [('Today', [('Reminder', '17:00')])]


# --- the card ---


def test_the_card_is_a_list_of_days():
    events = [
        timed('Service', '16:45', '17:30', day=2),
        timed('Dinner', '18:00', '21:00'),
        timed('Over', '09:00', '10:00'),
        timed('Swimming', '09:00', '10:00', day=1),
        whole_days('Paper bin', day=1),
    ]
    assert card(events) == [
        ('Today', [('Dinner', '18:00 – 21:00')]),
        ('Tomorrow', [('Paper bin', 'All day'), ('Swimming', '09:00 – 10:00')]),
        ('Wed 30', [('Service', '16:45 – 17:30')]),
    ]
    assert card([]) == []


def test_an_event_of_several_days_is_listed_once():
    holiday, train = whole_days('Holiday', day=-3, days=9), timed('Night train', '22:00', '07:00', days=1)
    assert card([train, holiday]) == [('Today', [('Holiday', 'Until Sat 2'), ('Night train', '22:00 – 07:00')])]
    assert card([train, holiday], '01:00', day=1) == [
        ('Today', [('Holiday', 'Until Sat 2'), ('Night train', 'Until 07:00')])
    ]
    assert card([holiday], day=5) == [('Today', [('Holiday', 'All day')])]  # the last of them
    assert card([holiday], '00:00', day=6) == []


def test_day_names_and_the_date_are_in_the_apps_language():
    assert calendar_text.full_date(at()) == 'Monday 28 December'
    init_localization('da')
    assert calendar_text.full_date(at()) == 'Mandag 28. december'
    assert card([timed('Bil', '16:45', '17:30', day=2)])[0][0] == 'Ons 30.'


def test_every_language_has_the_places_that_are_filled_in():
    folder = Path(__file__).parents[2] / 'translations'

    def places(path):
        texts = json.loads(path.read_text(encoding='utf-8'))
        return {key: set(re.findall(r'{\w+}', texts[key])) for key in texts if key.startswith('calendar.')}

    for path in folder.glob('*.json'):
        assert places(path) == places(folder / 'en.json'), path.name


# --- the line of a day ---


def test_day_line_has_todays_timed_events():
    events = [
        timed('Night', '22:00', '06:00', day=-1, days=1),
        timed('Morning', '09:00', '12:00'),
        timed('Late', '18:00', '03:00', days=1),
        timed('Tomorrow', '09:00', '10:00', day=1),
        timed('Until midnight', '20:00', '00:00', day=-1, days=1),
        whole_days('Holiday'),
    ]
    now, blocks = day_line(parse_events(events), at('12:00'))
    assert now == 0.5 and blocks == ((0, 0.25), (0.375, 0.5), (0.75, 1))
    assert day_line(None, at('06:00')) == (0.25, ())
