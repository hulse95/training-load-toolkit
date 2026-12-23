"""Pure: which activity was which planned session (ADR 0026, 0046): same sport, on the day or a day either side; and how
closely it kept to it (ADR 0074). tl plan adapt and the plan calendar both use it.
plan_matches.csv corrects a match. A planned test or race is first looked for among the activities that were one."""
import math
from datetime import timedelta
from typing import Any

from trainingload.domain.actions import names_test

SHORT = 2                    # an activity shorter than the session is this much further from it than one as much longer
SCRAP = 1 / 3                # of the planned hours: a shorter activity is the session only if nothing better is there
DONE = 0.85                  # of planned hours and TSS: done as planned


def key_by_load(hours, planned_tss):
    """Whether a session counts as key when its plan doesn't say: 75 TSS an hour or more."""
    return bool(hours and (planned_tss or 0) / hours >= 75)


def is_test(s):
    """Whether a planned session is a test: a key one called that ('Z2 45 min after the FTP test' isn't)."""
    return bool(s.get('key')) and names_test(s['session'])


def match(sessions, activities, today, overrides=()):
    """Sessions dated up to today, each with an activity or none: [dict(session, activity, status)], plus activities
    no session claimed (extras). An activity's `event`: 'test' or 'race' if it was one. overrides: [dict(date, slot, uid)] from plan_matches.csv (uid '' = missed)."""
    past = sorted((s for s in sessions if s['date'] <= today), key=lambda s: (s['date'], s['slot']))
    if not past:
        return [], []
    first = past[0]['date'] - timedelta(days=1)
    acts = [a for a in activities if first <= a['date'] <= today]
    by_uid = {a['uid']: a for a in acts}
    claimed, found = set(), {}
    forced = {(str(o['date']), int(o.get('slot') or 1)): (o.get('uid') or '').strip() for o in overrides}
    for s in past:
        uid = forced.get((str(s['date']), s['slot']))
        if uid is not None:
            found[id(s)] = by_uid.get(uid) if uid else None
            if uid:
                claimed.add(uid)
    # a test or race is the activity that was one, however long the others that day
    for kind, planned in (('test', is_test), ('race', lambda s: s.get('family') == 'race' and not is_test(s))):
        for spread in (0, 1):
            left = [s for s in past if id(s) not in found and planned(s)]
            free = [a for a in acts if a['uid'] not in claimed and a.get('event') == kind]
            for s, a in _pair(left, free, _fits(today, spread, 0)):
                found[id(s)] = a
                claimed.add(a['uid'])
    # same day first, then a day either side; a scrap of a ride only after both, so a commute doesn't take the session
    # from the long ride done the day before
    for scrap, spread in ((False, 0), (False, 1), (True, 0), (True, 1)):
        left = [s for s in past if id(s) not in found]
        free = [a for a in acts if a['uid'] not in claimed]
        for s, a in _pair(left, free, _fits(today, spread, 0 if scrap else SCRAP)):
            found[id(s)] = a
            claimed.add(a['uid'])
    out = []
    for s in past:
        a = found.get(id(s))
        if a is None:
            status = 'pending' if s['date'] == today else 'missed'
        elif is_test(s) and a.get('event') == 'test':
            status = 'done'      # it ends when you can't go on: its length says nothing
        elif a['hours'] >= DONE * s['hours'] and (not s['planned_tss'] or (a['tss'] or 0) >= DONE * s['planned_tss']):
            status = 'done'
        else:
            status = 'partial'
        out.append(dict(session=s, activity=a, status=status))
    extras = [a for a in acts if a['uid'] not in claimed]
    return out, extras


def judge(s, a, work=None):
    """How closely an activity kept to the session it was matched to: dict(result, score, parts). result: 'under', 'done'
    or 'over', by its TSS against the planned (by time if either has none), done being within DONE either way. score, 0 to
    100: the mean of parts, which are how close its time and TSS were (half or double is 50) and, given work (minutes
    planned at the session's hard zone or above, minutes done), how much of that was done; more there takes nothing off.
    A test or race that was one is done, without a score: it ends when it ends."""
    if (is_test(s) and a.get('event') == 'test') or (s.get('family') == 'race' and a.get('event') == 'race'):
        return dict(result='done', score=None, parts={})
    pairs = {k: (did, plan) for k, did, plan in (('time', a['hours'], s['hours']), ('tss', a['tss'], s['planned_tss']))
             if did and plan}
    parts = {k: min(did / plan, plan / did) for k, (did, plan) in pairs.items()}
    if work and work[0]:
        parts['work'] = min(1.0, work[1] / work[0])
    did, plan = pairs.get('tss') or pairs.get('time') or (1, 1)
    return dict(result='under' if did < DONE * plan else 'over' if DONE * did > plan else 'done',
                score=round(100 * sum(parts.values()) / len(parts)) if parts else None,
                parts={k: round(100 * v) for k, v in parts.items()})


def _fits(today, spread, least):
    """(session, activity) -> could it be the session, `spread` days from it and at least that share of its time?
    Today's session is still to come unless a ride the day before was as good as all of it."""
    def fits(s, a):
        share = max(least, DONE) if spread and s['date'] == today else least
        return (a['sport'] == s['sport'] and abs((a['date'] - s['date']).days) == spread
                and a['hours'] >= share * s['hours'])
    return fits


def _pair(sessions, activities, fits):
    """[(session, activity)]: as many sessions as can have one of their own, and of those ways the closest durations (_off).
    Taking the closest pair first could leave a session without one while another ride was free. sessions: by date."""
    ways: dict[Any, Any] = {frozenset(): (0, 0.0, ())}   # activities used, of those still in reach -> the best way
    for s in sessions:
        near = [a for a in activities if fits(s, a)]
        if not near:
            continue
        after: dict[Any, Any] = {}
        for used, (n, off, pairs) in ways.items():
            for a in [None] + [x for x in near if x['uid'] not in {u for _, u in used}]:
                way = (n, off, pairs) if a is None else (n + 1, off - _off(a['hours'], s['hours']), pairs + ((s, a),))
                key = frozenset(x for x in (used if a is None else used | {(a['date'], a['uid'])})
                                if (s['date'] - x[0]).days <= 1)   # later sessions can't reach further back
                if key not in after or way[:2] > after[key][:2]:
                    after[key] = way
        ways = after
    return max(ways.values(), key=lambda w: w[:2])[2]


def _off(did, planned):
    """How far an activity's hours are from the session's (0: the same). Too short counts more: of a scrap and a longer
    ride that covered all of it, the longer one was the session."""
    far = math.log(max(did, 1e-6) / max(planned, 1e-6))
    return abs(far) * (SHORT if did < DONE * planned else 1)
