"""events.csv: races, camps, illness, injury, tests. The only module that reads or writes it (ADR 0014).

One row per event, in a spreadsheet-friendly file at the top of the project folder. Only name, start and type are
required; the race columns (priority, sport, distance, target, result, status, discipline, duration_h) stay empty
for other types, and limits is for illness, injury and medical rows, and for travel, holidays, camps and blocks
(what you can do while away: only:run, max_h:1). Columns
the toolkit doesn't know are kept in the file and ignored. Rows are validated once, at load, with every problem
reported together.

Every event has an id, its key: other files refer to it, so renaming or re-dating an event keeps its links. A row
without one gets ev- and a hash of its start date and name, the same every time until it is written into the file
(`tl events` and every analysis do that), and fixed from then on. An id can also be chosen (letters, digits, - _ .).

event_activities.csv, beside it, links events to activities: one row per (event_id, uid), uid being the activity's
key in the master ("garmin:123"). For an event with links, they are its sessions; without, the analysis matches
them itself (compute.race_sessions). A link to an id events.csv doesn't have, or a uid the master doesn't hold, is
reported and left out.

Before events.csv, config.json held "events" (shaded spans, kind block|medical) and "markers" (labelled dates).
Those are still read and merged in (an event already in events.csv by start date and name is not repeated);
`tl events import` copies them into events.csv.
"""
import csv, hashlib, io, os, re
from datetime import datetime

from trainingload.platform.errors import ConfigError

COLUMNS = ['id', 'name', 'start', 'end', 'type', 'priority', 'sport', 'distance_km', 'elevation_m', 'target', 'result',
           'status', 'notes', 'discipline', 'duration_h', 'limits']
REQUIRED = ('name', 'start', 'type')
TYPES = ('race', 'camp', 'block', 'travel', 'holiday', 'illness', 'injury', 'medical', 'test', 'other')
SPAN_KIND = {'camp': 'block', 'block': 'block', 'travel': 'block', 'holiday': 'block', 'other': 'block',   # shaded on the charts
             'illness': 'medical', 'injury': 'medical', 'medical': 'medical'}
PRIORITIES = ('A', 'B', 'C')        # TrainingPeaks: A = the goal you peak for, B = short taper, C = train through
STATUSES = ('finished', 'dnf', 'dns')
SPORTS = ('bike', 'run', 'swim', 'low', 'other', 'multi')   # schema groups, plus multi (triathlon, adventure race)
NUMBERS = ('distance_km', 'elevation_m', 'duration_h')
# discipline: what a race demands, for the plan generator (plan/demand.py holds a profile for each; ADR 0024)
DISCIPLINES = ('crit', 'road_race', 'time_trial', 'hill_climb', 'gran_fondo', 'gravel', 'mtb_xc', 'ultra_bike',
               '5k', '10k', 'half', 'marathon', 'trail', 'ultra_run')
# limits: what a clinician (or you) allowed until the event ends or until cleared, or what you can do while away.
# Tokens separated by ; or spaces: no:<sport> (none of that sport), only:<sport> (of bike, run and swim, only that one;
# repeat it for two; strength and other sessions are unaffected), cap:z1..z6 (nothing above that zone), max_h:<hours>
# (per day), cleared:<YYYY-MM-DD> (the limits hold until that date, even past the event's end)
MEDICAL_TYPES = ('illness', 'injury', 'medical')                      # a break in training (ADR 0027)
LIMIT_TYPES = MEDICAL_TYPES + ('travel', 'holiday', 'camp', 'block')   # rows that may carry limits
ENDURANCE = ('bike', 'run', 'swim')                                    # what only: chooses between
ZONES = ('z1', 'z2', 'z3', 'z4', 'z5', 'z6')
HEADER_HELP = 'id,name,start,end,type,priority,...'
ID_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.-]{0,39}$')
UID_RE = re.compile(r'^[a-z][a-z0-9_]*:\S+$')
LINK_COLUMNS = ['event_id', 'uid', 'note']


def derived_id(start, name):
    """The id an event without one gets: stable for a given start date and name."""
    return 'ev-' + hashlib.sha1(f'{start}|{name.strip().lower()}'.encode(), usedforsecurity=False).hexdigest()[:8]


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
        bad = lambda msg: problems.append(f'{where} line {i}{" (" + e["name"] + ")" if e["name"] else ""}: {msg}')  # noqa: B023 - used in this pass only
        if not e['name']:
            bad('name: required')
        start, end = _date(e['start']), _date(e['end']) if e['end'] else None
        if not start:
            bad(f'start: expected a date like 2026-07-24, got {e["start"]!r} (in a spreadsheet, format the column as text)')
        if e['id'] and not ID_RE.match(e['id']):
            bad(f'id: letters, digits, - _ . (up to 40), or blank for one to be made; got {e["id"]!r}')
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
        e['discipline'] = e['discipline'].lower()
        if e['discipline'] and e['discipline'] not in DISCIPLINES:
            bad(f'discipline: one of {", ".join(DISCIPLINES)} or blank, got {e["discipline"]!r}')
        e['_limits'], why = parse_limits(e['limits'])
        if why:
            bad(f'limits: {why}')
        elif e['limits'] and e['type'] not in LIMIT_TYPES:
            bad(f'limits: only on {", ".join(LIMIT_TYPES)} rows (this one is {e["type"]!r})')
        for k in NUMBERS:
            if e[k] in ('', None):
                e[k] = None
            elif _number(e[k]) is None:
                bad(f'{k}: expected a number or blank, got {e[k]!r}')
            else:
                e[k] = _number(e[k])
        out.append(e)
    seen = {}
    for e in out:   # ids: the given one, else derived; a repeat of a given id is a problem, of a derived one gets -2, -3
        if e['id']:
            if e['id'].lower() in seen:
                problems.append(f'{where}: id {e["id"]!r} is used twice ({seen[e["id"].lower()]} and {e["name"]}); ids must be unique')
            seen[e['id'].lower()] = e['name']
    for e in out:
        if not e['id']:
            base, n = derived_id(e['start'], e['name']), 1
            e['id'] = base
            while e['id'].lower() in seen:
                n += 1
                e['id'] = f'{base}-{n}'
            seen[e['id'].lower()] = e['name']
            e['_new_id'] = True
    return out, problems


def parse_limits(text):
    """'no:run; cap:z2 cleared:2027-02-01' -> ({'no': ['run'], 'cap': 'z2', 'cleared': '2027-02-01'}, None);
    'only:run' -> ({'only': ['run']}, None); or ({}, why) for the first token that doesn't parse."""
    out = {}
    for tok in re.split(r'[;\s]+', (text or '').strip().lower()):
        if not tok:
            continue
        key, _, val = tok.partition(':')
        if key == 'no' and val in SPORTS:
            out.setdefault('no', []).append(val)
        elif key == 'only' and val in ENDURANCE:
            out.setdefault('only', []).append(val)
        elif key == 'cap' and val in ZONES:
            out['cap'] = val
        elif key == 'max_h' and _number(val) is not None and _number(val) > 0:
            out['max_h'] = _number(val)
        elif key == 'cleared' and _date(val):
            out['cleared'] = val
        else:
            return {}, (f'{tok!r} is not a limit; use no:<sport>, only:<bike|run|swim>, cap:z1..z6, '
                        'max_h:<hours per day> or cleared:<YYYY-MM-DD>, separated by ; or spaces')
    return out, None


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
    out = [dict({c: '' for c in COLUMNS}, id=derived_id(e['start'], e.get('name') or ''), name=e.get('name') or '', start=e['start'], end=e.get('end') or e['start'],
                type=e.get('kind') if e.get('kind') in TYPES else 'block', distance_km=None, elevation_m=None, duration_h=None,
                _limits={}, legacy='events')
           for e in cfg.get('events') or [] if e.get('start')]
    out += [dict({c: '' for c in COLUMNS}, id=derived_id(m['date'], m.get('name') or ''), name=m.get('name') or '', start=m['date'], end=m['date'], type='other',
                 distance_km=None, elevation_m=None, duration_h=None, _limits={}, legacy='markers')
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
    num = lambda v: '' if v in (None, '') else f'{v:g}'
    return [num(e[c]) if c in NUMBERS else (e.get(c) or '') for c in COLUMNS]


def write(paths, events):
    """Write events.csv with the standard columns (the user's own columns are kept for the rows that had them)."""
    extra = sorted({k for e in events for k in e if k not in COLUMNS and k != 'legacy' and not k.startswith('_')})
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
    if not os.path.exists(paths.events_file):
        write(paths, new)
    elif new:
        _edit_in_place(paths, evs, append=new)
    return new


def not_imported(paths, cfg):
    """config.json entries that events.csv doesn't have yet (for tl status)."""
    evs, _ = read(paths)
    return [e for e in from_config(cfg) if not any(same(e, c) for c in evs)]


def assign_ids(paths):
    """Write the ids of rows that lack one into events.csv, so they stay fixed. Returns how many. A file with problems
    is left alone (the problems are reported elsewhere)."""
    evs, problems = read(paths)
    new = [e for e in evs if e.get('_new_id')]
    if new and not problems:
        _edit_in_place(paths, evs)
    return len(new) if not problems else 0


def _edit_in_place(paths, evs, append=()):
    """Fill in the ids of rows that lack one (evs: read()'s events, in file order) and append rows, leaving every
    other line as the user wrote it: order, commented-out rows, blank lines and their own columns."""
    with open(paths.events_file, newline='', encoding='utf-8-sig') as f:
        raw = list(csv.reader(f))
    head = raw[0]
    norm = [h.strip().lower() for h in head]
    if 'id' not in norm:   # a file written without the id column: add it first
        raw = [['id' if i == 0 else ''] + r if r else r for i, r in enumerate(raw)]
        head, norm = raw[0], ['id'] + norm
    idx = norm.index('id')
    it = iter(evs)
    for row in raw[1:]:
        cells = {h: (v or '').strip() for h, v in zip(norm, row) if h}
        if not any(cells.values()) or cells.get('name', '').startswith('#'):
            continue   # what check() skips: left alone
        e = next(it)
        if not cells.get('id'):
            row.extend([''] * (idx + 1 - len(row)))
            row[idx] = e['id']
    for e in append:   # a value in a column the file doesn't have yet: add the column
        for c, v in zip(COLUMNS, to_row(e)):
            if v and c not in norm:
                norm.append(c)
                head.append(c)
    cols = {c: i for i, c in reversed(list(enumerate(norm)))}
    for e in append:
        row = [''] * len(head)
        for c, v in zip(COLUMNS, to_row(e)):
            if c in cols:
                row[cols[c]] = v
        raw.append(row)
    tmp = paths.events_file + '.tmp'
    with open(tmp, 'w', newline='', encoding='utf-8-sig') as f:
        csv.writer(f).writerows(raw)
    os.replace(tmp, paths.events_file)


EDITABLE = tuple(c for c in COLUMNS if c != 'id')   # an id never changes: links and runs use it


def _text(v):
    """A value as it goes into the file: numbers without a trailing .0, None as blank."""
    if v is None:
        return ''
    if isinstance(v, float):
        return f'{v:g}'
    return str(v).strip()


def _one(row, where):
    """check() on one row, with its problems named by `where` instead of a line number."""
    evs, problems = check([row], where=where)
    return (evs[0] if evs else None), [x.replace(f'{where} line 2', where) for x in problems]


def prepare_add(paths, fields):
    """The event `fields` (column -> value) would add: (event, problems). Writes nothing. The id is the one given, or
    made from the start date and name as for any row without one."""
    evs, problems = read(paths)
    if problems:
        return None, [f'events.csv has a problem to fix first: {x}' for x in problems]
    bad = [k for k in fields if k not in COLUMNS]
    if bad:
        return None, [f"{', '.join(bad)}: not an events.csv column ({', '.join(COLUMNS)})"]
    e, problems = _one({c: _text(fields.get(c)) for c in COLUMNS}, 'the new event')
    if problems:
        return None, problems
    e.pop('_new_id', None)
    taken = {x['id'].lower() for x in evs}
    if _text(fields.get('id')):
        if e['id'].lower() in taken:
            problems.append(f"id {e['id']!r} is already used")
    else:
        base, n = derived_id(e['start'], e['name']), 1
        e['id'] = base
        while e['id'].lower() in taken:
            n += 1
            e['id'] = f'{base}-{n}'
    twin = next((x for x in evs if same(x, e)), None)
    if twin:
        problems.append(f"events.csv already has {twin['name']} on {twin['start']} ({twin['id']}): edit that one instead")
    return e, problems


def add(paths, event):
    """Append an event prepare_add() returned without problems. The rest of the file is left as written."""
    evs, problems = read(paths)
    if problems:
        raise ConfigError(f'events.csv has {len(problems)} problem(s); fix them first:', problems)
    if not os.path.exists(paths.events_file):
        write(paths, [event])
    else:
        _edit_in_place(paths, evs, append=[event])


def find(evs, event_id):
    return next((e for e in evs if e['id'].lower() == str(event_id).lower()), None)


def prepare_update(paths, event_id, fields):
    """(event before, event after, problems) for changing `fields` of one event. Writes nothing. A field set to None
    or '' is cleared."""
    evs, problems = read(paths)
    if problems:
        return None, None, [f'events.csv has a problem to fix first: {x}' for x in problems]
    before = find(evs, event_id)
    if not before:
        return None, None, [f'No event has the id {event_id!r}: tl events lists them.']
    bad = [k for k in fields if k not in EDITABLE]
    if bad:
        return before, None, [f"{', '.join(bad)}: can't be changed" + (' (an id is fixed: links and runs use it)'
                                                                     if 'id' in bad else f" (columns: {', '.join(EDITABLE)})")]
    row = dict(zip(COLUMNS, to_row(before)))
    row.update({k: _text(v) for k, v in fields.items()})
    if 'start' in fields and 'end' not in fields and before['end'] == before['start']:
        row['end'] = ''   # a one-day event moves with its start
    after, problems = _one(row, before['name'])
    if after:
        after['id'] = before['id']
        after.pop('_new_id', None)
    return before, after, problems


def update(paths, event_id, after):
    """Write the fields of one event that differ from the file, as prepare_update() returned them. Only that row's
    cells change; the other rows, comments, blank lines and the user's own columns stay as written."""
    assign_ids(paths)   # every row has its id in the file from here on
    with open(paths.events_file, newline='', encoding='utf-8-sig') as f:
        raw = list(csv.reader(f))
    norm = [h.strip().lower() for h in raw[0]]
    want = dict(zip(COLUMNS, to_row(after)))
    if want['end'] == want['start']:
        want['end'] = ''   # as people write a one-day event
    idx = norm.index('id')
    for row in raw[1:]:
        if len(row) > idx and row[idx].strip().lower() == after['id'].lower():
            for c in EDITABLE:
                if c not in norm:
                    if not want[c]:
                        continue
                    norm.append(c)
                    raw[0].append(c)
                i = norm.index(c)
                row.extend([''] * (i + 1 - len(row)))
                if row[i].strip() != want[c] and not (c == 'end' and row[i].strip() == want['start'] and not want[c]):
                    row[i] = want[c]
            break
    else:
        raise ConfigError(f"No row in events.csv has the id {after['id']!r}.")
    tmp = paths.events_file + '.tmp'
    with open(tmp, 'w', newline='', encoding='utf-8-sig') as f:
        csv.writer(f).writerows(raw)
    os.replace(tmp, paths.events_file)


# ---------------------------------------------------------------- event_activities.csv: which activities an event was
def links_path(paths):
    return paths.event_links_file


def read_links(paths):
    """([{event_id, uid, note}], problems) from event_activities.csv; a repeated pair counts once. No file: ([], [])."""
    path = paths.event_links_file
    if not os.path.exists(path):
        return [], []
    with open(path, newline='', encoding='utf-8-sig') as f:
        rd = csv.DictReader(io.StringIO(f.read()))
        head = [h.strip().lower() for h in (rd.fieldnames or [])]
        if 'event_id' not in head or 'uid' not in head:
            return [], ['event_activities.csv: the first line must name the columns (event_id,uid,note)']
        rows = list(rd)
    out, problems, seen = [], [], set()
    for i, r in enumerate(rows, start=2):
        r = {k.strip().lower(): (v or '').strip() for k, v in r.items() if k}
        if not any(r.values()) or r.get('event_id', '').startswith('#'):
            continue
        key = (r.get('event_id', '').lower(), r.get('uid', ''))
        if not ID_RE.match(r.get('event_id', '')):
            problems.append(f'event_activities.csv line {i}: event_id {r.get("event_id")!r} is not an event id')
        elif not UID_RE.match(r.get('uid', '')):
            problems.append(f'event_activities.csv line {i}: uid {r.get("uid")!r} is not an activity id like garmin:123')
        elif key not in seen:
            seen.add(key)
            out.append(dict(event_id=r['event_id'], uid=r['uid'], note=r.get('note', '')))
    return out, problems


def load_links(paths, events):
    """(links whose event exists, problems): format problems and links to an id no event has."""
    links, problems = read_links(paths)
    ids = {e['id'].lower(): e['id'] for e in events}
    good = []
    for ln in links:
        if ln['event_id'].lower() in ids:
            good.append(dict(ln, event_id=ids[ln['event_id'].lower()]))
        else:
            problems.append(f"event_activities.csv: {ln['uid']} is linked to {ln['event_id']!r}, which no event in events.csv has")
    return good, problems


def write_links(paths, links):
    rows = sorted(links, key=lambda ln: (ln['event_id'], ln['uid']))
    tmp = paths.event_links_file + '.tmp'
    with open(tmp, 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.writer(f)
        w.writerow(LINK_COLUMNS)
        w.writerows([[ln['event_id'], ln['uid'], ln.get('note', '')] for ln in rows])
    os.replace(tmp, paths.event_links_file)


def link(paths, event_id, uids, note=''):
    """Add (event_id, uid) links; returns the uids that were new. The caller checks the event and uids exist."""
    links, problems = read_links(paths)
    if problems:
        raise ConfigError(f'event_activities.csv has {len(problems)} problem(s); fix them first:', problems)
    have = {(ln['event_id'].lower(), ln['uid']) for ln in links}
    new = [u for u in dict.fromkeys(uids) if (event_id.lower(), u) not in have]
    if new:
        write_links(paths, links + [dict(event_id=event_id, uid=u, note=note) for u in new])
    return new


def unlink(paths, event_id, uids=None):
    """Remove links of event_id (those uids, or all); returns the uids removed."""
    links, problems = read_links(paths)
    if problems:
        raise ConfigError(f'event_activities.csv has {len(problems)} problem(s); fix them first:', problems)
    gone = [ln for ln in links if ln['event_id'].lower() == event_id.lower() and (uids is None or ln['uid'] in uids)]
    if gone:
        write_links(paths, [ln for ln in links if ln not in gone])
    return [ln['uid'] for ln in gone]
