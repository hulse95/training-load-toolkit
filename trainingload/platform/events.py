"""events.csv: races, camps, illness, injury, tests. The only module that reads or writes it (ADR 0014).

One row per event, in a spreadsheet-friendly file at the top of the project folder. Only name, start and type are
required; the race columns (priority, sport, distance, target, result, status) stay empty for other types. Columns
the toolkit doesn't know are kept in the file and ignored. Rows are validated once, at load, with every problem
reported together.

Before events.csv, config.json held "events" (shaded spans, kind block|medical) and "markers" (labelled dates).
Those are still read and merged in (an event already in events.csv by start date and name is not repeated);
`tl events import` copies them into events.csv.
"""
import csv, io, os
from datetime import datetime

from trainingload.platform.errors import ConfigError

COLUMNS = ['name', 'start', 'end', 'type', 'priority', 'sport', 'distance_km', 'elevation_m', 'target', 'result',
           'status', 'notes']
REQUIRED = ('name', 'start', 'type')
TYPES = ('race', 'camp', 'block', 'travel', 'illness', 'injury', 'medical', 'test', 'other')
SPAN_KIND = {'camp': 'block', 'block': 'block', 'travel': 'block', 'other': 'block',   # shaded on the charts
             'illness': 'medical', 'injury': 'medical', 'medical': 'medical'}
PRIORITIES = ('A', 'B', 'C')        # TrainingPeaks: A = the goal you peak for, B = short taper, C = train through
STATUSES = ('finished', 'dnf', 'dns')
SPORTS = ('bike', 'run', 'swim', 'low', 'other', 'multi')   # schema groups, plus multi (triathlon, adventure race)
NUMBERS = ('distance_km', 'elevation_m')
HEADER_HELP = 'name,start,end,type,priority,...'


def file_path(paths):
    return paths.events_file


def _date(v):
    try:
        return datetime.strptime(v, '%Y-%m-%d').date()
    except (TypeError, ValueError):
        return None


def _number(v):
    try:
        return float(str(v).replace(',', ''))
    except ValueError:
        return None


def check(rows, where='events.csv'):
    """Validate and normalise rows (dicts of strings, as read). Returns (events, problems). Each event has every
    COLUMNS key: dates "YYYY-MM-DD" (end defaults to start), type and status lower case, priority upper case,
    numbers as floats or None, other text stripped."""
    out, problems = [], []
    for i, r in enumerate(rows, start=2):   # line 1 is the header
        r = {k.strip().lower(): (v or '').strip() for k, v in r.items() if k}
        if not any(r.values()) or r.get('name', '').startswith('#'):
            continue   # blank lines and commented-out rows
        e = {c: r.get(c, '') for c in COLUMNS}
        e.update({k: v for k, v in r.items() if k not in e})   # the user's own columns ride along, unused
        bad = lambda msg: problems.append(f'{where} line {i}{" (" + e["name"] + ")" if e["name"] else ""}: {msg}')
        if not e['name']:
            bad('name: required')
        start, end = _date(e['start']), _date(e['end']) if e['end'] else None
        if not start:
            bad(f'start: expected a date like 2026-07-24, got {e["start"]!r} (in a spreadsheet, format the column as text)')
        if e['end'] and not end:
            bad(f'end: expected a date like 2026-07-25 or blank, got {e["end"]!r}')
        if start and end and end < start:
            bad(f'end {e["end"]} is before start {e["start"]}')
        e['end'] = e['end'] or e['start']
        e['type'] = e['type'].lower()
        if e['type'] not in TYPES:
            bad(f'type: one of {", ".join(TYPES)}, got {e["type"]!r}')
        e['priority'] = e['priority'].upper()
        if e['priority'] and e['priority'] not in PRIORITIES:
            bad(f'priority: A, B, C or blank, got {e["priority"]!r}')
        e['status'] = e['status'].lower()
        if e['status'] and e['status'] not in STATUSES:
            bad(f'status: finished, dnf, dns or blank, got {e["status"]!r}')
        e['sport'] = e['sport'].lower()
        if e['sport'] and e['sport'] not in SPORTS:
            bad(f'sport: one of {", ".join(SPORTS)} or blank, got {e["sport"]!r}')
        for k in NUMBERS:
            if e[k] in ('', None):
                e[k] = None
            elif _number(e[k]) is None:
                bad(f'{k}: expected a number or blank, got {e[k]!r}')
            else:
                e[k] = _number(e[k])
        out.append(e)
    return out, problems


def read(paths):
    """(events from events.csv, problems). No file: ([], [])."""
    path = paths.events_file
    if not os.path.exists(path):
        return [], []
    with open(path, newline='', encoding='utf-8-sig') as f:   # -sig: a file saved by Excel starts with a BOM
        text = f.read()
    rd = csv.DictReader(io.StringIO(text))
    head = [h.strip().lower() for h in (rd.fieldnames or [])]
    missing = [c for c in REQUIRED if c not in head]
    if missing:
        return [], [f'events.csv: the first line must name the columns ({HEADER_HELP}); missing {", ".join(missing)}']
    return check(list(rd))


def from_config(cfg):
    """config.json's legacy "events" (spans) and "markers" (dates), as events. Kinds map to types: block -> block,
    medical -> medical; a marker becomes type other (change it to race or test in events.csv).
    A config from config.load (events already merged in) keeps them as cfg["legacy_events"]."""
    if 'legacy_events' in cfg:
        return list(cfg['legacy_events'])
    out = [dict({c: '' for c in COLUMNS}, name=e.get('name') or '', start=e['start'], end=e.get('end') or e['start'],
                type=e.get('kind') if e.get('kind') in TYPES else 'block', distance_km=None, elevation_m=None, legacy='events')
           for e in cfg.get('events') or [] if e.get('start')]
    out += [dict({c: '' for c in COLUMNS}, name=m.get('name') or '', start=m['date'], end=m['date'], type='other',
                 distance_km=None, elevation_m=None, legacy='markers')
            for m in cfg.get('markers') or [] if m.get('date')]
    return out


def same(a, b):
    return a['start'] == b['start'] and a['name'].strip().lower() == b['name'].strip().lower()


def merged(csv_events, legacy):
    """events.csv first, then legacy config entries it doesn't already have, sorted by start date."""
    out = list(csv_events) + [e for e in legacy if not any(same(e, c) for c in csv_events)]
    return sorted(out, key=lambda e: (e['start'], e['name']))


def load(paths, cfg):
    """Every event: events.csv merged with config.json's legacy events and markers. Raises ConfigError listing every
    problem in events.csv."""
    evs, problems = read(paths)
    if problems:
        raise ConfigError(f'events.csv has {len(problems)} problem(s):', problems)
    return merged(evs, from_config(cfg))


# ---------------------------------------------------------------- views for the charts
def spans(events):
    """Shaded spans, in config.json's old "events" shape: {name, start, end, kind: block|medical|race}. A race is a
    span only when it runs over several days; a one-day race is a line on the charts."""
    kind = lambda e: 'race' if e['type'] == 'race' else SPAN_KIND.get(e['type'])
    return [dict(name=e['name'], start=e['start'], end=e['end'], kind=kind(e)) for e in events
            if kind(e) and (e['end'] != e['start'] or e['type'] not in ('other', 'race'))]


def markers(events, races=True):
    """Labelled dates, in config.json's old "markers" shape: {name, date}. Tests, one-day "other" events and (unless
    races=False) races."""
    return [dict(name=e['name'], date=e['start']) for e in events
            if e['type'] == 'test' or (e['type'] == 'other' and e['end'] == e['start']) or (races and e['type'] == 'race')]


# ---------------------------------------------------------------- writing (tl events import)
def to_row(e):
    num = lambda v: '' if v is None else f'{v:g}'
    return [num(e[c]) if c in NUMBERS else (e.get(c) or '') for c in COLUMNS]


def write(paths, events):
    """Write events.csv with the standard columns (the user's own columns are kept for the rows that had them)."""
    extra = sorted({k for e in events for k in e if k not in COLUMNS and k != 'legacy'})
    rows = [to_row(e) + [e.get(k, '') for k in extra] for e in sorted(events, key=lambda e: (e['start'], e['name']))]
    tmp = paths.events_file + '.tmp'
    with open(tmp, 'w', newline='', encoding='utf-8-sig') as f:   # the BOM tells Excel the file is UTF-8
        w = csv.writer(f)
        w.writerow(COLUMNS + extra)
        w.writerows(rows)
    os.replace(tmp, paths.events_file)


def import_legacy(paths, cfg):
    """Copy config.json's events and markers into events.csv (created if missing). Returns the events added.
    config.json is not changed."""
    evs, problems = read(paths)
    if problems:
        raise ConfigError(f'events.csv has {len(problems)} problem(s); fix them before importing:', problems)
    new = [e for e in from_config(cfg) if not any(same(e, c) for c in evs)]
    if new or not os.path.exists(paths.events_file):
        write(paths, evs + new)
    return new


def not_imported(paths, cfg):
    """config.json entries that events.csv doesn't have yet (for tl status)."""
    evs, _ = read(paths)
    return [e for e in from_config(cfg) if not any(same(e, c) for c in evs)]
