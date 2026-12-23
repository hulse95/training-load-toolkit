"""The athlete's own calendar (ADR 0076): the events last fetched, and what they chose about each. The only module that
reads or writes the two files.

  calendar_events.json    what the last fetch brought, whole each time: titles and times only. Deleting it loses nothing.
  calendar_choices.csv    the athlete's choices, a row an event by its key (domain/calendar_events.py). A row for an
                          ignored event holds its key and no title.
"""
import os

from trainingload.platform import files
from trainingload.platform.errors import DataError

COLUMNS = ['key', 'title', 'choice', 'when', 'dates', 'max_h', 'sport', 'slots', 'event_id', 'calendar', 'at']
CHOICES = ('off', 'limit', 'trip', 'show', 'ignore')   # domain.calendar_events.CHOICES (athlete can't import domain; a test checks)


def events_path(paths):
    return paths.calendar_events_file


def choices_path(paths):
    return paths.calendar_choices_file


def fetched(paths):
    """dict(at, first, until, calendars [{id, name, tag, used}], events), or None before the first fetch."""
    data = files.read_json(paths.calendar_events_file) if os.path.exists(paths.calendar_events_file) else None
    return data if isinstance(data, dict) and isinstance(data.get('events'), list) else None


def save_fetched(paths, data):
    files.write_json(paths.calendar_events_file, data)


def read(paths):
    """({key: choice}, problems)."""
    if not os.path.exists(paths.calendar_choices_file):
        return {}, []
    _, rows, lines = files.read_user_csv(paths.calendar_choices_file)
    out, problems = {}, []
    for n, r in zip(lines, rows):
        c = {k: str(r.get(k) or '').strip() for k in COLUMNS}
        if not c['key']:
            continue
        if c['choice'] not in CHOICES:
            problems.append(f"calendar_choices.csv line {n}: choice is one of {', '.join(CHOICES)}, got {c['choice']!r}")
            continue
        spans = [s.split('..') for s in c['dates'].split()]
        if any(len(s) > 2 or any(len(d) != 10 for d in s) for s in spans):
            problems.append(f"calendar_choices.csv line {n}: dates are YYYY-MM-DD or first..last, got {c['dates']!r}")
            continue
        out[c['key']] = dict(c, title=_plain(c['title']), when=c['when'].split(), dates=[[s[0], s[-1]] for s in spans])
    return out, problems


def read_checked(paths):
    choices, problems = read(paths)
    if problems:
        raise DataError(f'calendar_choices.csv has {len(problems)} problem(s):', problems)
    return choices


def write(paths, choices):
    if not choices:
        if os.path.exists(paths.calendar_choices_file):
            os.remove(paths.calendar_choices_file)
        return
    rows = [[*(_cell(c, k) for k in COLUMNS)] for _, c in sorted(choices.items())]
    files.write_csv(paths.calendar_choices_file, COLUMNS, rows, encoding='utf-8-sig')   # the BOM tells Excel it's UTF-8


def _cell(c, k):
    v = c.get(k)
    if k == 'when':
        return ' '.join(v)
    if k == 'dates':
        return ' '.join(a if a == b else f'{a}..{b}' for a, b in v)
    if k == 'title' and v and v[0] in '=+-@':   # anyone can send an invitation: a spreadsheet must not run its title
        return "'" + v
    return '' if v is None else str(v)


def _plain(title):
    return title[1:] if title[:1] == "'" and title[1:2] in tuple('=+-@') else title
