"""lab_tests.csv: what a laboratory measured (ADR 0096), one row per test and sport. The only module that reads or writes it.
A record: nothing in the analysis or a plan reads it. Its values count once the athlete records them as thresholds or zones."""
import csv, hashlib, io, os, re

from trainingload.athlete import config_checks as cc
from trainingload.platform import files
from trainingload.platform.errors import ConfigError

NAME = 'lab_tests.csv'
COLUMNS = ['id', 'date', 'sport', 'lab', 'vo2max', 'weight_kg', 'max_hr', 'lt1', 'lt1_hr', 'lt2', 'lt2_hr', 'threshold', 'zones', 'zones_hr', 'notes']
EDITABLE = COLUMNS[1:]
MEASURED = COLUMNS[4:14]
SPORTS = ('bike', 'run')
RANGES = {'vo2max': (15, 100), 'weight_kg': (30, 250), 'max_hr': (100, 240), 'lt1_hr': (60, 230), 'lt2_hr': (60, 230)}
MOST = 300   # characters in a field


def file_path(paths):
    return paths.lab_tests_file


def value(sport, v):
    """An intensity as a number: watts for a ride, seconds per km for a run ('4:20'). None: neither."""
    if sport == 'run':
        n = cc.pace_seconds(v) if ':' in v else None
        return n if n and 120 <= n <= 1200 else None
    n = _number(v)
    return n if n and 30 <= n <= 700 else None


def _number(v):
    try:
        n = float(v)
    except ValueError:
        return None
    return n if abs(n) < 1e6 else None   # not nan or inf either


def tops(e, field):
    """The tops of the lab's zones, lowest first, as numbers; None: not 4 or 5 of them, each harder than the one before."""
    parts = e[field].split()
    got = [n for v in parts if (n := value(e['sport'], v) if field == 'zones' else _number(v))]
    rising = got if field == 'zones_hr' or e['sport'] == 'bike' else got[::-1]
    return got if len(got) == len(parts) in (4, 5) and all(a < b for a, b in zip(rising, rising[1:])) else None


def check(e):
    """The problems with an entry's fields, [] if none."""
    out = [f'{k}: at most {MOST} characters' for k in EDITABLE if len(e[k]) > MOST]
    if not cc.is_date(e['date']):
        out.append('date: required, as YYYY-MM-DD')
    if e['sport'] not in SPORTS:
        return [*out, f"sport: one of {', '.join(SPORTS)}"]
    if not any(e[k] for k in MEASURED):
        out.append('give at least one result, e.g. vo2max')
    for k, (lo, hi) in RANGES.items():
        n = _number(e[k]) if e[k] else lo
        if n is None or not lo <= n <= hi:
            out.append(f'{k}: expected a number, {lo} to {hi}')
    unit = 'watts, e.g. 230' if e['sport'] == 'bike' else 'min:sec per km, e.g. 4:45'
    out += [f'{k}: expected {unit}' for k in ('lt1', 'lt2', 'threshold') if e[k] and value(e['sport'], e[k]) is None]
    out += [f'{k}: expected the tops of zones 1 to 4 or 5, each harder than the one before' for k in ('zones', 'zones_hr') if e[k] and not tops(e, k)]
    if out:
        return out
    harder = (lambda a, b: a > b) if e['sport'] == 'run' else (lambda a, b: a < b)
    if e['lt1'] and e['lt2'] and not harder(value(e['sport'], e['lt1']), value(e['sport'], e['lt2'])):
        out.append('lt2: the second threshold is harder than the first')
    hr = [(k, float(e[k])) for k in ('lt1_hr', 'lt2_hr', 'max_hr') if e[k]]
    out += [f'{b}: expected a higher heart rate than {a}' for (a, x), (b, y) in zip(hr, hr[1:]) if y <= x]
    return out


def tidy(fields):
    """Entry fields as text; zones from a list or a text with commas or spaces."""
    e = {k: '' if fields.get(k) is None else ' '.join(map(str, fields[k])) if isinstance(fields[k], (list, tuple)) else ' '.join(str(fields[k]).split())
         for k in EDITABLE}
    for k in ('zones', 'zones_hr'):
        e[k] = ' '.join(re.split(r'[,;\s]+', e[k])).strip()
    e['sport'] = e['sport'].lower()
    return e


def new_id(e, taken):
    """lab- and a hash of the entry: the same for a preview and for writing it."""
    n = 0
    while True:
        out = 'lab-' + hashlib.sha256('\n'.join([*(e[k] for k in EDITABLE), str(n)]).encode()).hexdigest()[:8]
        if out not in taken:
            return out
        n += 1


def read(paths):
    """([entry], [problem]): the entries that can be used, newest first, each a dict of COLUMNS."""
    if not os.path.exists(paths.lab_tests_file):
        return [], []
    try:
        rd = csv.DictReader(io.StringIO(files.read_user_text(paths.lab_tests_file)))
    except ConfigError as err:
        return [], [str(err)]
    if not {'id', 'date', 'sport'} <= set(rd.fieldnames or ()):
        return [], [f"{NAME}: the first line must name the columns ({','.join(COLUMNS)})"]
    out: list[dict] = []
    problems = []
    for n, r in enumerate(rd, start=2):
        if not any(isinstance(v, str) and v.strip() for v in r.values()):
            continue
        e = tidy(r)
        bad = check(e)
        if bad:
            problems.append(f"{NAME} line {n}: {'; '.join(bad)}")
            continue
        taken = {x['id'] for x in out}
        eid = (r.get('id') or '').strip()
        out.append(dict(id=eid if eid and eid not in taken else new_id(e, taken), **e))
    return sorted(out, key=lambda e: e['date'], reverse=True), problems


def write(paths, entries):
    if entries:
        files.write_csv(paths.lab_tests_file, COLUMNS, [[e[c] for c in COLUMNS] for e in entries], encoding='utf-8-sig')   # the BOM tells Excel it's UTF-8
    elif os.path.exists(paths.lab_tests_file):
        os.remove(paths.lab_tests_file)
