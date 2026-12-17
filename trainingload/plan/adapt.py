"""Pure: a plan, what was done and how recovered you are -> proposed changes (ADR 0026).

Inputs are plain values: the plan's sessions (dated), the latest run's activities, today's readiness level and TSB,
events (illness, injury, medical), availability and thresholds. Nothing here writes; plan/revise.py shows the
proposal and applies it only when asked (--apply), keeping the previous version.

Policy (reports/Adaptive training plan design.md, "Adaptation"; vendor practice: TrainAsONE's no catch-up, Runna's
structured return, AI Endurance's propose-then-apply):
- A session is matched to an activity of the same sport on its day, else a day either side. One under a third of its
  time (a ride to the shops) is matched only when nothing better is there. Done (at least 85% of
  the planned hours and TSS), partial, missed, or pending (today, not yet done). plan_matches.csv corrects a match.
- Missed load is never redistributed or stacked. A missed easy session is dropped. A missed key session moves to
  the next day this week that keeps a day between hard sessions, replacing an easy session there; otherwise it is
  dropped.
- Unplanned activities count. If they came to over 15% of this week's planned TSS in the last 7 days and today's form (TSB) is below -30 or readiness
  isn't green, the next key session is eased: to endurance for form or "Recovery first", as below for "cap intensity".
- Readiness only subtracts: "Train, cap intensity" turns today's key session above sweet spot (threshold, VO2max, a
  test) into sweet spot (a run: tempo) of the same length, and leaves tempo and sweet spot as they are (ADR 0046);
  "Recovery first" turns today's sessions into at most an hour of Z1.
- Seven days without training, or an illness that ended in the last week, start a return ramp: 7 days at Z1-Z2,
  half the planned time for 3 days, three quarters for 4, counted from the end of the illness (BJSM's graded return, simplified; practice, not evidence).
  During an illness, nothing is planned. Limits in events.csv apply day by day, to the whole plan ahead: a sport
  a limit rules out is dropped, a session over its zone cap or hours a day becomes easier or shorter, or, when the limit says what is possible (only:run on a trip), becomes a session of
  that sport (SWAP: shorter, as running loads more per hour; one key session a week, the rest easy).
- Progression is derived, never stored state to drift: each key family starts at the approach's level, rises a step
  for each one done, holds for a miss, drops a step for a second miss in a row, and drops a step for each full week
  without training.
"""
import math
from datetime import date, timedelta
from typing import Any

from trainingload.plan import demand, library, periodise, strength as strength_mod

SCRAP = 1 / 3                # of the planned hours: a shorter activity is the session only if nothing better is there
CAPPED = {'bike': 'bike_sweet_spot', 'run': 'run_tempo'}   # what a harder key session becomes under "cap intensity"
BELOW_THRESHOLD = ('tempo', 'sweet_spot', 'marathon_pace')
EXTRA_MIN = 0.15             # of the week's planned TSS: unplanned load up to this (commutes) changes nothing
DONE = 0.85                  # of planned hours and TSS: done as planned
HORIZON_DAYS = 14            # changes reach this far ahead
OVERREACHING_TSB = -30       # domain.readiness: below this, "Overreaching risk"
GAP_DAYS = 7
RAMP = [0.5, 0.5, 0.5, 0.75, 0.75, 0.75, 0.75]   # of the planned hours, day by day after a gap or an illness
HARD_FAMILIES = ('long', 'race')
# a session swapped into another sport (only:<sport> on a trip): its time scales by this, and is capped per kind.
# Running costs more per hour than riding (impact, and TSS a minute), so an hour's ride becomes about 35 minutes'
# run; a cyclist running every day also needs short runs. One key session a week; the rest easy.
SWAP_TIME = {('bike', 'run'): 0.6, ('swim', 'run'): 0.6}
SWAP_MAX_H = {'run': dict(easy=1.0, key=1.0, long=1.5)}
# the first week of a swap is shorter still: the body takes longer than the heart to get used to running every day
SWAP_FIRST_WEEK_MAX_H = {'run': dict(easy=0.5, key=0.75, long=1.25)}
SWAP_KEY = {'run': {'sweet_spot': 'run_tempo', 'tempo': 'run_tempo', 'threshold': 'run_threshold', 'test': 'run_threshold',
                    'vo2': 'run_vo2', 'anaerobic': 'run_vo2'},
            'bike': {'sweet_spot': 'bike_sweet_spot', 'tempo': 'bike_tempo', 'threshold': 'bike_threshold',
                     'test': 'bike_threshold', 'vo2': 'bike_vo2', 'anaerobic': 'bike_vo2', 'hills': 'bike_vo2',
                     'marathon_pace': 'bike_sweet_spot'}}
SWAP_WORK_MIN = 20           # minutes of work in a swapped key session, at level SWAP_LEVEL
SWAP_LEVEL = 3
KEY_WORDS = (('vo2', 'vo2'), ('threshold', 'threshold'), ('sweet spot', 'sweet_spot'), ('tempo', 'tempo'),
             ('ftp', 'test'), ('test', 'test'), ('interval', 'vo2'), ('hill', 'hills'))


def is_key(s):
    return bool(s.get('key'))


def is_hard(s):
    return is_key(s) or s.get('family') in HARD_FAMILIES or s.get('template', '').startswith(('bike_long', 'run_long'))


def family_of(s):
    """The session's family; for a hand-written key session (no template), read from its name."""
    if s.get('template') or not is_key(s):
        return s.get('family') or 'easy'
    name = (s.get('session') or '').lower()
    return next((f for word, f in KEY_WORDS if word in name), 'tempo')


def match(sessions, activities, today, overrides=()):
    """Sessions dated up to today, each with an activity or none: [dict(session, activity, status)], plus activities
    no session claimed (extras). overrides: [dict(date, slot, uid)] from plan_matches.csv (uid '' = missed)."""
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
        elif a['hours'] >= DONE * s['hours'] and (not s['planned_tss'] or (a['tss'] or 0) >= DONE * s['planned_tss']):
            status = 'done'
        else:
            status = 'partial'
        out.append(dict(session=s, activity=a, status=status))
    extras = [a for a in acts if a['uid'] not in claimed]
    return out, extras


def _fits(today, spread, least):
    """(session, activity) -> could it be the session, `spread` days from it and at least that share of its time?
    Today's session is still to come unless a ride the day before was as good as all of it."""
    def fits(s, a):
        share = max(least, DONE) if spread and s['date'] == today else least
        return (a['sport'] == s['sport'] and abs((a['date'] - s['date']).days) == spread
                and a['hours'] >= share * s['hours'])
    return fits


def _pair(sessions, activities, fits):
    """[(session, activity)]: as many sessions as can have one of their own, and of those ways the closest durations.
    Taking the closest pair first could leave a session without one while another ride was free. sessions: by date."""
    ways: dict[Any, Any] = {frozenset(): (0, 0.0, ())}   # activities used, of those still in reach -> the best way
    for s in sessions:
        near = [a for a in activities if fits(s, a)]
        if not near:
            continue
        after: dict[Any, Any] = {}
        for used, (n, off, pairs) in ways.items():
            for a in [None] + [x for x in near if x['uid'] not in {u for _, u in used}]:
                way = (n, off, pairs) if a is None else (n + 1, off - math.log(_ratio(a['hours'], s['hours'])), pairs + ((s, a),))
                key = frozenset(x for x in (used if a is None else used | {(a['date'], a['uid'])})
                                if (s['date'] - x[0]).days <= 1)   # later sessions can't reach further back
                if key not in after or way[:2] > after[key][:2]:
                    after[key] = way
        ways = after
    return max(ways.values(), key=lambda w: w[:2])[2]


def _ratio(a, b):
    """How far apart two durations are, as a ratio (1 = the same)."""
    return max(a, b, 1e-6) / max(min(a, b), 1e-6)


def propose(sessions, matched, extras, activities, today, readiness, tsb, events, availability, th):
    """Changes to the plan from today on: [dict(action, date, slot, before, after, to_date, rule, reason)]. action:
    drop, move, replace. `after` is the new session (replace, move) or None. Never adds load."""
    plan = {(s['date'], s['slot']): s for s in sessions}
    changes = []
    status = {(m['session']['date'], m['session']['slot']): m['status'] for m in matched}
    horizon = today + timedelta(days=HORIZON_DAYS)
    ahead = lambda until=horizon: sorted((s for k, s in plan.items() if today <= s['date'] < until
                                          and status.get(k) not in ('done', 'partial')), key=lambda s: (s['date'], s['slot']))
    fresh = lambda until=horizon: [s for s in ahead(until) if not s.get('adapted')]   # adapted isn't adapted again

    def replace(s, new, rule, reason, sport=None):
        """True if made (or already so); False if it would add load."""
        done = strength_mod.finish(new) if strength_mod.is_strength(new) else library.finish(sport or s['sport'], new, th)
        new = dict(s)
        new.update(done, key=bool(done.get('key')) and sport is not None, session=done['name'], pinned=1, adapted=True)
        if new['hours'] > s['hours'] + 1e-9 or new['planned_tss'] > (s['planned_tss'] or 0) + 0.5:
            return False   # never adds load
        if new['session'] == s['session'] and abs(new['hours'] - s['hours']) < 1e-9:
            return True    # already so
        plan[(s['date'], s['slot'])] = new
        before, reason = first_version(s, reason)
        changes.append(dict(action='replace', date=s['date'], slot=s['slot'], before=before, after=new, to_date=None,
                            rule=rule, reason=reason))
        return True

    def first_version(s, reason):
        """(the session as planned, reason) when a rule above already replaced s: the two become one change."""
        old = next((c for c in changes if c['action'] == 'replace' and c['after'] is s), None)
        if old is None:
            return s, reason
        changes.remove(old)
        return old['before'], f"{old['reason']} {reason}"

    def ease(s, hours, zone, rule, reason):
        """s as an easy session of at most `hours`: in `zone`, shorter or in Z1 where that would add load. False if none
        fits."""
        zone = zone if over_cap(s, 'z1') else 'z1'   # a recovery session stays one
        most = int((min(hours, s['hours']) * 60 + 0.5) / 5) * 5   # whole 5 minutes, never longer
        options = [(m, zone) for m in range(most, int(most * 0.75) - 1, -5)] + [(m, 'z1') for m in range(most, 9, -5)]
        return any(m >= 10 and replace(s, library.easy(s['sport'], m / 60, z), rule, reason) for m, z in options)

    def cap_intensity(s, rule, reason):
        """A key session kept below threshold, as the readiness advice says: tempo and sweet spot stay; threshold, VO2max
        and tests become sweet spot (a run: tempo) in the same time. Endurance when that doesn't fit, would add load,
        or the session doesn't say what it is."""
        named = any(word in (s.get('session') or '').lower() for word, _ in KEY_WORDS)   # written by hand: by its name
        if s.get('zones') and not over_cap(s, 'z3') or not s.get('zones') and named and family_of(s) in BELOW_THRESHOLD:
            return
        tid = CAPPED.get(s['sport']) if s.get('zones') or named else None
        new = _fit_key(tid, s['hours']) if tid else None
        if not (new and replace(s, new, rule, f'{reason}: {"tempo" if s["sport"] == "run" else "sweet spot"} instead, '
                                              'below threshold.', sport=s['sport'])):
            ease(s, s['hours'], 'z2', rule, f'{reason}: endurance instead.')

    swap_keys = set()   # weeks (Mondays) that already have a swapped key session
    longest: dict[Any, Any] = {}        # (Monday, sport) -> the week's longest session: the long one, in a plan that doesn't say
    for x in sessions:
        k = (x['date'] - timedelta(days=x['date'].weekday()), x['sport'])
        if x['hours'] >= 2 and x['hours'] > longest.get(k, 0):
            longest[k] = x['hours']

    def swap(s, sport, top, lim, names):
        """s as a session of `sport` (an only: limit): shorter, capped, one key a week. False if it can't be."""
        began = min((_d(e['start']) for e in events if e['name'] in names and (e.get('_limits') or {}).get('only')),
                    default=s['date'])
        first_week = (s['date'] - began).days < 7
        caps = (SWAP_FIRST_WEEK_MAX_H if first_week else SWAP_MAX_H).get(sport, {})
        hours = s['hours'] * SWAP_TIME.get((s['sport'], sport), 1.0)
        fam, monday = family_of(s), s['date'] - timedelta(days=s['date'].weekday())
        tid = SWAP_KEY.get(sport, {}).get(fam)
        hard_ok = demand.ZONES.index(top) >= demand.ZONES.index(library.KEYS[tid]['zone']) if tid else False
        is_long = fam == 'long' or (not is_key(s) and s['hours'] >= longest.get((monday, s['sport']), 99))
        kind = 'key' if is_key(s) and tid and hard_ok and monday not in swap_keys else 'long' if is_long else 'easy'
        hours = min(hours, caps.get(kind, 99), lim.get('max_h') or 99)
        hours = round(max(library.SHORT.get(sport, 0.5), hours) * 12) / 12   # whole 5 minutes
        hours = library.within(hours, lim.get('max_h'))
        if hours > s['hours'] + 1e-9 or hours < 0.25:
            return False
        where = ', '.join(names)
        new = _fit_key(tid, hours) if kind == 'key' else None
        if kind == 'key' and new is None:
            kind = 'easy'   # no session of that kind fits the cap: an easy one instead
        if kind == 'key':
            why = f"{where}: {sport} only; {s['session']} becomes a {sport} session of the same kind, shorter."
        elif kind == 'long':
            new = library.long_session(sport, hours)
            why = (f"{where}: {sport} only; the long {s['sport']} session becomes a long {sport}, capped at "
                   f"{fmt_h(caps.get('long', hours))}" + (' in the first week' if first_week else '') + '.')
        else:
            new = library.easy(sport, hours)
            why = (f"{where}: {sport} only; an easy {sport}" + (' (one key session a week while away)' if is_key(s) else '')
                   + (", short in the first week" if first_week else
                      f", about {round(SWAP_TIME.get((s['sport'], sport), 1.0) * 100)}% of the time") + '.')
        if not replace(s, new, 'limit', why, sport=sport):
            return False
        if kind == 'key':
            swap_keys.add(monday)
        return True

    def drop(s, rule, reason):
        plan.pop((s['date'], s['slot']), None)
        before, _ = first_version(s, reason)
        changes.append(dict(action='drop', date=s['date'], slot=s['slot'], before=before, after=None, to_date=None,
                            rule=rule, reason=reason))

    # 1. illness: nothing while it lasts; a return ramp after it, or after a gap of a week without training
    ramp_from, why_ramp = None, None
    for e in events:
        if e.get('type') != 'illness':
            continue
        start, end = _d(e['start']), _d(e.get('end') or e['start'])
        if start <= today + timedelta(days=HORIZON_DAYS) and end >= today - timedelta(days=GAP_DAYS):
            for s in ahead():
                if start <= s['date'] <= end and s['family'] != 'race':
                    drop(s, 'illness', f"{e['name']}: no training while ill.")
            begin = end + timedelta(days=1)   # ended in the last week, or still going
            if ramp_from is None or begin > ramp_from:
                ramp_from, why_ramp = begin, f"Back after {e['name']}"
    last = max((a['date'] for a in activities if a['date'] < today), default=None)
    if ramp_from is None and last is not None and (today - last).days > GAP_DAYS:
        ramp_from, why_ramp = today, f'{(today - last).days - 1} days without training'
    if ramp_from is not None:
        for s in fresh():
            i = (s['date'] - ramp_from).days
            if 0 <= i < len(RAMP) and s['family'] != 'race':
                h = round(s['hours'] * RAMP[i] * 4) / 4
                if strength_mod.is_strength(s):
                    drop(s, 'return_ramp', f'{why_ramp}: day {i + 1} of a gradual return, no strength yet.')
                elif h < 0.25:
                    drop(s, 'return_ramp', f'{why_ramp}: day {i + 1} of a gradual return, rest.')
                else:
                    ease(s, h, 'z2', 'return_ramp',
                         f'{why_ramp}: day {i + 1} of 7 of a gradual return; easy, {int(RAMP[i] * 100)}% of the time.')

    # 2. limits from events.csv, day by day, over the whole plan ahead (they're known in advance), sessions already
    # adapted included: a limit may be newer, and the ramp above doesn't know them
    for s in ahead(date.max):
        lim, names = periodise.limits_on(s['date'], events)
        if not names or s['family'] == 'race':
            continue
        where = ', '.join(names)
        if lim.get('max_h'):   # what the day's earlier sessions leave
            room = lim['max_h'] - sum(x['hours'] for (d, sl), x in plan.items() if d == s['date'] and sl < s['slot'])
            if room < 0.25 or strength_mod.is_strength(s) and s['hours'] > room + 1e-9:
                drop(s, 'limit', f"{where}: at most {lim['max_h']:g} h a day.")
                continue
            lim = dict(lim, max_h=room)
        if strength_mod.is_strength(s) and lim.get('strength') == 'none':
            drop(s, 'limit', f"{', '.join(names)}: no strength.")
            continue
        if strength_mod.is_strength(s) and (lim.get('strength') == 'bodyweight' or lim.get('equipment')):
            ids = [x[1]['e'] for x in s['steps']]
            equip, level = lim.get('equipment') or 'gym', lim.get('strength')
            if all(strength_mod.allowed(x[1]['e'], equip, level) and not (
                    level == 'bodyweight' and strength_mod.EXERCISES[x[1]['e']]['load'] == 'added' and not x[1].get('bw'))
                   for x in s['steps']):
                continue   # already fits what the day allows
            stage = (s.get('template') or '').replace('strength_', '')
            try:
                new = strength_mod.custom(ids, stage if stage in strength_mod.STAGES else 'max', equip, level,
                                          most_min=round(s['hours'] * 60))
            except ValueError:
                drop(s, 'limit', f"{', '.join(names)}: none of its exercises can be done there.")
                continue
            if not replace(s, dict(new, template=s.get('template') or new['template']), 'limit',
                           f"{', '.join(names)}: " + ('bodyweight only.' if level == 'bodyweight' else f'{equip} only.')):
                drop(s, 'limit', f"{', '.join(names)}: its {level or equip} version would add load.")
            continue
        if s['sport'] in lim.get('no', ()):
            alt = next((x for x in ('run', 'bike', 'swim') if x in (lim.get('only') or ())), None)
            top = min([c for c in (lim.get('cap_all'), lim.get('cap_' + (alt or ''))) if c] or ['z6'])
            if not (alt and swap(s, alt, top, lim, names)):
                drop(s, 'limit', f"{', '.join(names)}: no {s['sport']}.")
            continue
        top = min([c for c in (lim.get('cap_all'), lim.get('cap_' + s['sport'])) if c] or ['z6'])
        easy_zone, room = 'z1' if top == 'z1' else 'z2', lim.get('max_h') or 99
        if over_cap(s, top):
            if not ease(s, room, easy_zone, 'limit', f"{where}: nothing above {top.upper()}."):
                drop(s, 'limit', f"{where}: nothing above {top.upper()}, and no easier version fits.")
        elif s['hours'] > room + 0.01:
            why = f"{where}: shortened to the hours a day it allows."
            key = _fit_key(s['template'], room) if is_key(s) and s.get('template') in library.KEYS else None
            if not (key and replace(s, key, 'limit', why, sport=s['sport'])) and not ease(s, room, easy_zone, 'limit', why):
                drop(s, 'limit', f"{where}: no version short enough.")

    # 3. missed key sessions this week move, once, if a day keeps the spacing; missed load is never made up
    monday = today - timedelta(days=today.weekday())
    for m in matched:
        s = m['session']
        if m['status'] != 'missed' or not is_key(s) or s['family'] == 'race' or s['date'] < monday or s.get('adapted'):
            continue   # once: a session adapt already moved or changed isn't moved again
        target = _free_day(plan, s, today, monday + timedelta(days=6), availability, status, ramp_from, events)
        if target is None:
            changes.append(dict(action='missed', date=s['date'], slot=s['slot'], before=s, after=None, to_date=None,
                                rule='missed_key', reason='Missed; no day left this week keeps a day between hard '
                                                          'sessions, so it is dropped (missed load is not made up).'))
            continue
        day, replaced, slot = target
        for r in replaced:
            drop(r, 'missed_key', f"Makes room for {s['session']}, moved from {s['date']:%a}.")
        moved = dict(s, date=day, slot=slot, pinned=1)
        plan[(day, slot)] = moved
        changes.append(dict(action='move', date=s['date'], slot=s['slot'], before=s, after=moved, to_date=day,
                            rule='missed_key', reason=f"Missed on {s['date']:%a %d %b}; moved to {day:%a}, the next day "
                                                      'that keeps a day between hard sessions.'))
    for m in matched:
        s = m['session']
        if m['status'] == 'missed' and not is_key(s) and s['date'] >= monday:
            changes.append(dict(action='missed', date=s['date'], slot=s['slot'], before=s, after=None, to_date=None,
                                rule='missed_easy', reason='Missed; dropped (missed load is not made up).'))

    # 4. extra load: the next key session is eased if form or readiness says so
    recent_extra = [a for a in extras if a['date'] > today - timedelta(days=7)]
    extra_tss = sum(a['tss'] or 0 for a in recent_extra)
    planned = sum(s['planned_tss'] or 0 for s in sessions if monday <= s['date'] < monday + timedelta(days=7))
    if extra_tss > EXTRA_MIN * planned and (tsb is not None and tsb < OVERREACHING_TSB or readiness in ('warning', 'serious')):
        nxt = next((s for s in fresh() if is_key(s) and s['family'] != 'race' and s['date'] > today), None)
        if nxt:
            deep = tsb is not None and tsb < OVERREACHING_TSB
            why = (f"{len(recent_extra)} unplanned session(s) in the last 7 days ({extra_tss:.0f} TSS) and "
                   f"{f'form {tsb:.0f}' if deep else 'readiness'} say ease off")
            if deep or readiness == 'serious':
                ease(nxt, nxt['hours'], 'z2', 'extra_load', f'{why}: endurance instead.')
            else:
                cap_intensity(nxt, 'extra_load', why)

    # 5. readiness: today only, and only ever less
    for s in [x for x in ahead() if x['date'] == today and x['family'] != 'race']:
        if readiness == 'warning' and is_key(s):
            cap_intensity(s, 'readiness', 'Readiness says train but cap intensity')
        elif readiness == 'serious':
            ease(s, 1.0, 'z1', 'readiness',
                 'Readiness says recovery first: at most an hour of Z1, or rest.')
    return changes


def over_cap(s, top):
    """Whether a session has work above zone `top`. One without steps (written by hand) is judged by what it is: a key
    session as Z4, other endurance sessions as Z2."""
    zones = s.get('zones') or ({'z4': 1} if is_key(s) else {'z2': 1} if s['sport'] in periodise.ENDURANCE else {})
    return any(zones.get(z) for z in demand.ZONES[demand.ZONES.index(top) + 1:])


def _ruled_out(s, day, events):
    """Whether an illness or a limit in events.csv rules session s out on `day`, for its sport or its intensity."""
    if any(e.get('type') == 'illness' and e['start'] <= str(day) <= (e.get('end') or e['start']) for e in events):
        return True
    lim, _ = periodise.limits_on(day, events)
    top = min([c for c in (lim.get('cap_all'), lim.get('cap_' + s['sport'])) if c] or ['z6'])
    return s['sport'] in lim.get('no', ()) or over_cap(s, top)


def _free_day(plan, s, first, last, availability, status, ramp_from, events=()):
    """The first day from `first` to `last` with no hard session on it or either side (a missed one didn't happen),
    whose sessions are easy ones of the same sport (replaced) or none, within the day's hours, sports and limits. An easy session of
    another sport (a short run, ADR 0031) stays: the moved one takes the other slot, if the day has time for both.
    (day, [sessions replaced], slot) or None."""
    d = first
    while d <= last:
        on = [x for (dd, _), x in plan.items() if dd == d and status.get((dd, x['slot'])) not in ('done', 'partial')]
        done = [x for (dd, _), x in plan.items() if dd == d and status.get((dd, x['slot'])) in ('done', 'partial')]
        near = [x for (dd, sl), x in plan.items() if abs((dd - d).days) == 1 and status.get((dd, sl)) != 'missed']
        a = availability.get(str(d)) or availability.get(periodise.DAYS[d.weekday()]) or {}
        most = [h for h in (a.get('max_h'), periodise.limits_on(d, events)[0].get('max_h')) if h is not None]
        cap = min(most) if most else None
        in_ramp = ramp_from is not None and 0 <= (d - ramp_from).days < len(RAMP)
        same = [x for x in on if x['sport'] == s['sport']]
        kept = [x for x in on if x['sport'] != s['sport']]
        slot = next((n for n in (1, 2) if all(x['slot'] != n for x in kept)), None)
        suits = a.get('sport', 'any') in ('any', s['sport']) and len(kept) < a.get('slots', 2) and not _ruled_out(s, d, events)
        ok = (suits and not done and not in_ramp and not any(is_hard(x) for x in on + near) and slot is not None
              and (cap is None or cap >= s['hours'] + sum(x['hours'] for x in kept)) and cap != 0)
        if ok:
            return d, same, slot
        d += timedelta(days=1)
    return None


def apply(sessions, changes):
    """The plan after the changes: a new list of sessions."""
    plan = {(s['date'], s['slot']): s for s in sessions}
    for c in changes:
        key = (c['date'], c['slot'])
        if c['action'] == 'drop':
            plan.pop(key, None)
        elif c['action'] == 'replace':
            plan[key] = c['after']
        elif c['action'] == 'move':
            plan.pop(key, None)
            plan[(c['to_date'], c['after']['slot'])] = c['after']
        elif c['action'] == 'add':   # the athlete's own (ops/plan.add); the rules here never add load
            plan[(c['date'], c['after']['slot'])] = c['after']
    return sorted(plan.values(), key=lambda s: (s['date'], s['slot']))


def progression(matched, activities, start_level, today, since=None):
    """Each key family's level from what was done: {family: level}, and the steps that set it. Gaps without
    training count only from `since` (the plan's start; default its first session): the start level already
    reflects what came before."""
    levels: dict[Any, Any] = {}
    misses: dict[Any, Any] = {}
    steps: list[Any] = []
    since = since or min((m['session']['date'] for m in matched), default=today)
    acts = [since - timedelta(days=1)] + sorted(a['date'] for a in activities if since <= a['date'] <= today)
    for m in sorted(matched, key=lambda m: m['session']['date']):
        s = m['session']
        fam = library.KEYS.get(s.get('template'), {}).get('family')
        if not fam or m['status'] == 'pending':
            continue
        lvl = levels.get(fam, start_level)
        if m['status'] == 'done':
            lvl, misses[fam], why = min(10, lvl + 1), 0, 'done'
        elif m['status'] == 'missed':
            misses[fam] = misses.get(fam, 0) + 1
            why = 'missed'
            if misses[fam] >= 2:
                lvl, misses[fam], why = max(1, lvl - 1), 0, 'missed twice in a row'
        else:
            why = 'partly done'
        levels[fam] = lvl
        steps.append(dict(date=str(s['date']), family=fam, level=lvl, why=why))
    # a full week or more without training: every family down a step per week
    for a, b in zip(acts, acts[1:] + [today]):
        weeks = ((b - a).days - 1) // 7
        if weeks > 0 and b <= today:
            for fam in levels:
                levels[fam] = max(1, levels[fam] - weeks)
            steps.append(dict(date=str(b), family='all', level=None, why=f'{weeks} week(s) without training'))
    return levels, steps


def summary(matched, extras, sessions, today):
    """This week so far: planned, done and extra hours and TSS."""
    monday = today - timedelta(days=today.weekday())
    wk = [m for m in matched if m['session']['date'] >= monday]
    planned = [s for s in sessions if monday <= s['date'] <= monday + timedelta(days=6)]
    done = [m['activity'] for m in wk if m['activity']]
    extra = [a for a in extras if a['date'] >= monday]
    r = lambda v: round(v, 2)
    return dict(week_start=str(monday), planned_hours=r(sum(s['hours'] for s in planned)),
                planned_tss=round(sum(s['planned_tss'] or 0 for s in planned)),
                done_hours=r(sum(a['hours'] for a in done)), done_tss=round(sum(a['tss'] or 0 for a in done)),
                extra_hours=r(sum(a['hours'] for a in extra)), extra_tss=round(sum(a['tss'] or 0 for a in extra)),
                sessions={k: sum(1 for m in wk if m['status'] == k) for k in ('done', 'partial', 'missed', 'pending')})


def _fit_key(tid, hours):
    """A key session of template tid that fits in `hours`: the most work at SWAP_LEVEL, then a lower level. None
    if even the shortest is too long."""
    for level in range(SWAP_LEVEL, 0, -1):
        for work in range(SWAP_WORK_MIN, 0, -5):
            k = library.key_session(tid, work, level, pad_to_h=hours)
            if library.minutes(k['steps']) <= hours * 60 + 0.3:   # hours are kept to 0.01: 65 min is 1.08 h
                return k
    return None


def _d(text):
    return date.fromisoformat(text)


def fmt_h(h):
    return library.fmt_h(round(h * 60))
