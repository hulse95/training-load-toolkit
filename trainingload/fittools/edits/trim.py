"""Keep only part of an activity (trim: the drive home recorded after the ride), or take a stretch out of the middle
(cut: a lift, a ferry, a car ride between two parts). The laps and the session are built again from the records
that are left; a cut becomes a pause, and the distance after it carries on from where it stopped."""
from trainingload.fittools import edit, profile as P, structure as S
from trainingload.fittools.model import Message
from trainingload.platform.errors import DataError

# messages about a moment of the ride (a split, a ClimbPro climb, an MTB jump, a segment, GPS metadata): one outside
# what is kept goes with the records it was about
MOMENTS = {312, 317, 285, 142, 160}


def trim(f, start, end):
    """Keep what is from start to end (timestamps, inclusive)."""
    items = S.items(f)
    recs = S.records(f)
    kept = [r for r in recs if start <= r[0] <= end]
    if not kept:
        raise DataError('Nothing would be left: no records fall between those two places.')
    first, last = kept[0][0], kept[-1][0]
    out, started = [], False
    for i in items:
        if isinstance(i, Message):
            i = _keep(i, first, last)
            if i is None:
                continue
            if _timer_start_at(i, first):   # several starts moved onto the new first moment: one is enough
                if started:
                    continue
                started = True
        out.append(i)
    f2 = S.with_items(f, out)
    f2 = _rebuild_all(f, f2, first, last, pauses_from_cut=None)
    dropped = len(recs) - len(kept)
    return edit.Edited(S.settle(f2), [f'kept {S.when(first)} to {S.when(last)}: {dropped:,} record(s) taken off; '
                                      'laps and session built again from what is left'])


def _timer_start_at(m, t):
    if m.num != P.EVENT or m.timestamp != t:
        return False
    v = m.values()
    return v.get('event') == S.EVENT_TIMER and v.get('event_type') == S.START


def _keep(m, first, last):
    """m inside [first, last] as it should be after a trim: None to drop it."""
    t = m.timestamp
    if m.num in MOMENTS and t is not None and not first <= t <= last:
        return None
    if m.num in (P.RECORD, P.LENGTH):
        return m if t is not None and first <= t <= last else (m if t is None else None)
    if m.num == P.EVENT and t is not None:
        if first <= t <= last:
            return m
        v = m.values()
        if v.get('event') == S.EVENT_TIMER and v.get('event_type') == S.START and t < first:
            return edit.with_values(m, {P.TIMESTAMP: first})
        if v.get('event') == S.EVENT_TIMER and v.get('event_type') in (S.STOP, S.STOP_ALL) and t > last:
            return edit.with_values(m, {P.TIMESTAMP: last})
        return None
    if m.num == P.LAP:
        start, end = m.get('start_time'), S.end_of(m)
        return m if start is None or end is None or (start <= last and end >= first) else None
    return m


def cut(f, start, end):
    """Take out what is strictly between start and end: a pause there instead, and no distance."""
    items = S.items(f)
    recs = S.records(f)
    before = [r for r in recs if r[0] <= start]
    after = [r for r in recs if r[0] >= end]
    if not before or not after:
        raise DataError('A cut needs records before and after it: to take off a start or an end, use trim.')
    if len(before) + len(after) == len(recs):
        raise DataError('There are no records between those two places to take out.')
    last_before, first_after = before[-1], after[0]
    gone = (first_after[1] - last_before[1]) if first_after[1] is not None and last_before[1] is not None else 0
    out = []
    for i in items:
        if isinstance(i, Message):
            t = i.timestamp
            if i.num in (P.RECORD, P.LENGTH, P.EVENT, *MOMENTS) and t is not None and last_before[0] < t < first_after[0]:
                continue   # splits, climbs, GPS metadata of the stretch go with its records
            if i.num == P.LAP and i.get('start_time') is not None and t is not None and \
                    i.get('start_time') > last_before[0] and t < first_after[0]:
                continue   # a lap wholly inside the cut
            if i.num == P.RECORD and gone and t is not None and t >= first_after[0] and i.get('distance') is not None:
                i = edit.with_values(i, {5: edit.to_raw(P.RECORD, 5, i.get('distance') - gone)})
        out.append(i)
        if i is last_before[2]:
            out.append(_timer_event(f, last_before[0], S.STOP_ALL))
    out = _start_after(out, f, first_after[0])
    f2 = S.with_items(f, out)
    f2 = _rebuild_all(f, f2, recs[0][0], recs[-1][0], pauses_from_cut=True)
    took = len(recs) - len(before) - len(after)
    return edit.Edited(S.settle(f2), [f'took out {S.when(last_before[0])} to {S.when(first_after[0])}: {took:,} record(s)'
                                      + (f', {gone / 1000:.2f} km' if gone else '') + '; a pause there now'])


def _start_after(items, f, t):
    """A timer start event just before the first record at t."""
    for n, i in enumerate(items):
        if isinstance(i, Message) and i.num == P.RECORD and i.timestamp == t:
            return items[:n] + [_timer_event(f, t, S.START)] + items[n:]
    return items


def _timer_event(f, t, kind):
    """A timer event (start, or stop all) at t, in the file's own event layout if it has one with those fields."""
    d = next((m.definition for m in f.messages(P.EVENT)   # not one with developer fields: they'd need bytes too
              if {P.TIMESTAMP, 0, 1} <= {x[0] for x in m.definition.fields} and not m.definition.dev_fields), None)
    d = d or S.layout(P.EVENT, [(P.TIMESTAMP, 4, 0x86), (0, 1, 0x00), (1, 1, 0x00), (4, 1, 0x02)])
    return S.message(d, {P.TIMESTAMP: t, 0: S.EVENT_TIMER, 1: kind, 4: 0})


def _rebuild_all(f0, f, first, last, pauses_from_cut):
    """Laps, the session and the activity of f built again from its records; calories in proportion to time."""
    recs = S.records(f)
    old = f0.first(P.SESSION)
    laps = list(f.messages(P.LAP))
    empty = {id(lap) for lap in laps if len(laps) > 1 and
             min(S.end_of(lap) or last, last) <= max(lap.get('start_time') or first, first)}   # the trim left no time in
    if empty:
        f = S.with_items(f, [i for i in S.items(f) if id(i) not in empty])
    jobs = []
    for lap in laps:
        a, b = max(lap.get('start_time') or first, first), min(S.end_of(lap) or last, last)
        mine = S.between(recs, a, b)
        if id(lap) not in empty and mine:
            jobs.append((lap, mine, a, b, _share(lap, a, b), pauses_from_cut))
    f = S.rebuild_many(f, jobs)
    s = f.first(P.SESSION)
    if s is not None:
        # where the session ended, unless the trim took the end off
        end = max(last, S.end_of(old)) if old is not None and S.end_of(old) is not None and \
            last >= S.records(f0)[-1][0] else last
        f = S.rebuild(f, s, recs, recs[0][0], end, _share(old, recs[0][0], end), pauses=pauses_from_cut)
    f = S.partition(S.renumber_laps(f))
    return S.finish_activity(f)


def _share(m, a, b):
    old = m.get('total_elapsed_time') if m is not None else None
    return (b - a) / old if old else None
