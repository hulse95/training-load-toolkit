"""Dates as people write them, read the same way by every front-end: YYYY-MM-DD, today, tomorrow, yesterday, or a
weekday (mon..sun, or the full name): the next one, today included."""
from datetime import date, timedelta

from trainingload.platform.errors import DataError

DAYS = ('mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun')
NAMES = {n: i for i, ns in enumerate((('mon', 'monday'), ('tue', 'tues', 'tuesday'), ('wed', 'weds', 'wednesday'),
                                       ('thu', 'thur', 'thurs', 'thursday'), ('fri', 'friday'), ('sat', 'saturday'),
                                       ('sun', 'sunday'))) for n in ns}
WORDS = {'today': 0, 'tomorrow': 1, 'yesterday': -1}


def parse(text, today):
    t = str(text or '').strip().lower()
    if t in WORDS:
        return today + timedelta(days=WORDS[t])
    if t in NAMES:
        return today + timedelta(days=(NAMES[t] - today.weekday()) % 7)
    try:
        return date.fromisoformat(t)
    except ValueError:
        raise DataError(f'{text!r} is not a date: use YYYY-MM-DD, today, tomorrow or a weekday (mon..sun).')
