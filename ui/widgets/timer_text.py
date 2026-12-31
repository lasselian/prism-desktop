"""A timer of Home Assistant, and what its tile and card say about it. No widgets here.

While it runs, Home Assistant only says when it ends: how much is left has to be counted here.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime

from core.localization_manager import t
from ui.widgets.tile_text import clock, state_word


@dataclass(frozen=True)
class Countdown:
    time: str  # what is left of it, or how long it is while it doesn't run
    note: tuple  # ('Until 14:35', '14:35'), ('Paused',) or ('Idle',): from long to short
    part: float | None  # 0 to 1: how much is left; None while it doesn't run


def countdown(state: str, attrs: dict, now: datetime) -> Countdown:
    length = _seconds(attrs.get('duration'))
    if state == 'active' and (ends := _end(attrs)) is not None:
        left, note = _left(ends, now), (t('calendar.until', time=clock(ends)), clock(ends))
    elif state == 'paused':
        left, note = _seconds(attrs.get('remaining')), (state_word(state),)
    else:
        return Countdown(_time_text(length), (state_word(state),), None)
    part = min(1.0, left / length) if length and left is not None else None
    return Countdown(_time_text(left), note, part)


def next_change(state: str, attrs: dict, now: datetime) -> int | None:
    """Milliseconds until the countdown shows another second; None when it stands still."""
    ends = _end(attrs) if state == 'active' else None
    if ends is None or ends <= now:
        return None
    exact = (ends - now).total_seconds()
    return max(1, math.ceil((exact - (_left(ends, now) - 1)) * 1000))


def _left(ends: datetime, now: datetime) -> int:
    return max(0, math.ceil((ends - now).total_seconds()))


def _end(attrs: dict) -> datetime | None:
    try:
        return datetime.fromisoformat(attrs['finishes_at']).astimezone()
    except (KeyError, TypeError, ValueError):
        return None


def _seconds(text) -> int | None:
    """'0:05:00' -> 300"""
    try:
        hours, minutes, seconds = (int(part) for part in text.split(':'))
    except (AttributeError, ValueError):
        return None
    return hours * 3600 + minutes * 60 + seconds


def _time_text(seconds: int | None) -> str:
    if seconds is None:
        return '--'
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02}:{seconds:02}" if hours else f"{minutes}:{seconds:02}"
