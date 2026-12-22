"""A session's structure as data (ADR 0034): the steps the plan library builds, stored in sessions.csv's `steps`
column so every view of a session (the text in the athlete's units, a Zwift or Garmin workout file, the targets a
done session is scored against) comes from the same steps, and an edited, moved or pinned session keeps them.

In memory (plan/library.py) a step is (minutes, target, label) or ('repeat', times, [steps]); a target is a zone name
("z2") or (low, high) fractions of the sport's anchor (FTP, threshold pace). Stored as compact JSON:

  [{"m": 15, "t": "z2"}, {"x": 4, "s": [{"m": 8, "t": [0.95, 1.0], "l": "work"}, {"m": 4, "t": "z1"}]}]

m minutes, t target, l label (optional), x repeats of s. A strength exercise (ADR 0035) is its prescription:
{"e": "back_squat", "sets": 4, "reps": 5, "pct": 0.82, "rir": 2, "rpe": 8, "rest": 150} (sec for a hold, bw for
bodyweight only); in memory ('exercise', that dict). Blank: a session with no structured steps (written by hand,
or from a plan made before steps were stored).

Written by hand (ADR 0068), parse() reads and text() writes: "15m z2, 4x(8m 95-100% / 4m z1), 10m z1".
"""
import json
import re

from trainingload.platform.errors import DataError


def encode(steps):
    """Steps -> the sessions.csv text ('' for none)."""
    return json.dumps([_out(s) for s in steps], separators=(',', ':')) if steps else ''


def _out(step):
    if step[0] == 'exercise':   # a strength exercise (ADR 0035): its prescription as it is
        return {k: _num(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else v for k, v in step[1].items()}
    if step[0] == 'repeat':
        return {'x': step[1], 's': [_out(x) for x in step[2]]}
    m, target, label = step
    d = {'m': _num(m), 't': [_num(v) for v in target] if isinstance(target, (tuple, list)) else target}
    if label:
        d['l'] = label
    return d


def _num(x):
    x = round(float(x), 3)
    return int(x) if x == int(x) else x


def decode(text, where='sessions.csv'):
    """The sessions.csv text -> steps ([] for blank). A cell that isn't steps raises DataError saying where."""
    if not (text or '').strip():
        return []
    try:
        return [_in(x) for x in json.loads(text)]
    except (ValueError, TypeError, KeyError, AttributeError) as e:
        raise DataError(f'{where}: the steps column is not a list of steps ({e}). Clear the cell to keep the session '
                        'without them.')


def _in(d):
    if 'e' in d:
        return ('exercise', {k: v for k, v in d.items()})
    if 'x' in d:
        return ('repeat', int(d['x']), [_in(x) for x in d['s']])
    t = d['t']
    return (float(d['m']), tuple(float(v) for v in t) if isinstance(t, list) else str(t), d.get('l', ''))


# ---------------------------------------------------------------- a workout as the athlete writes it (ADR 0068)
WORDS = {'recovery': 'z1', 'easy': 'z2', 'endurance': 'z2', 'steady': 'z2', 'tempo': 'z3', 'sweet spot': (0.87, 0.92),
         'threshold': 'z4', 'vo2max': 'z5', 'vo2': 'z5', 'anaerobic': 'z6'}
EXAMPLE = '15m z2, 4x(8m 95-100% / 4m z1), 10m z1'
MAX_REPS, MAX_MIN = 60, 12 * 60
_TIME = re.compile(r'(?:(\d+(?:\.\d+)?)\s*h(?:ours?|rs?|r)?)?\s*(?:(\d+(?:\.\d+)?)\s*m(?:in(?:ute)?s?)?)?\s*(?:(\d+)\s*s(?:ec(?:ond)?s?)?)?(?=\s|$|@)', re.I)
_N = r'(\d+(?:\.\d+)?)'
_PACE = r'(\d{1,2}):([0-5]\d)'


def parse(written, sport='bike', ftp_w=None, pace_s=None):
    """What the athlete wrote -> steps. Steps are split by commas, semicolons, dots (·) or new lines; a repeat is
    4x(work / rest). A step is a time (8m, 90s, 1h30m) and a target: a zone (z4), a word (easy, threshold), a share of FTP
    or threshold speed (95-100%), watts (240-255W, a ride: needs ftp_w) or pace (4:05-4:10/km, a run: needs pace_s), and
    a note in brackets if wanted. DataError says which part can't be read."""
    raw = re.sub(r'/\s*km\b', 'km', str(written or ''), flags=re.I).replace('×', 'x').replace('–', '-')
    raw = re.sub(r'(\d\s*h)([0-5]?\d)(?=\s|$)', r'\1\2m', raw, flags=re.I)   # 1h30
    steps = _steps(raw, ',;·\n', dict(sport=sport, ftp_w=ftp_w, pace_s=pace_s))
    if not steps:
        raise DataError(f'workout: write its steps, e.g. "{EXAMPLE}"')
    total = _total(steps)
    if not 0 < total <= MAX_MIN:
        raise DataError(f'workout: {total / 60:.1f} h is more than a day\'s session ({MAX_MIN // 60} h at most).')
    return steps


def _total(steps):
    return sum(s[1] * _total(s[2]) if s[0] == 'repeat' else s[0] for s in steps)


def _split(s, seps):
    """s at any of seps outside brackets, blanks left out."""
    out, depth, cur = [], 0, ''
    for c in s:
        depth += (c == '(') - (c == ')')
        if depth < 0:
            break
        if c in seps and not depth:
            out.append(cur)
            cur = ''
        else:
            cur += c
    if depth:
        raise DataError(f'workout: the brackets in {s.strip()!r} don\'t match.')
    return [x.strip() for x in [*out, cur] if x.strip()]


def _steps(s, seps, anchors, depth=0):
    out = []
    for part in _split(s, seps):
        m = re.match(r'(\d+)\s*x\s*(.+)$', part, re.I | re.S)
        if not m:
            out.append(_step(part, anchors))
            continue
        n, inner = int(m[1]), m[2].strip()
        if not 1 <= n <= MAX_REPS:
            raise DataError(f'workout: {part!r} repeats {n} times (1 to {MAX_REPS}).')
        if depth > 1:
            raise DataError(f'workout: {part!r}: repeats go two deep at most.')
        if inner.startswith('(') and inner.endswith(')') and _whole(inner):
            inner = inner[1:-1]
        steps = _steps(inner, '/,;·\n', anchors, depth + 1)
        if not steps:
            raise DataError(f'workout: {part!r} repeats nothing.')
        out.append(('repeat', n, steps))
    return out


def _whole(s):
    """Whether the bracket s opens with closes at its end."""
    depth = 0
    for i, c in enumerate(s):
        depth += (c == '(') - (c == ')')
        if not depth:
            return i == len(s) - 1
    return False


def _step(part, anchors):
    m = _TIME.match(part)
    if not m or not any(m.groups()):
        raise DataError(f'workout: {part!r} needs a time first, e.g. 8m, 90s or 1h30m, then how hard: "8m z4".')
    minutes = float(m[1] or 0) * 60 + float(m[2] or 0) + float(m[3] or 0) / 60
    rest, label = part[m.end():].strip().lstrip('@').strip(), ''
    note = re.search(r'\(([^()]*)\)$', rest)
    if note:
        rest, label = rest[:note.start()].strip(), note[1].strip()
    if minutes <= 0:
        raise DataError(f'workout: {part!r} lasts no time.')
    return (round(minutes, 3), _target(rest, part, anchors), label)


def _target(s, part, anchors):
    low = ' '.join(s.lower().split())
    if low in WORDS:
        return WORDS[low]
    if re.fullmatch(r'z[1-6]', low):
        return low
    sport = anchors['sport']
    m = re.fullmatch(_N + r'\s*%?\s*(?:-\s*' + _N + r'\s*)?%', low)
    if m:
        lo, hi = float(m[1]) / 100, float(m[2] or m[1]) / 100
    elif m := re.fullmatch(_N + r'\s*w?\s*(?:-\s*' + _N + r'\s*)?w(?:atts)?', low):
        if sport != 'bike' or not anchors['ftp_w']:
            raise DataError(f'workout: {part!r}: watts are for a ride, with your FTP recorded. Use a zone or % instead.')
        lo, hi = float(m[1]) / anchors['ftp_w'], float(m[2] or m[1]) / anchors['ftp_w']
    elif m := re.fullmatch(_PACE + r'\s*(?:-\s*' + _PACE + r'\s*)?(?:km)?', low):
        if sport != 'run' or not anchors['pace_s']:
            raise DataError(f'workout: {part!r}: a pace is for a run, with your threshold pace recorded. Use a zone or % instead.')
        a = int(m[1]) * 60 + int(m[2])
        b = int(m[3]) * 60 + int(m[4]) if m[3] else a
        if not a or not b:
            raise DataError(f'workout: {part!r}: 0:00 is not a pace.')
        lo, hi = anchors['pace_s'] / a, anchors['pace_s'] / b
    else:
        raise DataError(f'workout: {part!r}: how hard? A zone (z1 to z6), a share of threshold (95-100%), watts (250W), a '
                        f'pace (4:10/km) or a word ({", ".join(list(WORDS)[:6])}), not {s!r}.')
    lo, hi = sorted((round(lo, 3), round(hi, 3)))
    if not 0.3 <= lo <= hi <= 3:
        raise DataError(f'workout: {part!r} is {lo * 100:.0f}-{hi * 100:.0f}% of threshold: 30 to 300% can be planned.')
    return (lo, hi)


def text(steps):
    """Steps as parse() reads them ('' for a strength session's exercises), to edit."""
    return '' if any(s[0] == 'exercise' for s in steps) else ', '.join(_written(s) for s in steps)


def _written(s):
    if s[0] == 'repeat':
        return f"{s[1]}x({' / '.join(_written(x) for x in s[2])})"
    m, target, label = s
    secs = round(m * 60)
    dur = ''.join(f'{n}{u}' for n, u in ((secs // 3600, 'h'), (secs % 3600 // 60, 'm'), (secs % 60, 's')) if n)
    if isinstance(target, tuple):
        lo, hi = (f'{round(x * 100, 1):g}' for x in target)
        target = f'{lo}%' if lo == hi else f'{lo}-{hi}%'
    label = ' '.join(re.sub(r'[()]', ' ', label or '').split())
    return f'{dur} {target}' + (f' ({label})' if label else '')
