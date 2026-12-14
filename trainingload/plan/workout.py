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
"""
import json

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
