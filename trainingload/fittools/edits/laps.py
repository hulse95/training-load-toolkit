"""Laps again: every so far or so long (5 km, 10 min), or at places you name. The laps there were are replaced;
the session stays as it is, and its lap count follows."""
import re

from trainingload.fittools import edit, profile as P, structure as S
from trainingload.fittools.edits import shift
from trainingload.fittools.model import Message
from trainingload.platform.errors import DataError

# a lap's layout when the file has none to copy
LAP_FIELDS = [(P.TIMESTAMP, 4, 0x86), (254, 2, 0x84), (0, 1, 0x00), (1, 1, 0x00), (2, 4, 0x86), (7, 4, 0x86),
              (8, 4, 0x86), (9, 4, 0x86), (11, 2, 0x84), (15, 1, 0x02), (16, 1, 0x02), (17, 1, 0x02), (18, 1, 0x02),
              (19, 2, 0x84), (20, 2, 0x84), (21, 2, 0x84), (22, 2, 0x84), (24, 1, 0x00), (25, 1, 0x00),
              (33, 2, 0x84), (39, 1, 0x00)]
MAX_LAPS = 1000


def boundaries(f, every=None, at=None):
    """The starts of the new laps after the first, as timestamps, and the lap_trigger to give them."""
    recs = S.records(f)
    if not recs:
        raise DataError('The file has no records to put laps in.')
    if (every is None) == (at is None):
        raise DataError('Say where the laps go: --every 5km or 10m, or --at +10m,+25m (or distances, 12km).')
    if at is not None:
        cuts = sorted({S.point(f, x, recs) for x in str(at).split(',') if x.strip()})
        return [t for t in cuts if recs[0][0] < t <= recs[-1][0]], S.TRIGGERS['manual']
    m = re.fullmatch(r'\s*(\d+(?:\.\d+)?)\s*(km|mi)\s*', str(every))
    if m:
        step = float(m.group(1)) * (1000 if m.group(2) == 'km' else 1609.344)
        d0 = recs[0][1]
        if d0 is None or recs[-1][1] is None:
            raise DataError('The file has no distance: give laps --every in time (10m) instead.')
        cuts, k = [], 1
        for t, d, _ in recs:
            if d is not None and d - d0 >= k * step:
                cuts.append(t)
                k += 1
        return cuts, S.TRIGGERS['distance']
    step_s = shift.seconds(every)
    if step_s <= 0:
        raise DataError('--every is a distance (5km, 1mi) or a time (10m, 1h).')
    return list(range(recs[0][0] + step_s, recs[-1][0] + 1, step_s)), S.TRIGGERS['time']


def laps(f, every=None, at=None):
    items = S.items(f)
    session = f.first(P.SESSION)
    if session is None:
        raise DataError('The file has no session to put laps in: tl fit repair builds one.')
    cuts, trigger = boundaries(f, every, at)
    if len(cuts) + 1 > MAX_LAPS:
        raise DataError(f'That would make {len(cuts) + 1} laps; at most {MAX_LAPS}.')
    recs = S.records(f)
    template = _lap_layout(f)
    end = S.end_of(session) or recs[-1][0]
    starts = [recs[0][0]] + [t for t in cuts if recs[0][0] < t < end]   # within the session: records after it aren't
    sv = session.values()
    new_laps = []
    for n, a in enumerate(starts):
        b = starts[n + 1] if n + 1 < len(starts) else end   # laps meet: each ends where the next begins
        mine = S.between(recs, a, b)
        last = n == len(starts) - 1
        lap = S.message(template, {P.TIMESTAMP: b, 254: n, 0: S.EVENT_LAP, 1: S.STOP, 2: a,
                                   24: S.TRIGGERS['session_end'] if last else trigger,
                                   25: sv.get('sport'), 39: sv.get('sub_sport')})
        new_laps.append((lap, mine, a, b))
    old = sum(1 for _ in f.messages(P.LAP))
    out = [i for i in items if not (isinstance(i, Message) and i.num == P.LAP)]
    at_session = next(n for n, i in enumerate(out) if i is session)
    out = out[:at_session] + [lap for lap, *_ in new_laps] + out[at_session:]
    f2 = S.with_items(f, out)
    total = sv.get('total_elapsed_time') or None
    paused = (sv.get('total_elapsed_time') or 0) - (sv.get('total_timer_time') or 0) > 1   # as the session was
    f2 = S.rebuild_many(f2, [(lap, mine, a, b, None, paused) for lap, mine, a, b in new_laps])
    f2 = _calories(f2, sv, total)
    f2 = S.partition(S.renumber_laps(f2))
    return edit.Edited(S.settle(f2), [f'{len(new_laps)} lap(s) in place of {old}'])


def _lap_layout(f):
    """The file's own lap layout, with any of LAP_FIELDS it lacks (message number, trigger...) added."""
    d = next((m.definition for m in f.messages(P.LAP)), None)
    if d is None:
        return S.layout(P.LAP, LAP_FIELDS)
    have = {x[0] for x in d.fields}
    return S.layout(P.LAP, list(d.fields) + [x for x in LAP_FIELDS if x[0] not in have], local=d.local) \
        if not d.dev_fields else S.layout(P.LAP, LAP_FIELDS)


def _calories(f, sv, total):
    """Each lap gets the session's calories in proportion to its time (the device's own split is gone)."""
    cal = sv.get('total_calories')
    if cal is None or not total:
        return f
    return edit.update(f, lambda m: edit.with_values(m, {11: int(round(cal * (m.get('total_elapsed_time') or 0) / total))})
                       if m.num == P.LAP else m)
