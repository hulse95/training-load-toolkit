"""Pure: an event, the athlete's starting state, availability and limits -> phases and weekly targets (ADR 0024).

Each week gets, per sport: hours, a long session (main sport), minutes in each zone and an estimated TSS, with the
projected CTL as a check, not the target. Every clamp or warning is a decision (week, rule, severity, message), so
the plan can say why week 7 has fewer hours than the line it was on.

Rules and where they come from (data/reports/Adaptive training plan design.md):
- Phases count back from the event: taper (the profile's), Specific (up to 6 weeks), Build (up to 8), Base (the rest).
  Short runways lose Base first, then Build, never the taper. (Vendor practice: TrainingPeaks, TrainerRoad.)
- Recovery weeks every cadence+1 weeks at 60% of the week before (practice: 3:1, or 2:1 for "conservative").
- Taper: volume cut on a falling curve, intensity kept (Bosquet 2007, strong evidence; lengths by event extrapolated).
- CTL ramp capped per approach tier (practice only: 3-8 CTL/week; no evidence-based limit exists for cycling).
- A run's long session never exceeds 110% of the longest run in the 30 days before it (Frandsen 2025, moderate-strong).
- Limits from illness/injury/medical events are never exceeded; until a cleared date only Z1-Z2 is planned.
- A plan for any sport but running keeps a minimum of short easy runs (ADR 0031): cycling and swimming load the
  skeleton too little to keep bone density, and impact does (practice and observational evidence on cyclists' bones).
- Strength sessions (ADR 0035): 2 a week in adaptation, Base and Build, 1 in Specific and the first taper week, none
  in the race week; their time comes out of the main sport's hours and the ramp cap never cuts them.
"""
import math
from datetime import date, timedelta
from typing import Any

from trainingload.domain import load, schema
from trainingload.platform.errors import DataError
from trainingload.plan import demand, strength as strength_mod

# approach -> (CTL ramp cap per week, load weeks per recovery week)
APPROACHES = {'conservative': (3.0, 2), 'moderate': (4.0, 3), 'balanced': (5.0, 3), 'demanding': (6.5, 3),
              'aggressive': (8.0, 3)}
RECOVERY_FRACTION = 0.6
TAPER_HOURS = {1: [0.5], 2: [0.65, 0.45], 3: [0.75, 0.6, 0.45]}   # of the last load week's hours; the race week
TAPER_LONG = {1: [0.0], 2: [0.6, 0.0], 3: [0.75, 0.5, 0.0]}       # excludes the event itself
B_RACE_FRACTION = 0.8          # a B race's week: a short taper
SUPPORT_SHARE = 0.10           # each other sport in the plan, of the week's hours, all easy
SUPPORT_DIST = {'z1': 0.2, 'z2': 0.8}
LONG_STEP_H = {'run': 0.25}    # added to the long session per load week (bike default below)
LONG_STEP_DEFAULT_H = 0.5
LONG_START_H = {'run': 0.5}    # no long session in the last 30 days: start here
LONG_START_DEFAULT_H = 0.75
FALLS_TO, FALLS_FROM = 0.85, 20   # fitness at the goal under this share of today's, from at least this: worth a warning
SLOW_START = 0.4               # no least hours given, and lately under this share of the most asked for
RUN_LONG_SPIKE = 1.10          # Frandsen 2025
DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']
# the minimum running dose (ADR 0031): easy runs a week by phase, none in the race week; each run's minutes
RUN_MINIMUM = {'Base': 2, 'Build': 1, 'Specific': 1, 'recovery': 1, 'Taper': 1}
RUN_MINIMUM_MIN = (20, 30)   # minutes: start, most (start at the most after a 30 min run this month); load weeks
                              # add 10%, rounded down, so the 110% rule for runs (Frandsen 2025) never has to cut it
RUN_MINIMUM_DIST = {'z2': 1.0}
# a trip that allows only another sport (only:run): that sport stands in for the event's, easy (ADR 0067). Runs a week by
# the hours a week run lately (up to, runs), each up to 110% of the longest; rides as the hours lost call for (practice)
STAND_IN = ('run', 'bike')
STAND_IN_RUNS = ((1.0, 3), (2.5, 4), (99.0, 5))
STAND_IN_RUN_RISE, STAND_IN_RUN_FLOOR_H = 1.3, 1.5   # a week's runs: at most this many times the recent hours, or the floor
STAND_IN_MIN_H, STAND_IN_MAX_H = 20 / 60, {'run': 1.0, 'bike': 1.5}


def parse_availability(records, lines=None):
    """availability.csv rows -> {Mon..Sun or YYYY-MM-DD: dict(max_h, sport, slots, indoor)}. Columns: day_or_date,
    max_h (0 = no training that day), and optional sport (any, or the one sport allowed that day), slots (sessions
    a day, 1 or 2; default 2: an easy cross-training session may join another), indoor and notes (kept, not used
    yet). A later row for the same day wins. lines: each row's line in the file (default: one after the other)."""
    out = {}
    for n, r in zip(lines or range(2, len(records) + 2), records):
        key = (r.get('day_or_date') or '').strip()
        key = key[:1].upper() + key[1:3].lower() if key[:3].isalpha() else key
        if key not in DAYS:
            try:
                date.fromisoformat(key)
            except ValueError:
                raise DataError(f'availability.csv line {n}: day_or_date is Mon..Sun or a date YYYY-MM-DD, got {key!r}')
        try:
            h = float(r.get('max_h') or '')
        except ValueError:
            raise DataError(f"availability.csv line {n}: max_h is hours (0 for a day off), got {r.get('max_h')!r}")
        if h < 0:
            raise DataError(f'availability.csv line {n}: max_h can\'t be negative')
        sport = (r.get('sport') or 'any').strip().lower()
        if sport != 'any' and sport not in schema.GROUPS:
            raise DataError(f"availability.csv line {n}: sport is any or one of {', '.join(schema.GROUPS)}, got {sport!r}")
        slots = (r.get('slots') or '2').strip()
        if slots not in ('1', '2'):
            raise DataError(f'availability.csv line {n}: slots is 1 or 2, got {slots!r}')
        out[key] = dict(max_h=h, sport=sport, slots=int(slots), indoor=(r.get('indoor') or '').strip().lower() in ('1', 'yes', 'true'))
    return out


def hours_of(v):
    """An availability value's hours: a dict from parse_availability, or a plain number."""
    return v.get('max_h') if isinstance(v, dict) else v


def layout(start, event_day, taper_weeks, cadence, event_end=None):
    """Weeks from the Monday `start` to the week holding event_day: [{week, start, phase, recovery}]; then, for an
    event whose days run into another week, that week too (after=True: the event's own days, no training)."""
    if start.weekday() != 0:
        raise DataError(f'plan.json start {start} is a {DAYS[start.weekday()]}; use a Monday.')
    n = (event_day - start).days // 7 + 1
    if event_day < start:
        raise DataError(f'The goal event ({event_day}) is before the plan starts ({start}).')
    taper = min(taper_weeks, n)
    loading = n - taper
    spec = min(6, loading)
    build = min(8, loading - spec)
    base = loading - spec - build
    out = []
    for i in range(n):
        phase = 'Base' if i < base else 'Build' if i < base + build else 'Specific' if i < loading else 'Taper'
        recovery = i < loading - 1 and (i + 1) % (cadence + 1) == 0   # never the last week before the taper
        out.append(dict(week=i + 1, start=start + timedelta(days=7 * i), phase=phase, recovery=recovery))
    for i in range(n, (event_end - start).days // 7 + 1 if event_end and event_end > event_day else n):
        out.append(dict(week=i + 1, start=start + timedelta(days=7 * i), phase='Taper', recovery=False, after=True))
    return out


def day_caps(monday, availability):
    """Hours available on each day of the week starting monday: {date: hours or None (no limit)}. availability maps
    'Mon'..'Sun' and 'YYYY-MM-DD' to max hours (or parse_availability's dicts); a date overrides its weekday."""
    out = {}
    for i in range(7):
        d = monday + timedelta(days=i)
        out[d] = hours_of(availability.get(str(d), availability.get(DAYS[i])))
    return out


def long_room(monday, availability, long_day, sport, want):
    """The most hours a long session of `sport` can have that week (None: no limit): long_day's, or, when that day is
    off, too short or kept for another sport, the roomiest other day's, where place.py then puts it."""
    room = {}
    for i, name in enumerate(DAYS):
        a = availability.get(str(monday + timedelta(days=i))) or availability.get(name) or {}
        a = a if isinstance(a, dict) else dict(max_h=a)
        room[name] = a.get('max_h') if a.get('sport', 'any') in ('any', sport) else 0.0
    most = room.get(long_day)
    if most is not None and most < min(want, 1.5):
        have = [h for h in room.values() if h is not None]
        return max(have) if len(have) == len(room) else None
    return most


EQUIPMENT_ORDER = ('bodyweight', 'dumbbells', 'gym')   # strength.EQUIPMENT
ENDURANCE = ('bike', 'run', 'swim')         # events.ENDURANCE: the sports an only: limit chooses between
MEDICAL = ('illness', 'injury', 'medical')   # events.MEDICAL_TYPES
PARTIAL_WEEK_DAYS = 4                        # a trip or block covering fewer days of a week doesn't limit the week


def limits_in(week_start, events, days=7):
    """The limits that hold on any of `days` days from week_start: (limits dict merged, [event names]). Most
    restrictive wins. only:<sport> also puts the other endurance sports in 'no', and is kept as 'only' (the sports
    left). Over a week, a trip, holiday, camp or block counts only if it covers PARTIAL_WEEK_DAYS of its days or more
    (illness, injury and medical limits count from one day): its other days are left to tl plan adapt, which reads
    limits day by day (days=1)."""
    week_end = week_start + timedelta(days=days - 1)
    merged: dict[Any, Any] = {}
    names: list[Any] = []
    for e in events:
        lim = e.get('_limits') or {}
        ill = e.get('type') == 'illness'
        if not lim and not ill:
            continue
        first = date.fromisoformat(e['start'])
        last = date.fromisoformat(e['end'] or e['start'])
        if lim.get('cleared'):
            last = max(last, date.fromisoformat(lim['cleared']) - timedelta(days=1))
        if first > week_end or last < week_start:
            continue
        covered = (min(last, week_end) - max(first, week_start)).days + 1
        if e.get('type') not in MEDICAL and covered < min(days, PARTIAL_WEEK_DAYS):
            continue
        ill = ill and (min(date.fromisoformat(e['end'] or e['start']), week_end) - max(first, week_start)).days + 1 >= min(days, PARTIAL_WEEK_DAYS)
        if ill:   # no training while ill, whatever its limits say (ADR 0082), as tl plan adapt has it
            merged.setdefault('no', set()).update(schema.GROUPS)
            merged['strength'] = 'none'
        elif not lim:   # a few days of the week: those days are left empty (days=1)
            continue
        names.append(e['name'])
        sport = e.get('sport') if e.get('sport') in schema.GROUPS else None
        for s in lim.get('no', []):
            merged.setdefault('no', set()).add(s)
        if lim.get('only'):
            only = set(lim['only']) & merged.get('only', set(ENDURANCE))
            merged['only'] = only
            merged.setdefault('no', set()).update(set(ENDURANCE) - only)
        cap = lim.get('cap') or ('z2' if lim.get('cleared') else None)   # not cleared yet: easy only
        if cap:
            key = 'cap_' + (sport or 'all')
            merged[key] = min(merged.get(key, 'z6'), cap)
        if lim.get('max_h'):
            merged['max_h'] = min(merged.get('max_h', 99), lim['max_h'])
        if lim.get('strength'):   # ADR 0035: none is stricter than bodyweight
            merged['strength'] = 'none' if 'none' in (lim['strength'], merged.get('strength')) else lim['strength']
        if lim.get('equipment'):
            have = [merged['equipment']] if merged.get('equipment') else []
            merged['equipment'] = min(have + [lim['equipment']], key=EQUIPMENT_ORDER.index)
    return merged, names


def limits_on(day, events):
    """The limits that hold on one day (limits_in over that day)."""
    return limits_in(day, events, days=1)


def top_zone(lim, sport):
    """The hardest zone these limits allow in this sport."""
    return min([c for c in (lim.get('cap_all'), lim.get('cap_' + sport)) if c] or ['z6'])


def _capped(minutes, cap):
    """Zone minutes with nothing above `cap`: the excess goes to Z2 (Z1 if the cap is Z1)."""
    keep = demand.ZONES[:demand.ZONES.index(cap) + 1]
    into = 'z1' if cap == 'z1' else 'z2'
    out = {z: (m if z in keep else 0) for z, m in minutes.items()}
    out[into] = out.get(into, 0) + sum(m for z, m in minutes.items() if z not in keep)
    return out


def targets(start, event, profile, approach, weekly_hours, sports, state, availability=None, long_day='Sat',
            events=(), run_minimum=True, strength=None, origin=None, set_weeks=None):
    """The plan: dict(weeks=[{week, start, phase, recovery, sports: {sport: {hours, long_h, zones, tss}}, hours, tss,
    ctl_end, atl_end, notes}], decisions=[{week, rule, severity, message}], summary). run_minimum: keep the minimum
    running dose (ADR 0031) when the event isn't a run; the run's targets then carry sessions (how many) and
    minimum=True. strength: dict(sessions='auto' or 0-2, profile, equipment) for strength sessions (ADR 0035), whose
    targets ('strength') carry sessions, stage, stage_week and tss; None: none. origin: the Monday a plan rebuilt from
    `start` began on (ADR 0063): its phases, recovery weeks and strength stages count from there, as they did, and
    `layout` holds all its weeks (numbered from start's as 1, so the earlier ones 0 and below). set_weeks: {a Monday
    'YYYY-MM-DD': dict(hours, easy)}, the weeks the athlete set (ADR 0066): hours in place of the plan's; easy True: as
    a recovery week, False: a load week where a recovery one was due. The other weeks build on as if it weren't set."""
    if approach not in APPROACHES:
        raise DataError(f"plan.json approach: one of {', '.join(APPROACHES)}, got {approach!r}")
    t = _Targets(start, event, profile, approach, weekly_hours, sports, state, availability or {}, long_day, events,
                 run_minimum, strength, origin, set_weeks or {})
    out = [t.week(i, w) for i, w in enumerate(t.weeks)]
    summary = t.summary(out)   # adds decisions of its own
    return dict(weeks=out, decisions=merged(t.decisions), summary=summary, layout=t.layout)


class _Targets:
    """The weeks' targets, worked out in order: each week builds on the load, the long session and the CTL of the ones
    before it."""

    def __init__(self, start, event, profile, approach, weekly_hours, sports, state, availability, long_day, events,
                 run_minimum, strength, origin=None, set_weeks=None):
        self.start, self.event, self.profile, self.state = start, event, profile, state
        self.availability, self.long_day, self.events, self.strength = availability, long_day, events, strength
        self.approach = approach
        self.cap_ramp, self.cadence = APPROACHES[approach]
        self.main = profile['sport']
        self.others = [s for s in sports if s != self.main]
        self.event_day = date.fromisoformat(event['start'])
        if profile['taper_weeks'] == 1 and self.event_day.weekday() <= 2:   # Monday to Wednesday: its own week is too short to rest in
            self.profile = profile = dict(profile, taper_weeks=2)
        origin = origin if origin and origin < start else start
        self.offset = (start - origin).days // 7
        self.layout = [dict(w, week=w['week'] - self.offset)
                       for w in layout(origin, self.event_day, profile['taper_weeks'], self.cadence,
                                       date.fromisoformat(event.get('end') or event['start']))]
        self.set_weeks = set_weeks or {}
        for w in self.layout:
            easy = self.set_weeks.get(str(w['start']), {}).get('easy')
            if easy is not None and w['phase'] != 'Taper':
                w['recovery'] = easy
        self.weeks = [w for w in self.layout if w['week'] >= 1]
        self.decisions: list[Any] = []

        self.h_peak, h_min = float(weekly_hours['max']), float(weekly_hours.get('min') or 0)
        h0 = sum(state['hours_4wk'].get(s, 0) for s in sports)
        h_start = min(max(h0, h_min), self.h_peak)
        if h0 < h_min:
            self.note(None, 'start', 'info', f'Recent training is {h0:.1f} h/week, below weekly_hours.min {h_min:g}; the plan '
                                             f'starts at {h_start:.1f} h and the ramp cap decides how fast it rises.')
        elif not h_min and h_start < SLOW_START * self.h_peak:
            self.note(None, 'slow_start', 'warn', f'The plan starts at {h_start:.1f} h a week, your average lately, and takes most of its '
                                                  f'length to reach {self.h_peak:g} h. Give a least too (such as {self.h_peak * 0.6:.0f}-{self.h_peak:g}) to start higher.')
        load_idx = [w['week'] for w in self.weeks if w['phase'] != 'Taper' and not w['recovery']]
        self.line = {wk: h_start + (self.h_peak - h_start) * (i / (len(load_idx) - 1) if len(load_idx) > 1 else 1.0)
                     for i, wk in enumerate(load_idx)}   # a load week's hours, before the guardrails
        self.a_weeks, self.b_weeks = self._other_races()

        # what carries over from week to week
        self.ctl, self.atl = state['ctl'], state['atl']
        self.last_load_h, self.last_long = h_start, None
        self.longs: list[Any] = []
        self.l0 = state['longest_30d'].get(self.main) or 0
        if not self.l0:
            self.l0 = LONG_START_H.get(self.main, LONG_START_DEFAULT_H)
            self.note(None, 'long_start', 'info', f'No {self.main} session in the last 30 days: the long session starts at {self.l0:g} h.')
        self.taper_i = profile['taper_weeks'] - sum(1 for w in self.weeks if w['phase'] == 'Taper' and not w.get('after'))   # a short plan has only the last
        self.dose = run_minimum and self.main != 'run'
        lo, hi = RUN_MINIMUM_MIN
        self.run_m = hi if (state['longest_30d'].get('run') or 0) >= hi / 60 else lo
        if self.dose:
            self.note(None, 'run_minimum', 'info', 'A minimum of easy running (2 short runs a week in Base, 1 in Build, recovery and '
                                                   'taper weeks, none in race week; 20-30 min each): cycling and swimming load '
                                                   'bones too little to keep them strong, and running does (ADR 0031). Its time '
                                                   'comes out of the main sport\'s hours. "run_minimum": false in plan.json turns '
                                                   'it off.')
        self.n_adapt = strength_mod.adapt_weeks(self.layout) if strength else 0   # counted from the plan's own start
        self.stand_h: float | None = None   # the longest stand-in run so far, hours: the next trip week's grow from it
        self.stage_weeks: dict[str, int] = {}
        for j, w in enumerate(self.layout[:self.offset]):   # a rebuild: the load weeks before it counted, as they were
            if strength and w['phase'] != 'Taper' and not w['recovery']:
                stage = strength_mod.stage_for(w['phase'], w['recovery'], j, self.n_adapt)
                self.stage_weeks[stage] = self.stage_weeks.get(stage, 0) + 1
        if strength:
            self.note(None, 'strength', 'info', f"Strength ({strength_mod.PROFILES[strength['profile']]['name']}): 2 sessions a "
                                                'week in adaptation, Base and Build, 1 in Specific and the first taper week, none '
                                                'in the last days before the event. Its time comes out of the weekly hours (ADR '
                                                '0035). "strength": false in plan.json turns it off.')

    def note(self, week, rule, severity, message):
        self.decisions.append(dict(week=week, rule=rule, severity=severity, message=message))

    def _other_races(self):
        """(weeks with a second A race, {week: name} of B races)."""
        a_weeks, b_weeks = set(), {}
        for e in self.events:
            if e.get('id') == self.event.get('id') or e.get('type') != 'race' or not e.get('start'):
                continue
            day = date.fromisoformat(e['start'])
            if not self.start <= day < self.event_day:
                continue
            wk = (day - self.start).days // 7 + 1
            if e.get('priority') == 'A':
                a_weeks.add(wk)
                self.note(wk, 'two_a_races', 'warn', f"{e['name']} is also an A race, {(self.event_day - day).days} "
                          f"days before {self.event['name']}. This plan peaks for {self.event['name']} only; its week keeps {int(B_RACE_FRACTION * 100)}% of its hours, as for a B race.")
            elif e.get('priority') == 'B':
                b_weeks[wk] = e['name']
            else:
                self.note(wk, 'c_race', 'info', f"{e['name']} ({'C race' if e.get('priority') else 'no priority, so a C race'}): train through it; it counts as that week's hard session.")
        return a_weeks, b_weeks

    def week(self, i, w):
        """One week's targets."""
        kind = 'taper' if w['phase'] == 'Taper' else 'recovery' if w['recovery'] else 'load'
        lim, lim_names = limits_in(w['start'], self.events)
        where = ', '.join(lim_names)
        hours = self._hours(w, kind, lim, where)
        split, runs = self._split(w, kind, hours)
        st = self._strength(i, w, kind, lim, where) if self.strength else None
        if st:
            h, dist = split[self.main]
            split[self.main] = (max(0.0, h - st['hours']), dist)
        sports = self._sports(w['week'], split, runs, lim, where)
        if st:
            sports['strength'] = st
        self._stand_in(w, kind, split[self.main][0], sports, lim, lim_names)
        sports[self.main]['long_h'] = self._long(w, kind, sports[self.main]['hours'], lim)
        tss = self._ramp_cap(w['week'], sports)
        self._long_after_cap(kind if self._set(w).get('hours') is None else 'set', sports[self.main])
        self.ctl, self.atl = _week(self.ctl, self.atl, tss)
        hours = sum(sp['hours'] for sp in sports.values())
        own = self._set(w)
        if kind == 'load' and self.main not in lim.get('no', ()) and own.get('hours') is None:   # a week a limit emptied, or whose hours you set, says nothing about the next
            self.last_load_h = hours
        elif kind == 'taper':
            self.taper_i += 1
        for s, sp in sports.items():
            sp['tss'] = round(_tss(s, sp))
            sp.pop('tss_fixed', None)
        return dict(week=w['week'], start=str(w['start']), phase=w['phase'], recovery=w['recovery'], sports=sports,
                    hours=round(hours, 2), tss=round(tss), ctl_end=round(self.ctl, 1), atl_end=round(self.atl, 1),
                    limits=lim_names, **({'set': own} if own else {}))

    def _set(self, w):
        """What the athlete set for this week: {hours, easy}, or {} (ADR 0066)."""
        return self.set_weeks.get(str(w['start']), {})

    def _hours(self, w, kind, lim, where):
        """The week's hours: its place in the build, less for a race, what is available and limits."""
        wk = w['week']
        if kind == 'load':
            hours = self.line[wk]
        elif kind == 'recovery':
            hours = self.last_load_h * RECOVERY_FRACTION
        elif w.get('after'):   # the rest of a goal event that ran past Sunday: the event, nothing else
            hours = 0.0
        else:
            hours = self.last_load_h * TAPER_HOURS[self.profile['taper_weeks']][self.taper_i]
            if self._race_week(w):   # those hours are for a race at the weekend: fewer days before it, fewer hours
                hours *= min(1.0, (self.event_day - w['start']).days / 5)
        if wk in self.b_weeks or wk in self.a_weeks:
            hours *= B_RACE_FRACTION
        if wk in self.b_weeks:
            self.note(wk, 'b_race', 'info', f'{self.b_weeks[wk]} (B race): {int(B_RACE_FRACTION * 100)}% of the week\'s hours, '
                                            'a short taper into it.')
        if self._set(w).get('hours') is not None:
            hours = float(self._set(w)['hours'])
            self.note(wk, 'week_set', 'info', f'You set this week to {hours:g} h.')
        caps = day_caps(w['start'], self.availability)
        if all(v is not None for v in caps.values()) and hours > sum(caps.values()):
            self.note(wk, 'availability', 'warn', f'{hours:.1f} h planned but {sum(caps.values()):g} h available: '
                                                  f'capped to {sum(caps.values()):g} h.')
            hours = float(sum(caps.values()))
        if lim.get('max_h') and hours > lim['max_h'] * 7:
            hours = lim['max_h'] * 7
            self.note(wk, 'limit', 'warn', f"{where}: at most {lim['max_h']:g} h a day.")
        return hours

    def _split(self, w, kind, hours):
        """({sport: (hours, share of each zone)}, how many minimum runs), the event's sport first."""
        main, others = self.main, self.others
        dist = self.profile['dist']['base' if kind == 'recovery' else 'specific' if kind == 'taper' else w['phase'].lower()]
        split = {main: (hours - SUPPORT_SHARE * hours * len(others), dist)}
        split.update({s: (SUPPORT_SHARE * hours, SUPPORT_DIST) for s in others})
        if not self.dose:
            return split, 0
        runs = 0 if self._race_week(w) else RUN_MINIMUM['recovery' if kind == 'recovery' else w['phase']]   # none in race week
        if kind == 'load' and w['week'] != self.weeks[0]['week']:
            self.run_m = min(RUN_MINIMUM_MIN[1], math.floor(self.run_m * RUN_LONG_SPIKE))
        need = runs * self.run_m / 60
        have = split['run'][0] if 'run' in split else 0.0
        if need > have:
            split[main] = (max(0.0, split[main][0] - (need - have)), split[main][1])
            split['run'] = (need, split['run'][1] if 'run' in split else RUN_MINIMUM_DIST)
        return split, runs

    def _strength(self, i, w, kind, lim, where):
        """The week's strength target, or None."""
        cfg = self.strength
        stage = strength_mod.stage_for(w['phase'], w['recovery'], i + self.offset, self.n_adapt)
        n = strength_mod.PER_WEEK[stage] if cfg['sessions'] == 'auto' else int(cfg['sessions'])
        if kind == 'taper':
            n = 0 if self._race_week(w) else min(n, 1)
        if lim.get('strength') == 'none' and n:
            self.note(w['week'], 'limit', 'warn', f'{where}: no strength this week.')
            n = 0
        stage_week = self.stage_weeks.get(stage, 0)
        if kind == 'load':
            self.stage_weeks[stage] = stage_week + 1
        one = strength_mod.session(cfg['profile'], stage, stage_week, w['recovery'],
                                   lim.get('equipment') or cfg['equipment'], lim.get('strength')) if n else None
        if not one:
            return None
        return dict(hours=round(n * one['hours'], 2), zones={}, long_h=0.0, sessions=n, minimum=True,
                    stage=stage, stage_week=stage_week, tss_fixed=n * one['planned_tss'])

    def _sports(self, wk, split, runs, lim, where):
        """{sport: its hours and minutes in each zone}, within the week's limits."""
        out = {}
        for s, (h, dist) in split.items():
            if s in lim.get('no', ()):
                self.note(wk, 'limit', 'warn', f'{where}: no {s} this week.')
                h = 0.0
            zones = {z: round(h * 60 * f) for z, f in dist.items()}
            cap = top_zone(lim, s)
            if cap != 'z6' and any(zones.get(z) for z in demand.ZONES[demand.ZONES.index(cap) + 1:]):
                zones = _capped(zones, cap)
                self.note(wk, 'limit', 'warn', f'{where}: {s} kept to {cap.upper()} and below.')
            out[s] = dict(hours=round(h, 2), zones=zones, long_h=0.0)
            if s == 'run' and runs and h:
                out[s].update(sessions=runs, minimum=True)
        return out

    def _stand_in(self, w, kind, lost, sports, lim, names):
        """A trip allows only another sport (only:run): easy sessions of it in place of the event's sport, no more hours
        than that sport loses (ADR 0067). Not for illness, injury or a medical limit, where easing off is the point, nor
        in the race week."""
        sport = next((s for s in STAND_IN if s in lim.get('only', ()) and s != self.main), None)
        medical = any(e['name'] in names and e.get('type') in MEDICAL for e in self.events)
        if self.main not in lim.get('no', ()) or not sport or medical or lost <= 0 or self._race_week(w):
            return
        if sport == 'run':
            recent = self.state['hours_4wk'].get('run', 0)
            n = next(k for most, k in STAND_IN_RUNS if recent <= most)
            if self.stand_h is None:
                self.stand_h = max(self.state['longest_30d'].get('run') or 0 if w['week'] - self.weeks[0]['week'] < 4 else 0,
                                   self.run_m / 60 if self.dose else 0)
            size = min(STAND_IN_MAX_H['run'], RUN_LONG_SPIKE * self.stand_h)
            n = n if kind == 'load' else max(2, n - 1)
            size = min(size, max(STAND_IN_RUN_FLOOR_H, STAND_IN_RUN_RISE * recent) / n)
        else:
            n, size = 4 if kind == 'load' else 3, min(STAND_IN_MAX_H['bike'], lost / 3)
        size = min(max(STAND_IN_MIN_H, math.floor(size * 60) / 60), lost)
        n = min(n, max(1, int(lost / size + 0.01)))
        had = sports.get(sport, {})
        if n * size <= had.get('hours', 0) or size < 0.25:   # the week's easy runs do already
            return
        if sport == 'run':
            self.stand_h = max(self.stand_h or 0, size)
        zones = _capped({'z2': round(n * size * 60)}, top_zone(lim, sport))
        where = ', '.join(names)
        sports[sport] = dict(hours=round(n * size, 2), zones=zones, long_h=0.0, sessions=n, stand_in=where)
        self.note(w['week'], 'stand_in', 'info', f'{where} allows only {sport}: ' + (
            f'easy runs stand in for the {self.main}, as many and as long as your recent running allows.' if sport == 'run'
            else f'easy rides stand in for the {self.main}.'))

    def _long(self, w, kind, main_hours, lim):
        """The length of the week's long session, in the event's sport."""
        wk, main, profile = w['week'], self.main, self.profile
        before = self.last_long if self.last_long is not None else self.l0
        if kind == 'load':
            lng = min(before + LONG_STEP_H.get(main, LONG_STEP_DEFAULT_H), profile['long_target_h'])
        elif kind == 'recovery':
            lng = 0.75 * before
        elif w.get('after'):
            lng = 0.0
        else:
            lng = TAPER_LONG[profile['taper_weeks']][self.taper_i] * before
        if main == 'run' and lng:
            recent = [x for x in self.longs[-4:] if x > 0] + ([self.l0] if wk <= 4 else [])
            base = max(recent) if any(recent) else (self.l0 or self.last_long or 0)   # after weeks without running: rebuild
            spike = math.floor(RUN_LONG_SPIKE * base * 100) / 100   # floored: the stored value obeys the rule
            if lng > spike + 1e-9:
                self.note(wk, 'run_spike', 'info', 'Long run held to 110% of the longest in the 30 days before (Frandsen 2025).')
                lng = spike
        share = 0.65 if profile['duration_h'] >= 5 else 0.5
        cap = min([c for c in (long_room(w['start'], self.availability, self.long_day, main, lng), lim.get('max_h'),
                               share * main_hours) if c is not None])
        if lng > cap + 1e-9:
            if kind == 'load':
                self.note(wk, 'long_cap', 'info', f'Long session held back by the {self.long_day} slot, limits, or '
                                                  f'{int(share * 100)}% of the week\'s hours.')
            lng = cap
        lng = 0.0 if main in lim.get('no', ()) else round(lng, 2)
        if kind == 'load' and lng > 0 and self._set(w).get('hours') is None:   # a week without the sport (a limit) doesn't reset the progression
            self.last_long = lng
        self.longs.append(lng)
        return lng

    def _race_week(self, w):
        """The week holding the goal event's first day, and any after it that the event runs into."""
        return w['start'] + timedelta(days=6) >= self.event_day

    def _long_after_cap(self, kind, sp):
        """The long session held to its share of the week's hours again after the ramp cap cut them: a 3 h ride in
        a 2 h week isn't a long ride but the whole week twice."""
        share = 0.65 if self.profile['duration_h'] >= 5 else 0.5
        most = round(share * sp['hours'], 2)
        if sp['long_h'] > most + 1e-9:
            sp['long_h'] = most
            self.longs[-1] = most
            if kind == 'load' and most > 0:   # the next week's long grows from this one's as planned
                self.last_long = most

    def _ramp_cap(self, wk, sports):
        """Scales the week down until CTL rises by no more than the tier allows. Returns its TSS."""
        tss = sum(_tss(s, sp) for s, sp in sports.items())
        rise = _week(self.ctl, self.atl, tss)[0] - self.ctl
        if rise <= self.cap_ramp + 1e-9 or tss <= 0:
            return tss
        allowed = _ramp_fraction(self.ctl, self.cap_ramp, tss) * tss
        fixed = sum(_tss(s, sp) for s, sp in sports.items() if sp.get('minimum'))   # a minimum is never cut
        f = max(0.0, (allowed - fixed) / (tss - fixed)) if tss > fixed else 1.0
        self.note(wk, 'ramp_cap', 'warn', f'{tss:.0f} TSS would raise CTL by {rise:.1f}; the {self.approach} cap is '
                                          f'{self.cap_ramp:g}/week, so the week is cut to {allowed / tss * 100:.0f}% ({allowed:.0f} TSS).')
        for sp in sports.values():
            if not sp.get('minimum'):
                sp['hours'] = round(sp['hours'] * f, 2)
                sp['zones'] = {z: round(m * f) for z, m in sp['zones'].items()}
        return fixed + (tss - fixed) * f

    def summary(self, out):
        """The plan in a few numbers, noting where it falls short of what was asked."""
        first_build = next((w for w in out if w['phase'] != 'Base'), out[-1])
        base_end = out[out.index(first_build) - 1] if out.index(first_build) else None
        if base_end and base_end['ctl_end'] < self.state['ctl'] - 5:
            self.note(None, 'easier_than_now', 'info', f"CTL falls from {self.state['ctl']:.0f} to {base_end['ctl_end']:.0f} by the end of "
                                                       'Base: the plan is easier than your recent training (mostly Z2). That is the '
                                                       'design for a base phase; raise weekly_hours.min to hold more load.')
        peak = max(w['hours'] for w in out)
        if peak < self.h_peak - 0.25:
            self.note(None, 'feasibility', 'warn', f'Weekly hours peak at {peak:.1f} h, short of weekly_hours.max {self.h_peak:g} h '
                                                   '(the ramp cap, availability or limits held them back).')
        end, now = out[-1]['ctl_end'], self.state['ctl']
        if end < now * FALLS_TO and now >= FALLS_FROM:
            self.note(None, 'fitness_falls', 'warn', f'Fitness (CTL) falls from {now:.0f} to {end:.0f} by the goal: these hours hold less '
                                                     'than your recent training. More hours a week would keep it.')
        best_long, want = max(w['sports'][self.main]['long_h'] for w in out), self.profile['long_target_h']
        if best_long < want - 0.05:
            self.note(None, 'feasibility', 'warn', f"The long {self.main} session reaches {best_long:.2f} h of the {want:g} h "
                                                   f"this event calls for: more weeks, or more time on {self.long_day}, would close the gap.")
        return dict(weeks=len(out), peak_hours=round(peak, 2), long_h=round(best_long, 2), long_target_h=want,
                    ctl_at_event=out[-1]['ctl_end'], ramp_cap=self.cap_ramp, cadence=f'{self.cadence}:1')


def _tss(sport, sp):
    """A sport's estimated TSS for the week: from its zone minutes, or strength's computed sessions."""
    if 'tss_fixed' in sp:
        return sp['tss_fixed']
    return sp['hours'] * demand.tss_per_hour({z: m / max(1, sp['hours'] * 60) for z, m in sp['zones'].items()}, sport)


def merged(decisions):
    """One decision per (rule, severity, message), with the weeks it applies to: weeks [3, 5, 6] (empty: the whole plan)."""
    out: dict[Any, Any] = {}
    for d in decisions:
        key = (d['rule'], d['severity'], d['message'])
        e = out.setdefault(key, dict(rule=d['rule'], severity=d['severity'], message=d['message'], weeks=[]))
        if d['week'] is not None and d['week'] not in e['weeks']:
            e['weeks'].append(d['week'])
    return list(out.values())


def _week(ctl, atl, tss):
    """CTL and ATL after a week with tss spread evenly over its days."""
    for _ in range(7):
        ctl, atl, _ = load.step(ctl, atl, tss / 7)
    return ctl, atl


def _ramp_fraction(ctl, cap, tss):
    """The fraction of a week's tss that raises CTL by exactly `cap` (CTL after 7 days is linear in daily TSS)."""
    keep = (1 - load.K_CTL) ** 7
    daily = (ctl + cap - ctl * keep) / (1 - keep)
    return max(0.0, min(1.0, daily * 7 / tss))
