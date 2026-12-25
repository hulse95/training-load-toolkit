"""injuries.csv: the athlete's past and recurring injuries (ADR 0087). The only module that reads or writes it. A record to
be reminded by, not a limit: one that restricts training now is an event with limits (athlete/events.py)."""
import csv, hashlib, io, os

from trainingload.platform import files
from trainingload.platform.errors import ConfigError

NAME = 'injuries.csv'
COLUMNS = ['id', 'area', 'side', 'what', 'when', 'status', 'sets_off', 'helps', 'notes']
EDITABLE = COLUMNS[1:]
SIDES = ('left', 'right', 'both')
STATUSES = ('resolved', 'recurring', 'managing')
# what a planned session can be checked for; anything else that sets it off (descents, cold) goes in the notes
SETS_OFF = ('run', 'long_run', 'hard_run', 'long_ride', 'hard_ride', 'strength', 'swim')
MOST = 300   # characters in a field


def file_path(paths):
    return paths.injuries_file


def check(e):
    """The problems with an entry's fields, [] if none."""
    out = [f'{k}: at most {MOST} characters' for k in EDITABLE if len(e.get(k) or '') > MOST]
    if not e.get('area'):
        out.append('area: required, e.g. ankle')
    if e.get('side') and e['side'] not in SIDES:
        out.append(f"side: one of {', '.join(SIDES)}, or blank")
    if e.get('status') not in STATUSES:
        out.append(f"status: one of {', '.join(STATUSES)}")
    odd = [x for x in (e.get('sets_off') or '').split() if x not in SETS_OFF]
    if odd:
        out.append(f"sets_off: {', '.join(odd)} not known; any of {', '.join(SETS_OFF)}")
    return out


def tidy(fields):
    """Entry fields as text: sets_off from a list or a comma-separated text, in SETS_OFF's order; status resolved if blank."""
    e = {k: '' if fields.get(k) is None else ' '.join(str(fields[k]).split()) if k != 'sets_off' else fields[k] for k in EDITABLE}
    off = e['sets_off'] if isinstance(e['sets_off'], (list, tuple)) else str(e['sets_off']).replace(',', ' ').split()
    e['sets_off'] = ' '.join(sorted(dict.fromkeys(map(str, off)), key=lambda x: SETS_OFF.index(x) if x in SETS_OFF else len(SETS_OFF)))
    e['side'], e['status'] = e['side'].lower(), e['status'].lower() or 'resolved'
    return e


def new_id(e, taken):
    """inj- and a hash of the entry: the same for a preview and for writing it."""
    n = 0
    while True:
        out = 'inj-' + hashlib.sha256('\n'.join([*(e[k] for k in EDITABLE), str(n)]).encode()).hexdigest()[:8]
        if out not in taken:
            return out
        n += 1


def read(paths):
    """([entry], [problem]): the entries that can be used, each a dict of COLUMNS, in the file's order."""
    if not os.path.exists(paths.injuries_file):
        return [], []
    try:
        rd = csv.DictReader(io.StringIO(files.read_user_text(paths.injuries_file)))
    except ConfigError as err:
        return [], [str(err)]
    if not {'id', 'area'} <= set(rd.fieldnames or ()):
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
    return out, problems


def write(paths, entries):
    if entries:
        files.write_csv(paths.injuries_file, COLUMNS, [[e[c] for c in COLUMNS] for e in entries], encoding='utf-8-sig')   # the BOM tells Excel it's UTF-8
    elif os.path.exists(paths.injuries_file):
        os.remove(paths.injuries_file)
