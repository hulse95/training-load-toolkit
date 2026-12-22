"""Your time (ADR 0064): the days you can't train, or have less time for, in availability.csv in the data folder.

Every generated plan reads them over its own availability.csv (its usual week, and dates of its own, which give way to
these). Only this module reads or writes the file (tools/check_architecture.py).
"""
import csv, io, os
from datetime import date

from trainingload.platform import files
from trainingload.platform.errors import ConfigError, DataError

COLUMNS = ['date', 'max_h', 'sport', 'slots', 'notes']
SPORTS = ('bike', 'run', 'swim', 'low', 'other')   # domain.schema.GROUPS (athlete can't import domain; a test checks)
MAX_H = 16


def file_path(paths):
    return paths.availability_file


def check(r):
    """One row (date, max_h, and optional sport, slots, notes) -> (dict(date, max_h, sport, slots, notes), None), or
    (None, what is wrong)."""
    d = str(r.get('date') or '').strip()
    try:
        d = str(date.fromisoformat(d)) if len(d) == 10 else ''   # YYYY-MM-DD only (fromisoformat takes 20270114 too)
        date.fromisoformat(d)
    except ValueError:
        d = str(r.get('date') or '').strip()
        return None, f'date is YYYY-MM-DD, got {d!r}'
    try:
        h = float(r.get('max_h'))
    except (TypeError, ValueError):
        return None, f"max_h is hours (0: no training that day), got {r.get('max_h')!r}"
    if not 0 <= h <= MAX_H:
        return None, f'max_h is 0 to {MAX_H} hours, got {h:g}'
    sport = str(r.get('sport') or 'any').strip().lower()
    if sport != 'any' and sport not in SPORTS:
        return None, f"sport is any or one of {', '.join(SPORTS)}, got {sport!r}"
    slots = str(r.get('slots') or '2').strip()
    if slots not in ('1', '2'):
        return None, f'slots (sessions that day) is 1 or 2, got {slots!r}'
    return dict(date=d, max_h=h, sport=sport, slots=int(slots), notes=str(r.get('notes') or '').strip()), None


def read(paths):
    """({YYYY-MM-DD: dict(max_h, sport, slots, notes)}, problems). A later row for the same date wins."""
    path = paths.availability_file
    if not os.path.exists(path):
        return {}, []
    try:
        _, rows, lines = files.read_user_csv(path)
    except ConfigError as e:   # saved in another encoding: a problem to fix, as with any other
        return {}, [str(e)]
    return _days(rows, lines)


def from_text(text):
    """The days of a copy of the file kept as text (a revision made before ADR 0064's dates-only ones)."""
    rows = list(csv.DictReader(io.StringIO(text.lstrip('\ufeff'))))
    return _days(rows, range(2, len(rows) + 2))[0]


def _days(rows, lines):
    out, problems = {}, []
    for n, r in zip(lines, rows):
        r = {str(k).strip().lower(): (v or '').strip() if isinstance(v, str) else v for k, v in r.items() if k}
        if not any(r.values()) or str(r.get('date') or '').startswith('#'):
            continue   # blank lines (a spreadsheet leaves ,,,, rows) and commented-out rows
        v, bad = check(r)
        if bad:
            problems.append(f'availability.csv line {n}: {bad}')
        else:
            out[v.pop('date')] = v
    return out, problems


def read_checked(paths):
    days, problems = read(paths)
    if problems:
        raise DataError(f'availability.csv has {len(problems)} problem(s):', problems)
    return days


def normalised(days, today):
    """{YYYY-MM-DD: dict(max_h, sport, slots, notes) or None} checked: dates from today, values as the file holds them."""
    if not days:
        raise DataError('Which days? e.g. tl availability set 2027-01-14=off 2027-01-16..2027-01-17=1.5')
    out: dict = {}
    for k, v in days.items():
        try:
            d = date.fromisoformat(str(k).strip())
        except ValueError:
            raise DataError(f'{k!r}: a date YYYY-MM-DD')
        if d < today:
            raise DataError(f'{d} has passed: your time only changes the days from today.')
        if v is None:
            out[str(d)] = None
            continue
        if not isinstance(v, dict):
            raise DataError(f'{d}: {{"max_h": hours (0: no training), "sport": optional, "slots": 1 or 2, "notes": ...}} or null')
        row, bad = check(dict(v, date=str(d)))
        if bad:
            raise DataError(f'{d}: {bad}')
        row.pop('date')
        out[str(d)] = row
    return out


def merged(paths, days, today):
    """(your time now, as it would be, the dates that change)."""
    now = read_checked(paths)
    norm = normalised(days, today)
    after = {k: v for k, v in now.items() if k not in norm}
    after.update({k: v for k, v in norm.items() if v is not None})
    return now, after, sorted(k for k in norm if now.get(k) != after.get(k))


def write(paths, days):
    """The whole file from {date: dict(max_h, sport, slots, notes)}, by date; no days: no file."""
    rows = [[d, f"{v['max_h']:g}", '' if v.get('sport') in (None, '', 'any') else v['sport'],
             '' if int(v.get('slots') or 2) == 2 else str(v['slots']), v.get('notes') or ''] for d, v in sorted(days.items())]
    if rows:
        files.write_csv(paths.availability_file, COLUMNS, rows, encoding='utf-8-sig')   # the BOM tells Excel it's UTF-8
    elif os.path.exists(paths.availability_file):
        os.remove(paths.availability_file)


def put_dates(paths, values):
    """Set some dates ({YYYY-MM-DD: dict(max_h, ...) or None for as usual}) and leave the others; returns what those
    dates were, in the same form, to put back with this again. A plan revision keeps only the dates its change
    touched, so undoing it never takes away days marked since, or another plan's (ADR 0064)."""
    days = read_checked(paths)
    was = {d: days.get(d) for d in values}
    for d, v in values.items():
        if v is None:
            days.pop(d, None)
        else:
            days[d] = v
    write(paths, days)
    return was


def snapshot(paths):
    """The file as it is, to keep with a plan revision (its header only when there is none)."""
    path = paths.availability_file   # as UTF-8 whatever this computer's own encoding, without the BOM write() adds
    return files.read_user_text(path) if os.path.exists(path) else ','.join(COLUMNS) + '\n'


def put_back(paths, text):
    """A snapshot written back; one with no rows removes the file."""
    if len([x for x in text.splitlines() if x.strip()]) <= 1:
        if os.path.exists(paths.availability_file):
            os.remove(paths.availability_file)
        return
    files.write_text(paths.availability_file, text, encoding='utf-8-sig')
