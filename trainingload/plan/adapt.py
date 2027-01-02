"""Pure: a plan, what was done and how recovered you are -> proposed changes (ADR 0026).

Inputs are plain values: the plan's sessions (dated), the latest run's activities, today's readiness level and TSB,
events (illness, injury, medical), availability and thresholds. Nothing here writes; plan/revise.py shows the
proposal and applies it only when asked (--apply), keeping the previous version.

Policy (data/reports/Adaptive training plan design.md, "Adaptation"; vendor practice: TrainAsONE's no catch-up, Runna's
structured return, AI Endurance's propose-then-apply):
- A session is matched to an activity of the same sport on its day, never another's (ADR 0117). One under a third of its
  time (a ride to the shops) is matched only when nothing better is there. Done (at least 85% of
  the planned hours and TSS), partial, missed, or pending (today, not yet done). plan_matches.csv corrects a match.
- Missed load is never redistributed or stacked. A missed easy session is dropped. A missed key session moves to
  the next day this week that keeps a day between hard sessions, replacing an easy session there; otherwise it is
  dropped. The same work isn't planned twice: with as much done in its sport the day before or after, beyond that day's own plan,
  a missed key session isn't moved, and today's becomes endurance when that was yesterday.
- Unplanned activities count. If they came to over 15% of this week's planned TSS in the last 7 days and today's form (TSB) is below -30 or readiness
  isn't green, the next key session is eased: to endurance for form or "Recovery first", as below for "cap intensity".
- A threshold test on a day that isn't green moves to the next free day, two to eight days on (ADR 0081): done tired
  it reads low, and every score rests on it.
- Otherwise readiness only subtracts: "Train, cap intensity" turns today's key session above sweet spot (threshold,
  VO2max, a test with no free day) into sweet spot (a run: tempo) of the same length, and leaves tempo and sweet spot
  as they are (ADR 0046); "Recovery first" turns today's sessions into at most an hour of Z1.
- Seven days without training, or an illness that ended in the last week, start a return ramp: 7 days at Z1-Z2,
  half the planned time for 3 days, three quarters for 4, counted from the end of the illness (BJSM's graded return, simplified; practice, not evidence).
  During an illness, nothing is planned. Limits in events.csv apply day by day, to the whole plan ahead: a sport
  a limit rules out is dropped, a session over its zone cap or hours a day becomes easier or shorter, or, when the limit says what is possible (only:run on a trip), becomes a session of
  that sport (SWAP: shorter, as running loads more per hour; one key session a week, the rest easy).
- Progression is derived, never stored state to drift: each key family starts at the approach's level, rises a step
  for each one done, holds for a miss, drops a step for a second miss in a row, and drops a step for each full week
  without training.
"""
from datetime import date, timedelta
from typing import Any

from trainingload.domain import matching
from trainingload.plan import demand, library, periodise, strength as strength_mod

CAPPED = {'bike': 'bike_sweet_spot', 'run': 'run_tempo'}   # what a harder key session becomes under "cap intensity"
BELOW_THRESHOLD = ('tempo', 'sweet_spot', 'marathon_pace')
EXTRA_MIN = 0.15             # of the week's planned TSS: unplanned load up to this (commutes) changes nothing
HORIZON_DAYS = 14            # changes reach this far ahead
OVERREACHING_TSB = -30       # domain.readiness: below this, "Overreaching risk"
GAP_DAYS = 7
TEST_WAIT_DAYS = (2, 8)       # a test put off by readiness: the days after today it may move to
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


def propose(sessions, matched, extras, activities, today, readiness, tsb, events, availability, th):
    """Changes to the plan from today on: [dict(action, date, slot, before, after, to_date, rule, reason)]. action:
    drop, move, replace. `after` is the new session (replace, move) or None. Never adds load."""
    a = Adaptation(sessions, matched, today, events, availability, th)
    ramp_from = a.illness_and_return(activities)
    a.limits()
    beyond = matching.beyond(matched, extras)
    a.missed(ramp_from, beyond)
    a.done_early(beyond)
    a.extra_load(extras, readiness, tsb)
    a.readiness(readiness)
    return a.changes


class Adaptation:
    """The plan being adapted: one method per rule, run in the order propose() gives, each seeing what the ones before
    it changed. `plan` is the sessions as they now stand, `changes` what was done to them."""

    def __init__(self, sessions, matched, today, events, availability, th):
        self.sessions, self.matched, self.today = sessions, matched, today
        self.events, self.availability, self.th = events, availability, th
        self.monday = today - timedelta(days=today.weekday())
        self.plan = {(s['date'], s['slot']): s for s in sessions}
        self.changes: list[Any] = []
        self.status = {(m['session']['date'], m['session']['slot']): m['status'] for m in matched}
        self.swap_keys: set[Any] = set()      # weeks (Mondays) that already have a swapped key session
        self.longest: dict[Any, Any] = {}     # (Monday, sport) -> the week's longest session: the long one, in a plan that doesn't say
        for x in sessions:
            k = (_monday(x['date']), x['sport'])
            if x['hours'] >= 2 and x['hours'] > self.longest.get(k, 0):
                self.longest[k] = x['hours']

    # ---------------------------------------------------------------- what is left to change
    def ahead(self, until=None):
        """The sessions from today to `until` (default: the horizon) not yet done, by day."""
        until = until or self.today + timedelta(days=HORIZON_DAYS)
        return sorted((s for k, s in self.plan.items() if self.today <= s['date'] < until
                       and self.status.get(k) not in ('done', 'partial')), key=lambda s: (s['date'], s['slot']))

    def fresh(self):
        return [s for s in self.ahead() if not s.get('adapted')]   # adapted isn't adapted again

    # ---------------------------------------------------------------- the changes a rule can make
    def replace(self, s, new, rule, reason, sport=None):
        """True if made (or already so); False if it would add load."""
        done = strength_mod.finish(new) if strength_mod.is_strength(new) else library.finish(sport or s['sport'], new, self.th)
        new = dict(s)
        new.update(done, key=bool(done.get('key')) and sport is not None, session=done['name'], pinned=1, adapted=True)
        if new['hours'] > s['hours'] + 1e-9 or new['planned_tss'] > (s['planned_tss'] or 0) + 0.5:
            return False   # never adds load
        if new['session'] == s['session'] and abs(new['hours'] - s['hours']) < 1e-9:
            return True    # already so
        self.plan[(s['date'], s['slot'])] = new
        before, reason = self._first_version(s, reason)
        self._record('replace', s, before, new, rule, reason)
        return True

    def drop(self, s, rule, reason):
        self.plan.pop((s['date'], s['slot']), None)
        self._record('drop', s, self._first_version(s, reason)[0], None, rule, reason)

    def ease(self, s, hours, zone, rule, reason):
        """s as an easy session of at most `hours`: in `zone`, shorter or in Z1 where that would add load. False if none
        fits."""
        zone = zone if over_cap(s, 'z1') else 'z1'   # a recovery session stays one
        most = int((min(hours, s['hours']) * 60 + 0.5) / 5) * 5   # whole 5 minutes, never longer
        options = [(m, zone) for m in range(most, int(most * 0.75) - 1, -5)] + [(m, 'z1') for m in range(most, 9, -5)]
        return any(m >= 10 and self.replace(s, library.easy(s['sport'], m / 60, z), rule, reason) for m, z in options)

    def cap_intensity(self, s, rule, reason):
        """A key session kept below threshold, as the readiness advice says: tempo and sweet spot stay; threshold, VO2max
        and tests become sweet spot (a run: tempo) in the same time. Endurance when that doesn't fit, would add load,
        or the session doesn't say what it is."""
        named = any(word in (s.get('session') or '').lower() for word, _ in KEY_WORDS)   # written by hand: by its name
        if s.get('zones') and not over_cap(s, 'z3') or not s.get('zones') and named and family_of(s) in BELOW_THRESHOLD:
            return
        tid = CAPPED.get(s['sport']) if s.get('zones') or named else None
        new = _fit_key(tid, s['hours']) if tid else None
        if not (new and self.replace(s, new, rule, f'{reason}: {"tempo" if s["sport"] == "run" else "sweet spot"} instead, '
                                                   'below threshold.', sport=s['sport'])):
            self.ease(s, s['hours'], 'z2', rule, f'{reason}: endurance instead.')

    def swap(self, s, sport, top, lim, names):
        """s as a session of `sport` (an only: limit): shorter, capped, one key a week. False if it can't be."""
        began = min((_d(e['start']) for e in self.events if e['name'] in names and (e.get('_limits') or {}).get('only')),
                    default=s['date'])
        first_week = (s['date'] - began).days < 7
        caps = (SWAP_FIRST_WEEK_MAX_H if first_week else SWAP_MAX_H).get(sport, {})
        hours = s['hours'] * SWAP_TIME.get((s['sport'], sport), 1.0)
        fam, monday = family_of(s), _monday(s['date'])
        tid = SWAP_KEY.get(sport, {}).get(fam)
        hard_ok = demand.ZONES.index(top) >= demand.ZONES.index(library.KEYS[tid]['zone']) if tid else False
        is_long = fam == 'long' or (not is_key(s) and s['hours'] >= self.longest.get((monday, s['sport']), 99))
        kind = 'key' if is_key(s) and tid and hard_ok and monday not in self.swap_keys else 'long' if is_long else 'easy'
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
        if not self.replace(s, new, 'limit', why, sport=sport):
            return False
        if kind == 'key':
            self.swap_keys.add(monday)
        return True

    def _record(self, action, s, before, after, rule, reason, to_date=None):
        self.changes.append(dict(action=action, date=s['date'], slot=s['slot'], before=before, after=after, to_date=to_date,
                                 rule=rule, reason=reason))

    def _first_version(self, s, reason):
        """(the session as planned, reason) when a rule above already replaced s: the two become one change."""
        old = next((c for c in self.changes if c['action'] == 'replace' and c['after'] is s), None)
        if old is None:
            return s, reason
        self.changes.remove(old)
        return old['before'], f"{old['reason']} {reason}"

    # ---------------------------------------------------------------- 1. illness, and the return from a break
    def illness_and_return(self, activities):
        """Nothing while an illness lasts; a return ramp after it, or after a week without training. Returns the day the
        ramp starts, or None."""
        ramp_from, why = self._illness()
        last = max((a['date'] for a in activities if a['date'] < self.today), default=None)
        if ramp_from is None and last is not None and (self.today - last).days > GAP_DAYS:
            ramp_from, why = self.today, f'{(self.today - last).days - 1} days without training'
        if ramp_from is not None:
            self._return_ramp(ramp_from, why)
        return ramp_from

    def _illness(self):
        """Drops what falls in an illness. Returns (the day after the latest one, why), or (None, None)."""
        ramp_from, why = None, None
        for e in self.events:
            if e.get('type') != 'illness':
                continue
            start, end = _d(e['start']), _d(e.get('end') or e['start'])
            if start <= self.today + timedelta(days=HORIZON_DAYS) and end >= self.today - timedelta(days=GAP_DAYS):
                for s in self.ahead():
                    if start <= s['date'] <= end and s['family'] != 'race':
                        self.drop(s, 'illness', f"{e['name']}: no training while ill.")
                begin = end + timedelta(days=1)   # ended in the last week, or still going
                if ramp_from is None or begin > ramp_from:
                    ramp_from, why = begin, f"Back after {e['name']}"
        return ramp_from, why

    def _return_ramp(self, ramp_from, why):
        for s in self.fresh():
            i = (s['date'] - ramp_from).days
            if not 0 <= i < len(RAMP) or s['family'] == 'race':
                continue
            h = round(s['hours'] * RAMP[i] * 4) / 4
            if strength_mod.is_strength(s):
                self.drop(s, 'return_ramp', f'{why}: day {i + 1} of a gradual return, no strength yet.')
            elif h < 0.25:
                self.drop(s, 'return_ramp', f'{why}: day {i + 1} of a gradual return, rest.')
            else:
                self.ease(s, h, 'z2', 'return_ramp',
                          f'{why}: day {i + 1} of 7 of a gradual return; easy, {int(RAMP[i] * 100)}% of the time.')

    # ---------------------------------------------------------------- 2. limits from events.csv
    def limits(self):
        """Day by day, over the whole plan ahead (they're known in advance), sessions already adapted included: a limit
        may be newer, and the ramp above doesn't know them."""
        for s in self.ahead(date.max):
            lim, names = periodise.limits_on(s['date'], self.events)
            if not names or s['family'] == 'race':
                continue
            where = ', '.join(names)
            if lim.get('max_h'):   # what the day's earlier sessions leave
                room = lim['max_h'] - sum(x['hours'] for (d, sl), x in self.plan.items() if d == s['date'] and sl < s['slot'])
                if room < 0.25 or strength_mod.is_strength(s) and s['hours'] > room + 1e-9:
                    self.drop(s, 'limit', f"{where}: at most {lim['max_h']:g} h a day.")
                    continue
                lim = dict(lim, max_h=room)
            if strength_mod.is_strength(s) and (lim.get('strength') in ('none', 'bodyweight') or lim.get('equipment')):
                self._limit_strength(s, lim, where)
            elif s['sport'] in lim.get('no', ()):
                alt = next((x for x in ('run', 'bike', 'swim') if x in (lim.get('only') or ())), None)
                if not (alt and self.swap(s, alt, periodise.top_zone(lim, alt), lim, names)):
                    self.drop(s, 'limit', f"{where}: no {s['sport']}.")
            else:
                self._limit_effort(s, lim, where)

    def _limit_strength(self, s, lim, where):
        """A strength session with the equipment and loads the day allows."""
        if lim.get('strength') == 'none':
            self.drop(s, 'limit', f'{where}: no strength.')
            return
        ids = [x[1]['e'] for x in s['steps']]
        equip, level = lim.get('equipment') or 'gym', lim.get('strength')
        if all(strength_mod.allowed(x[1]['e'], equip, level) and not (
                level == 'bodyweight' and strength_mod.EXERCISES[x[1]['e']]['load'] == 'added' and not x[1].get('bw'))
               for x in s['steps']):
            return   # already fits what the day allows
        stage = (s.get('template') or '').replace('strength_', '')
        try:
            new = strength_mod.custom(ids, stage if stage in strength_mod.STAGES else 'max', equip, level,
                                      most_min=round(s['hours'] * 60))
        except ValueError:
            self.drop(s, 'limit', f'{where}: none of its exercises can be done there.')
            return
        if not self.replace(s, dict(new, template=s.get('template') or new['template']), 'limit',
                            f'{where}: ' + ('bodyweight only.' if level == 'bodyweight' else f'{equip} only.')):
            self.drop(s, 'limit', f'{where}: its {level or equip} version would add load.')

    def _limit_effort(self, s, lim, where):
        """A session no harder and no longer than the day allows."""
        top, room = periodise.top_zone(lim, s['sport']), lim.get('max_h') or 99
        easy_zone = 'z1' if top == 'z1' else 'z2'
        if over_cap(s, top):
            if not self.ease(s, room, easy_zone, 'limit', f'{where}: nothing above {top.upper()}.'):
                self.drop(s, 'limit', f'{where}: nothing above {top.upper()}, and no easier version fits.')
        elif s['hours'] > room + 0.01:
            why = f'{where}: shortened to the hours a day it allows.'
            key = _fit_key(s['template'], room) if is_key(s) and s.get('template') in library.KEYS else None
            if not (key and self.replace(s, key, 'limit', why, sport=s['sport'])) and not self.ease(s, room, easy_zone, 'limit', why):
                self.drop(s, 'limit', f'{where}: no version short enough.')

    # ---------------------------------------------------------------- 3. missed sessions
    def missed(self, ramp_from, beyond=()):
        """A missed key session of this week moves, once, if a day keeps the spacing; missed load is never made up."""
        missed = [m['session'] for m in self.matched if m['status'] == 'missed' and m['session']['date'] >= self.monday]
        for s in missed:
            if not is_key(s) or s['family'] == 'race' or s.get('adapted'):
                continue   # once: a session adapt already moved or changed isn't moved again
            did = matching.stand_in(s, beyond)
            if did:
                self._record('missed', s, s, None, 'missed_key', f"Not done on {s['date']:%a}, but {did['name']} on {did['date']:%a} was as much: "
                                                                 'not moved, so the work isn\'t planned twice.')
                continue
            target = _free_day(self.plan, s, self.today, self.monday + timedelta(days=6), self.availability, self.status,
                               ramp_from, self.events)
            if target is None:
                self._record('missed', s, s, None, 'missed_key', 'Missed; no day left this week keeps a day between hard '
                                                                 'sessions, so it is dropped (missed load is not made up).')
                continue
            day, replaced, slot = target
            for r in replaced:
                self.drop(r, 'missed_key', f"Makes room for {s['session']}, moved from {s['date']:%a}.")
            moved = dict(s, date=day, slot=slot, pinned=1)
            self.plan[(day, slot)] = moved
            self._record('move', s, s, moved, 'missed_key', f"Missed on {s['date']:%a %d %b}; moved to {day:%a}, the next "
                                                            'day that keeps a day between hard sessions.', to_date=day)
        for s in missed:
            if not is_key(s):
                self._record('missed', s, s, None, 'missed_easy', 'Missed; dropped (missed load is not made up).')

    def done_early(self, beyond):
        """Today's key session, when yesterday already had as much in its sport beyond its plan: endurance instead."""
        for s in [s for s in self.fresh() if s['date'] == self.today and is_key(s) and s['family'] != 'race' and not matching.is_test(s)]:
            did = matching.stand_in(s, [a for a in beyond if a['date'] < self.today])
            if did:
                self.ease(s, s['hours'], 'z2', 'done_early', f"{did['name']} yesterday was as much: endurance instead.")

    # ---------------------------------------------------------------- 4. load the plan didn't have
    def extra_load(self, extras, readiness, tsb):
        """The next key session is eased if there was extra load, and form or readiness says so."""
        recent = [a for a in extras if a['date'] > self.today - timedelta(days=7)]
        extra_tss = sum(a['tss'] or 0 for a in recent)
        planned = sum(s['planned_tss'] or 0 for s in self.sessions if self.monday <= s['date'] < self.monday + timedelta(days=7))
        deep = tsb is not None and tsb < OVERREACHING_TSB
        if extra_tss <= EXTRA_MIN * planned or not (deep or readiness in ('warning', 'serious')):
            return
        s = next((s for s in self.fresh() if is_key(s) and s['family'] != 'race' and s['date'] > self.today), None)
        if s is None:
            return
        why = (f"{len(recent)} unplanned session(s) in the last 7 days ({extra_tss:.0f} TSS) and "
               f"{f'form {tsb:.0f}' if deep else 'readiness'} say ease off")
        if deep or readiness == 'serious':
            self.ease(s, s['hours'], 'z2', 'extra_load', f'{why}: endurance instead.')
        else:
            self.cap_intensity(s, 'extra_load', why)

    # ---------------------------------------------------------------- 5. readiness
    def readiness(self, level):
        """Today only, and only ever less."""
        for s in [x for x in self.ahead() if x['date'] == self.today and x['family'] != 'race']:
            if level in ('warning', 'serious') and matching.is_test(s) and self._later_test(s):
                continue
            if level == 'warning' and is_key(s):
                self.cap_intensity(s, 'readiness', 'Readiness says train but cap intensity')
            elif level == 'serious' and (s['sport'] == 'other' or strength_mod.is_strength(s)):   # Z1 of it makes no sense
                self.drop(s, 'readiness', 'Readiness says recovery first: no strength today.')
            elif level == 'serious':
                self.ease(s, 1.0, 'z1', 'readiness', 'Readiness says recovery first: at most an hour of Z1, or rest.')


    def _later_test(self, s):
        """A test moves to the first free day from TEST_WAIT_DAYS on. False if there is none: it becomes what the
        verdict asks for."""
        first, last = (self.today + timedelta(days=n) for n in TEST_WAIT_DAYS)
        target = _free_day(self.plan, s, first, last, self.availability, self.status, None, self.events)
        if target is None:
            return False
        day, replaced, slot = target
        for r in replaced:
            self.drop(r, 'readiness', f"Makes room for {s['session']}, moved from {s['date']:%a}.")
        moved = dict(s, date=day, slot=slot, pinned=1)
        self.plan.pop((s['date'], s['slot']), None)
        self.plan[(day, slot)] = moved
        event = next((e for e in self.events if e.get('type') == 'test' and e['start'] == str(s['date'])), None)
        self._record('move', s, s, moved, 'readiness', f'A test needs you fresh, and readiness says otherwise: moved to {day:%a %d %b}.'
                     + (f" Its event, {event['name']}, keeps its date: change it too (tl events edit)." if event else ''), to_date=day)
        return True


def _monday(day):
    return day - timedelta(days=day.weekday())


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
    top = periodise.top_zone(lim, s['sport'])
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


def progression(matched, activities, start_level, today, since=None, beyond=()):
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
        if m['status'] == 'done' or m['status'] == 'missed' and matching.stand_in(s, beyond):   # as much, a day off: no miss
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
