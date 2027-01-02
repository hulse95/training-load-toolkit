"""alcohol.csv: the days the athlete drank alcohol (ADR 0116). The only module that reads or writes it. A day without a
row is a day without alcohol."""
import csv, io, math, os
from datetime import date

from trainingload.platform import files
from trainingload.platform.errors import ConfigError

NAME = 'alcohol.csv'
COLUMNS = ['date', 'drinks']
EDITABLE = COLUMNS[1:]
MOST = 50   # drinks in a day: more is a typing mistake


def file_path(paths):
    return paths.alcohol_file


def _number(text):
    try:
        v = float(text)
    except ValueError:
        return None
    return v if math.isfinite(v) else None


def tidy(fields):
    """A day's fields as text."""
    e = {k: '' if fields.get(k) is None else str(fields[k]).strip() for k in EDITABLE}
    n = _number(e['drinks'])
    return dict(e, drinks=f'{n:g}') if n is not None else e


def check(e):
    """The problems with a day's fields, [] if none."""
    n = _number(e['drinks'])
    if not e['drinks'] or n is not None and 0 < n <= MOST:
        return []
    return [f'drinks: a number above 0, at most {MOST}, or blank (a day without alcohol needs no row)']


def read(paths):
    """([day], [problem]): the days that can be used, each a dict of COLUMNS, oldest first."""
    if not os.path.exists(paths.alcohol_file):
        return [], []
    try:
        rd = csv.DictReader(io.StringIO(files.read_user_text(paths.alcohol_file)))
    except ConfigError as err:
        return [], [str(err)]
    if 'date' not in (rd.fieldnames or ()):
        return [], [f"{NAME}: the first line must name the columns ({','.join(COLUMNS)})"]
    out: dict[str, dict] = {}
    problems = []
    for n, r in enumerate(rd, start=2):
        if not any(isinstance(v, str) and v.strip() for v in r.values()):
            continue
        if (r.get('alcohol') or '').strip().lower() == 'no':   # a day without, as Dashboard 1.96.0 could write: the same as no row
            continue
        e = tidy(r)
        bad = check(e)
        try:
            day = str(date.fromisoformat((r.get('date') or '').strip()))
        except ValueError:
            day, bad = '', ['date: YYYY-MM-DD', *bad]
        if day in out:
            bad.append(f'{day} is there twice')
        if bad:
            problems.append(f"{NAME} line {n}: {'; '.join(bad)}")
            continue
        out[day] = dict(date=day, **e)
    return [out[k] for k in sorted(out)], problems


def write(paths, days):
    if days:
        files.write_csv(paths.alcohol_file, COLUMNS, [[e[c] for c in COLUMNS] for e in sorted(days, key=lambda e: e['date'])], encoding='utf-8-sig')   # the BOM tells Excel it's UTF-8
    elif os.path.exists(paths.alcohol_file):
        os.remove(paths.alcohol_file)


def show(e):
    """A day of the log, in words."""
    if not e:
        return 'nothing'
    return 'alcohol' + (f", {e['drinks']} drink{'' if e['drinks'] == '1' else 's'}" if e['drinks'] else '')
