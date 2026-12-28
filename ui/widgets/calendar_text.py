"""A calendar's events, and what its tile and card say about them. No widgets here.

Always a clock time or a day, never "in 20 minutes": that stays right between two looks at the clock.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta

from PyQt6.QtCore import QLocale

from core.localization_manager import is_rtl, t
from ui.widgets.tile_text import app_locale, arrow_to, clock, short_day_name

_DAY = timedelta(days=1)


@dataclass(frozen=True)
class Event:
    title: str
    start: datetime  # local time, like the end; midnight for an event of whole days
    end: datetime  # the first moment after it
    all_day: bool = False

    def is_on(self, now: datetime) -> bool:
        """Happening now. An event of whole days never is, or a birthday would colour the tile until midnight."""
        return not self.all_day and self.start <= now < self.end

    def is_over(self, now: datetime) -> bool:
        return self.end <= now and self.start < now  # an event can end when it starts


def parse_events(entries) -> list[Event]:
    """From Home Assistant's calendar.get_events; what can't be read is left out.

    A timed event starts and ends at a time like "2026-12-28T14:30:00+01:00", in the calendar's own time zone.
    One of whole days has dates like "2026-12-28", and the end is the day after the last one.
    """
    events = []
    for entry in entries or ():
        try:
            start, end = entry['start'], entry['end']
            all_day = len(start) == len('2026-12-28')
            start, end = (datetime.fromisoformat(text).astimezone() for text in (start, end))
            title = ' '.join((entry.get('summary') or '').split())
        except (AttributeError, KeyError, TypeError, ValueError):
            continue
        events.append(Event(title, start, end, all_day))
    return events


def local_now() -> datetime:
    return datetime.now().astimezone()


@dataclass(frozen=True)
class TileText:
    """What a calendar tile says at each size."""

    is_on: bool
    short: tuple  # on one column, from long to short
    long: str
    large: tuple  # the large type, the name ('' for the tile's own) and the line below


def tile_text(events: list[Event] | None, now: datetime) -> TileText:
    """events: None while they aren't known."""
    if events is None:
        return TileText(False, ('--',), '--', ('', '', '--'))
    coming = _by_importance(events, now)
    if not coming:
        free, nothing = t('calendar.free'), t('calendar.nothing')
        return TileText(False, (free,), nothing, (free, '', nothing))
    event = coming[0]
    if event.is_on(now):
        end = _end_text(event, now)
        until = t('calendar.until', time=end)
        long = t('calendar.event_until', event=event.title, time=end)
        return TileText(True, (until, arrow_to(end)), long, (t('calendar.now'), event.title, until))

    day, time = _first_day(event, now), '' if event.all_day else clock(event.start)
    today = day == now.date()
    big = time if today and time else _day_name(day, now)
    name = event.title if event.all_day or today else f"{time} {event.title}"
    after = _following(coming[1], day, now) if len(coming) > 1 else ''
    return TileText(False, (big,), _in_words(event, now), (big, name.strip(), after))


def _following(event: Event, day: date, now: datetime) -> str:
    """The line below an event of that day: a day that is in large type already isn't said again."""
    if _first_day(event, now) != day:
        return _in_words(event, now)
    if event.all_day:
        return t('calendar.day_event', day=t('calendar.all_day'), event=event.title)
    return t('calendar.then', event=f"{clock(event.start)} {event.title}".strip())


def _by_importance(events: list[Event], now: datetime) -> list[Event]:
    """What is happening, the first to end in front, and then day by day what comes.

    On each day the timed events are before those of the whole day: a holiday doesn't hide the dentist.
    """

    def order(event):
        if event.is_on(now):
            return now.date(), 0, event.end
        return _first_day(event, now), 2 if event.all_day else 1, event.start

    return sorted((event for event in events if not event.is_over(now)), key=order)


def _in_words(event: Event, now: datetime) -> str:
    """'14:30 Dentist', 'Tomorrow 09:00 Swimming' or "Today: New Year's Eve"."""
    day = _first_day(event, now)
    if event.all_day:
        return t('calendar.day_event', day=_day_name(day, now), event=event.title)
    when = clock(event.start) if day == now.date() else f"{_day_name(day, now)} {clock(event.start)}"
    return f"{when} {event.title}".strip()


def _first_day(event: Event, now: datetime) -> date:
    """The day it is listed under: today, if it began before that."""
    return max(event.start.date(), now.date())


def _day_name(day: date, now: datetime) -> str:
    """'Today', 'Tomorrow' or 'Wed 30'."""
    if day == now.date():
        return t('calendar.today')
    if day == now.date() + _DAY:
        return t('calendar.tomorrow')
    name = _weekday(day)
    return name[:1].upper() + name[1:]


def _weekday(day: date) -> str:
    return t('calendar.day', weekday=short_day_name(day), day=day.day)


def _end_text(event: Event, since: datetime) -> str:
    """A clock time where that can only be the next one, else the day."""
    if event.all_day:
        return _weekday(event.end.date() - _DAY)
    return clock(event.end) if event.end - since < _DAY else _weekday(event.end.date())


def agenda(events: list[Event], now: datetime) -> list[tuple[str, list[tuple[str, str]]]]:
    """(day, [(event, when)]) for the card. An event of several days is listed once, under the first that is left."""
    days: dict[date, list[Event]] = {}
    for event in sorted(events, key=lambda event: (not event.all_day, event.start)):
        if not event.is_over(now):
            days.setdefault(_first_day(event, now), []).append(event)
    return [
        (_day_name(day, now), [(event.title, _when(event, day, now)) for event in days[day]]) for day in sorted(days)
    ]


def _when(event: Event, day: date, now: datetime) -> str:
    if event.all_day and event.end.date() - _DAY <= day:
        return t('calendar.all_day')
    if event.all_day or event.start.date() < day:
        return t('calendar.until', time=_end_text(event, now))
    if event.start == event.end:
        return clock(event.start)
    # Without letters, a text needs the mark in front to run from right to left.
    return ('\u200f' if is_rtl() else '') + f"{clock(event.start)} – {_end_text(event, event.start)}"


def full_date(now: datetime) -> str:
    """'Monday 28 December', in the app's language."""
    names = app_locale()
    weekday = names.standaloneDayName(now.isoweekday(), QLocale.FormatType.LongFormat)
    text = t('calendar.date', weekday=weekday, day=now.day, month=names.monthName(now.month))
    return text[:1].upper() + text[1:]


def day_line(events: list[Event] | None, now: datetime) -> tuple[float, tuple]:
    """(now, ((start, end), ...)): today's timed events, each as a part of the day from 0 to 1."""
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)

    def part(moment: datetime) -> float:
        days = (moment.date() - now.date()).days
        return min(1.0, max(0.0, days + (moment.hour * 60 + moment.minute) / 1440))

    return part(now), tuple(
        (part(event.start), part(event.end))
        for event in events or ()
        if not event.all_day and event.start.date() <= now.date() and not event.is_over(midnight)
    )
