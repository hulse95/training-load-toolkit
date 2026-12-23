"""activity_corrections.csv: the athlete's corrections to activities (ADR 0036). The only module that reads or writes it.

One row per activity, keyed by its uid in the master ("garmin:123"). Each correctable column is empty when the source's
value stands:
  sport  a canonical sport (domain/schema.SPORTS; checked where corrections are applied, as platform imports nothing)
  tss    the session's load: a number (TSS), rpe:<0-10> (scored from the session's time and effort), or ftp (from its
         power and your FTP that day, not the source's score, which rested on another FTP; ADR 0077)
  race   yes / no
  name   text
  timezone  where it was recorded (America/New_York): its start by the clocks there, worked out from its UTC start
then a note (why) and when it was written. Corrections never touch the extracts or the master: the analysis overlays
them (analysis/compute.corrected). A row with nothing left to correct is dropped.
"""
import csv, io, os, re

from trainingload.platform import files
from trainingload.platform.errors import ConfigError

COLUMNS = ['uid', 'sport', 'tss', 'race', 'name', 'note', 'at', 'timezone']
FIELDS = ('sport', 'tss', 'race', 'name', 'timezone')          # what can be corrected
UID_RE = re.compile(r'^[a-z][a-z0-9_]*:\S+$')
SPORT_RE = re.compile(r'^[a-z][a-z_]*$')
YES, NO = ('yes', 'true', 'y', '1'), ('no', 'false', 'n', '0')


def file_path(paths):
    return paths.activity_corrections_file


def parse_tss(text):
    """'45' -> dict(manual_tss=45.0); 'rpe:7' -> dict(rpe=7.0); 'ftp' -> dict(rescore=True). Raises ValueError with
    what is wrong."""
    t = str(text).strip().lower()
    if t == 'ftp':
        return dict(rescore=True)
    if t.startswith('rpe:'):
        v = float(t[4:])
        if not 0 <= v <= 10:
            raise ValueError('an RPE is from 0 to 10')
        return dict(rpe=v)
    v = float(t)
    if not 0 <= v <= 1000:
        raise ValueError('a TSS is from 0 to 1000')
    return dict(manual_tss=v)


def tss_text(c):
    """The tss column for a correction: '45', 'rpe:7', 'ftp' or ''."""
    if c.get('rescore'):
        return 'ftp'
    if c.get('rpe') is not None:
        return f"rpe:{c['rpe']:g}"
    if c.get('manual_tss') is not None:
        return f"{c['manual_tss']:g}"
    return ''


def parse_race(text):
    t = str(text).strip().lower()
    if t in YES:
        return True
    if t in NO:
        return False
    raise ValueError('race is yes or no')


def _row(r, i, problems):
    """One parsed correction from a CSV row, or None (with the problem appended)."""
    uid = r.get('uid', '')
    where = f'activity_corrections.csv line {i}'
    if not UID_RE.match(uid):
        problems.append(f'{where}: uid {uid!r} is not an activity id like garmin:123')
        return None
    c = dict(uid=uid, sport=r.get('sport') or None, manual_tss=None, rpe=None, rescore=None, race=None, name=r.get('name') or None,
             note=r.get('note', ''), at=r.get('at', ''), timezone=r.get('timezone') or None)
    if c['sport'] and not SPORT_RE.match(c['sport']):
        problems.append(f"{where}: sport {c['sport']!r} is not a sport name like strength")
        return None
    try:
        if r.get('tss'):
            c.update(parse_tss(r['tss']))
        if r.get('race'):
            c['race'] = parse_race(r['race'])
    except ValueError as e:
        problems.append(f'{where}: {e}')
        return None
    return c


def read(paths):
    """([correction], problems). A correction: {uid, sport, manual_tss, rpe, race, name, note, at}, None where the
    source's value stands. A uid repeated: the later row wins, and it's reported. No file: ([], [])."""
    path = paths.activity_corrections_file
    if not os.path.exists(path):
        return [], []
    try:
        names, rows, lines = files.read_user_csv(path)
    except ConfigError as e:
        return [], [str(e)]
    head = [h.strip().lower() for h in names]
    if 'uid' not in head:
        return [], [f"activity_corrections.csv: the first line must name the columns ({','.join(COLUMNS)})"]
    out, problems = {}, []
    for i, r in zip(lines, rows):
        r = {k.strip().lower(): (v or '').strip() for k, v in r.items() if k}
        if not any(r.values()) or r.get('uid', '').startswith('#'):
            continue
        c = _row(r, i, problems)
        if c is None:
            continue
        if c['uid'] in out:
            problems.append(f"activity_corrections.csv line {i}: {c['uid']} is corrected twice; this row is used")
        out[c['uid']] = c
    return list(out.values()), problems


def corrected_fields(c):
    """The fields a correction changes, in FIELDS order: ['sport', 'tss']."""
    has = dict(sport=c.get('sport'), tss=tss_text(c) or None, race=c.get('race'), name=c.get('name'),
               timezone=c.get('timezone'))
    return [f for f in FIELDS if has[f] is not None]


def _cells(c):
    """{column: text} of one correction as the file holds it."""
    return dict(uid=c['uid'], sport=c.get('sport') or '', tss=tss_text(c),
                race='' if c.get('race') is None else ('yes' if c['race'] else 'no'), name=c.get('name') or '',
                note=c.get('note') or '', at=c.get('at') or '', timezone=c.get('timezone') or '')


def write(paths, corrections):
    rows = sorted((c for c in corrections if corrected_fields(c)), key=lambda c: c['uid'])
    files.write_csv(paths.activity_corrections_file, COLUMNS, [[_cells(c)[k] for k in COLUMNS] for c in rows],
                    encoding='utf-8-sig')


def _rewrite(paths, uid, correction):
    """Put one activity's row (correction None: take it out) and leave every other line as the athlete wrote it:
    order, commented-out rows, blank lines and their own columns (as events.csv is edited)."""
    path = paths.activity_corrections_file
    if not os.path.exists(path):
        return write(paths, [correction] if correction else [])
    raw = list(csv.reader(io.StringIO(files.read_user_text(path), newline='')))
    head = raw[0] if raw else list(COLUMNS)
    norm = [h.strip().lower() for h in head]
    for c in COLUMNS:   # a column the file lacks: added
        if c not in norm:
            norm.append(c)
            head.append(c)
    at = {c: norm.index(c) for c in COLUMNS}
    new = _cells(correction) if correction and corrected_fields(correction) else None
    out, placed = [head], False
    for row in raw[1:]:
        ours = len(row) > at['uid'] and row[at['uid']].strip() == uid
        if not ours:
            out.append(row)
        elif new and not placed:   # its row, in its place, with the athlete's own columns kept
            row = row + [''] * (len(head) - len(row))
            for c, i in at.items():
                row[i] = new[c]
            out.append(row)
            placed = True
    if new and not placed:
        row = [''] * len(head)
        for c, i in at.items():
            row[i] = new[c]
        out.append(row)
    files.write_csv(path, out[0], out[1:], encoding='utf-8-sig')


def require(paths):
    """The corrections, for changing them: a file with problems is refused, so nothing in it is lost."""
    have, problems = read(paths)
    if problems:
        raise ConfigError(f'activity_corrections.csv has {len(problems)} problem(s); fix them first:', problems)
    return have


def put(paths, correction):
    """Write one activity's correction in place of any it had (its other rows untouched). A correction with nothing
    to correct removes the row."""
    require(paths)   # a file with problems is refused, so nothing in it is lost
    _rewrite(paths, correction['uid'], correction)


def put_all(paths, corrections):
    for c in corrections:
        put(paths, c)


def remove(paths, uid):
    """Remove an activity's row; returns whether it had one."""
    have = require(paths)
    if any(c['uid'] == uid for c in have):
        _rewrite(paths, uid, None)
        return True
    return False
