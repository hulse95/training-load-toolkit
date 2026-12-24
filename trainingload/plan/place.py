"""Pure: weekly targets -> sessions on days (ADR 0025).

For each week and the event's sport: the long session first (on the long day), then the key sessions (the zones
with the most minutes left, at most max_key_sessions, never on consecutive hard days), then easy sessions filling the
hours on the days left; other sports' easy sessions go on free days or as a second session on an easy day. Races,
pinned sessions and limits are fixed first. Everything placed is a dict(date, slot, sport, session...) with a `why`.

Rules (data/reports/Adaptive training plan design.md, "The algorithm"): no hard sessions on consecutive days (practice);
at most 2-3 intensity sessions a week, 1 when time is short (Runna's experience); key sessions scaled, not swapped;
the day before a race is short with openers; nothing after the goal race. Strength (ADR 0035) goes after a key
session on its day or on an easy day, never the day before a key or long session, never on consecutive days, and not
in the last days before the goal event. A key session with no day of its own goes inside the long ride, and a session
the athlete took out stays out (ADR 0066).
"""
from dataclasses import dataclass, field
from datetime import date, timedelta
from itertools import combinations
from typing import Any

from trainingload.domain.actions import TEST_GAP_DAYS, names_test
from trainingload.plan import demand, library, periodise, strength as strength_mod

TYPICAL_EASY_H = {'bike': 1.25, 'run': 0.75}                # easy hours are split into sessions of about this
KEY_MIN_H = {'bike': 0.9, 'run': 0.75}                     # about the shortest key session, hours
MIN_WORK = {'z6': 4, 'z5': 10, 'z4': 15, 'z3': 20}          # a key session for a zone needs this many minutes
START_LEVEL = {'conservative': 2, 'moderate': 3, 'balanced': 3, 'demanding': 4, 'aggressive': 5}
PREFERRED_KEY_DAYS = [1, 3, 2, 4, 0, 6, 5]                   # Tue, Thu, Wed, Fri, Mon, Sun, Sat
LONG_TEMPO = ('road_race', 'gran_fondo', 'gravel', 'ultra_bike')
LONG_MP = ('half', 'marathon')
DURABILITY = ('road_race', 'gran_fondo', 'gravel', 'ultra_bike')
OVERNIGHT = ('ultra_bike', 'ultra_run')
LONG_WORK = {'bike': ('z3', 'z4')}                          # the zones whose work can go inside the long session
RACE_WEEK_MOST_H = 1.5                                     # a session in the week of the goal, hours
RACE_WEEK_WORK = 0.5                                       # of a key session's most work, that week
RACE_WEEK_CLEAR = 3                                        # days from its key session to the goal
LONG_WORK_MIN_H = 2.0                                      # the shortest long session that takes it
KIT = ('gran_fondo', 'gravel', 'ultra_bike', 'trail', 'ultra_run')
BACK_TO_BACK = ('ultra_bike', 'ultra_run')
STRIDES = ('5k', '10k', 'half', 'marathon')
# expected race intensity (IF; running: speed / threshold speed), for a race's planned TSS (practice; the Unbound
# and ultra case data put long events at IF 0.5-0.7)
RACE_IF = {'crit': 0.95, 'mtb_xc': 0.95, 'time_trial': 1.0, 'hill_climb': 1.02, 'road_race': 0.8, 'gran_fondo': 0.72,
           'gravel': 0.7, 'ultra_bike': 0.6, '5k': 1.05, '10k': 1.0, 'half': 0.95, 'marathon': 0.88, 'trail': 0.75,
           'ultra_run': 0.65}


def extras(weeks, discipline, sport):
    """{week: [extra]}: the one-off sessions an event calls for. test: first load week of Build; durability: the
    middle load week of Specific; overnight: Specific's second-to-last load week; kit: its last; b2b: every Specific
    load week."""
    out: dict[Any, Any] = {}
    add = lambda wk, x: out.setdefault(wk, []).append(x)
    load_wk = lambda phase: [w['week'] for w in weeks if w['phase'] == phase and not w['recovery']]
    build, spec = load_wk('Build'), load_wk('Specific')
    if build and sport in ('bike', 'run'):
        add(build[0], 'test')
    if spec:
        if discipline in DURABILITY and len(spec) >= 3:
            add(spec[len(spec) // 2 - 1], 'durability')
        if discipline in OVERNIGHT and len(spec) >= 2:
            add(spec[-2], 'overnight')
        if discipline in KIT:
            add(spec[-1], 'kit')
        if discipline in BACK_TO_BACK:
            for wk in spec:
                add(wk, 'b2b')
    return out


def race_session(event, prof, th, day_index=0, days=1):
    """A race as a session: its expected hours (split over its days) at the discipline's race intensity."""
    hours = min(24.0, prof['duration_h'] / days)
    i_f = RACE_IF.get(prof['discipline'], 0.75)
    m = round(hours * 60)
    s = dict(template='race', family='race', key=True, steps=[(m, (i_f, i_f), '')],
             name=f"{'TEST' if event.get('type') == 'test' else 'RACE'}: {event['name']}"
                  + (f' (day {day_index + 1} of {days})' if days > 1 else ''))
    out = library.finish(prof['sport'], s, th)
    out['structure'] = f"{library.fmt_h(m)} at about {round(i_f * 100)}% of threshold"
    return out


@dataclass
class _Plan:
    """What every week of a plan shares. levels: {key session family: its level}, rising from week to week."""
    prof: Any
    th: Any
    max_key: int
    long_day: str
    start_level: int
    event_start: date
    levels: dict[Any, Any] = field(default_factory=dict)
    decisions: list[Any] = field(default_factory=list)

    @property
    def main(self):
        return self.prof['sport']

    def note(self, week, rule, severity, message):
        self.decisions.append(dict(week=week, rule=rule, severity=severity, message=message))


def plan_weeks(targets, prof, event, events, availability, th, approach, max_key, long_day, pinned=(), state=None,
               strength=None, levels=None, skipped=()):
    """All weeks: (sessions [dict(date, slot, week, phase, sport, ...session)], decisions). strength: dict(profile,
    equipment, maxes) for the targets' strength sessions (ADR 0035). levels: {family: level} the key sessions reached
    in the weeks before (a rebuild); the one-off sessions are those of the plan's whole layout, so a test already
    behind a rebuild isn't set again. skipped: the sessions the athlete took out (dict(date, sport, hours, zones, key,
    long, strength)): each keeps its place, hours and work, and nothing is put there (ADR 0066)."""
    plan = _Plan(prof, th, max_key, long_day, START_LEVEL.get(approach, 3), date.fromisoformat(event['start']),
                 levels=dict(levels or {}))
    xs = extras(targets.get('layout') or targets['weeks'], prof['discipline'], plan.main)
    event_end = date.fromisoformat(event.get('end') or event['start'])
    out, prev_hard = [], False
    fixed_all = fixed_sessions(event, prof, events, pinned, th, targets['weeks'][0]['start'], event_end)
    for w in targets['weeks']:
        monday = date.fromisoformat(w['start'])
        lim, _ = periodise.limits_in(monday, events)
        days = week_days(monday, availability, lim, event_end, events)
        fixed = [f for f in fixed_all if monday <= f['date'] <= monday + timedelta(days=6)]
        x = xs.get(w['week'], [])
        if any(_is_test(f, plan.main) and abs((f['date'] - monday).days) < TEST_GAP_DAYS for f in fixed_all):
            x = [e for e in x if e != 'test']   # you set a test near it: a second one measures nothing new
        out_of = [g for g in skipped if monday <= g['date'] <= monday + timedelta(days=6)]
        for g in out_of:
            days[(g['date'] - monday).days]['no'].add(g['sport'])
        placed, prev_hard = Week(w, days, fixed, plan, lim, x, prev_hard, out_of).place()
        if strength and w['sports'].get('strength'):
            placed += strength_week(w, days, placed, strength, events, plan.event_start, plan.note,
                                    out_of)
        for s in placed:
            s.update(week=w['week'], phase=w['phase'])
        out += placed
    return out, plan.decisions


def fixed_sessions(event, prof, events, pinned, th, first_monday, event_end):
    """Races (the goal and any other in the plan) and pinned rows, as placed sessions, each in a slot of its own."""
    out: list[Any] = []
    start = date.fromisoformat(event['start'])
    n = (event_end - start).days + 1
    for i in range(n):
        out.append(dict(race_session(event, prof, th, i, n), date=start + timedelta(days=i), slot=1, pinned=0, priority='A',
                        why='The goal event.'))
    first = date.fromisoformat(first_monday)
    for e in events:
        if e.get('type') != 'race' or e.get('id') == event.get('id'):
            continue
        d = date.fromisoformat(e['start'])
        if not first <= d < start:
            continue
        p, prio = demand.profile(e), e.get('priority') or 'C'   # no priority: trained through, as a C race
        out.append(dict(race_session(e, p, th), date=d, slot=_slot(out, d), pinned=0,
                        priority='B' if prio == 'A' else prio,
                        why=f'{prio} race: ' + ('trained through; it is the week\'s hard session.' if prio == 'C'
                                                         else 'a short taper into it.')))
    races = {s['date'] for s in out}
    for p in pinned:
        if p['template'] == 'race' and p['date'] in races:
            continue   # the same race, kept from before
        out.append(dict(p, pinned=1, slot=_slot(out, p['date'], p['slot']), why=p.get('why') or 'Pinned: kept when the plan is regenerated.'))
    return out


def _slot(placed, day, want=1):
    """Slot `want` on that day, or the first free one if it is taken."""
    taken = {p['slot'] for p in placed if p['date'] == day}
    return want if want not in taken else next(n for n in range(1, len(taken) + 2) if n not in taken)


def is_long(template, name):
    """Whether a session is a long one: by its template, or its name if the athlete wrote it (template '', or 'pinned' once
    the plan has been built around it)."""
    return '_long' in template or (template in ('', 'pinned') and (name or '').lower().startswith('long'))


def _is_long(p):
    """Whether a pinned row is the week's long session."""
    return is_long(p['template'], p['name'])


def _is_test(p, sport):
    return bool(p.get('pinned')) and p['sport'] == sport and p['template'] != 'race' and (
        p['template'].endswith('_test') or names_test(p['name']))


def _is_strength(p):
    return strength_mod.is_strength(p) or p['template'].startswith('strength') or (
        p['sport'] == 'other' and p['name'].lower().startswith('strength'))


def week_days(monday, availability, lim, event_end, events=()):
    """[dict(date, i, cap, sport, slots, no)] for the week; cap 0 = no training (a day off, or after the goal event);
    no: the sports that day's events rule out. A trip over only some of the week's days doesn't limit the week
    (periodise.limits_in) but does limit its own days: no long ride on the day the athlete flies out."""
    out = []
    for i in range(7):
        d = monday + timedelta(days=i)
        a = availability.get(str(d)) or availability.get(periodise.DAYS[i]) or {}
        cap = a.get('max_h')
        day_lim = periodise.limits_on(d, events)[0] if events else {}
        for h in (lim.get('max_h'), day_lim.get('max_h')):
            if h is not None:
                cap = h if cap is None else min(cap, h)
        if d > event_end:
            cap = 0.0
        out.append(dict(date=d, i=i, cap=cap, sport=a.get('sport', 'any'), slots=a.get('slots', 2),
                        no=set(lim.get('no', ())) | set(day_lim.get('no', ()))))
    return out


def allows(day, sport):
    return day['cap'] != 0 and day['sport'] in ('any', sport) and sport not in day.get('no', ())


class Week:
    """One week's sessions, placed in this order: what is fixed, the long session, the key sessions, the easy ones, then
    the other sports. Each step uses up hours, zone minutes and days, and the next works with what is left."""

    def __init__(self, w, days, fixed, plan, lim, xs, prev_hard, skipped=()):
        self.w, self.days, self.fixed, self.plan, self.lim, self.xs, self.prev_hard = w, days, fixed, plan, lim, xs, prev_hard
        self.main, self.prof, self.th = plan.main, plan.prof, plan.th
        self.target = w['sports'].get(self.main, dict(hours=0, long_h=0, zones={}))
        self.hours_left = self.target['hours']
        self.zones = dict(self.target['zones'])
        self.top = demand.ZONES.index(periodise.top_zone(lim, self.main))
        self.skipped = list(skipped)
        self.race_week = days[0]['date'] <= plan.event_start <= days[-1]['date']
        self.placed: list[Any] = []
        self.hard: set[Any] = set()          # day indexes with a hard session
        self.used: dict[Any, Any] = {}       # {day index: [slots]}
        self.long_day, self.long_hours = None, None   # the long session's day index and hours, once placed

    def place(self):
        """Returns (the week's sessions, whether Sunday was hard)."""
        self.place_fixed()
        self.place_long()
        keys, days_for_keys = self.choose_keys()
        easy_days = [d for d in self.days if self.free(d) and d['i'] not in days_for_keys and d['i'] != self.long_day]
        keys = self.build_keys(keys, days_for_keys)
        self.place_easy(easy_days)
        self.place_keys(keys)
        if not self.race_week and self.hours_left >= max(0.5, library.SHORT.get(self.main, 0.5)):   # less than a session's worth is rounding
            self.note('unplaced', 'warn', f'{self.hours_left:.1f} h of {self.main} could not be placed: not enough days free '
                                          '(availability.csv) after the long and key sessions.')
        for sport, t in self.w['sports'].items():
            if sport not in (self.main, 'strength') and t['hours'] >= 0.25:
                self.place_other(sport, t)
        return self.placed, 6 in self.hard

    # ---------------------------------------------------------------- shared by the steps
    def note(self, rule, severity, message):
        self.plan.note(self.w['week'], rule, severity, message)

    def allowed(self, zone):
        return demand.ZONES.index(zone) <= self.top

    def free(self, d):
        return allows(d, self.main) and d['i'] not in self.used and d['date'] < self.plan.event_start

    def index(self, s):
        return (s['date'] - self.days[0]['date']).days

    def put(self, day, s, why, slot=1):
        s = dict(s, date=day['date'], slot=slot, why=why)
        s.setdefault('pinned', 0)
        self.placed.append(s)
        self.used.setdefault(day['i'], []).append(slot)
        return s

    # ---------------------------------------------------------------- 1. races and pinned sessions
    def place_fixed(self):
        for f in self.fixed:
            i = self.index(f)
            self.placed.append(f)
            self.used.setdefault(i, []).append(f['slot'])
            if f.get('key'):
                self.hard.add(i)
            if f['sport'] == self.main and f.get('priority') != 'A':   # a B or C race counts towards its week; the goal doesn't
                self.hours_left -= f['hours']
                if f.get('pinned'):
                    _take(self.zones, f['zones'])
        self.hard.update(self.index(g) for g in self.skipped if g['key'] or g['long'])   # so the days around it stay as they were
        for g in self.skipped:
            if g['sport'] == self.main:
                self.used.setdefault(self.index(g), [1])
        if (self.w.get('set') or {}).get('hours') is None:   # hours the athlete set are what the week holds
            for g in self.skipped:
                if g['sport'] == self.main:
                    self.hours_left -= g['hours']
                    _take(self.zones, g['zones'])
        races = sorted(self.index(p) for p in self.placed if p['template'] == 'race')
        before = self.days[races[0] - 1] if races and races[0] > 0 else None
        op = library.opener(self.main, None if before is None or before['cap'] is None else before['cap'] * 60)
        if before and op and allows(before, self.main) and before['i'] not in self.used and self.allowed('z5'):
            s = self.put(before, library.finish(self.main, op, self.th), 'The day before a race: short, with openers.')
            self.hours_left -= s['hours']

    # ---------------------------------------------------------------- 2. the long session
    def place_long(self):
        long_h = self.target.get('long_h') or 0
        own = next((f for f in self.fixed if f.get('pinned') and f['sport'] == self.main and _is_long(f)), None)
        if own:   # you pinned the week's long session: no second one
            long_h, self.long_hours = 0, own['hours']
            self.hard.add(self.index(own))
        if any(f['template'] == 'race' and f['family'] == 'race' and f.get('priority') == 'B' for f in self.fixed):
            long_h = 0   # a B race week: the race is the week's long session
        if any(g['long'] and g['sport'] == self.main for g in self.skipped):
            long_h = 0   # the athlete took it out
        day = self._long_day(long_h) if long_h >= library.SHORT.get(self.main, 0.5) else None
        if day is None:
            return
        if day['cap'] is not None and day['cap'] < long_h:
            self.note('long_cap', 'info', f"The long session fits {day['cap']:g} h on {periodise.DAYS[day['i']]}.")
            long_h = day['cap']
        variant, quality_min, why = self._long_variant()
        s = library.finish(self.main, library.long_session(self.main, long_h, variant, quality_min), self.th)
        self.long_day, self.long_hours = day['i'], s['hours']
        self._put_hard(day, s, why)
        nxt = self.days[day['i'] + 1] if 'b2b' in self.xs and day['i'] < 6 else None
        if nxt and self.free(nxt):
            h2 = round(min(long_h * 0.6, nxt['cap'] if nxt['cap'] is not None else 99), 2)
            if h2 >= library.SHORT.get(self.main, 0.5):
                self._put_hard(nxt, library.finish(self.main, library.long_session(self.main, h2, 'b2b'), self.th),
                               'Back-to-back: the second long day trains riding on tired legs, as in a multi-day event.')

    def _long_day(self, long_h):
        """The long day if it has room, else the free day with the most."""
        cands = [d for d in self.days if self.free(d) and d['i'] not in self.hard]
        pref = next((d for d in cands if periodise.DAYS[d['i']] == self.plan.long_day
                     and (d['cap'] is None or d['cap'] >= min(long_h, 1.5))), None)
        return pref or max(cands, key=lambda d: (d['cap'] is None, d['cap'] or 0, d['i']), default=None)

    def _long_variant(self):
        """(variant, minutes of quality in it, why) for library.long_session."""
        if 'overnight' in self.xs:
            return 'overnight', 0, 'Rehearses riding through the night, as the event will need.'
        if 'kit' in self.xs:
            return 'kit', 0, 'The last big week: ride with everything you will race with.'
        if 'durability' in self.xs and self.allowed('z4'):
            return 'durability', 0, ('Durability benchmark: the best 20 min late in a long ride, against '
                                     'your fresh FTP. Note the power; under 5-10% lower is a good sign.')
        why = f"Long session, building towards the {self.prof['long_target_h']:g} h the event calls for."
        if self.w['phase'] in ('Build', 'Specific') and not self.w['recovery'] and self.allowed('z3'):
            if self.prof['discipline'] in LONG_TEMPO and self.main == 'bike':
                return 'tempo', min(self.zones.get('z3', 0) * 0.5, 40), why
            if self.prof['discipline'] in LONG_MP and self.main == 'run':
                return 'mp', min(self.zones.get('z3', 0) * 0.6, 45), why
        return None, 0, why

    def _put_hard(self, day, s, why):
        self.put(day, s, why)
        self.hard.add(day['i'])
        self.hours_left -= s['hours']
        _take(self.zones, s['zones'])

    # ---------------------------------------------------------------- 3. the key sessions
    def choose_keys(self):
        """([(zone, template, minutes of work)], their day indexes): the zones with the most work left, on days that keep
        the spacing."""
        picks = self._pick_zones(self._key_count())
        if 'test' in self.xs and self.allowed('z5') and picks:
            picks[0] = ('test', None, 0)
        far = lambda d: self.free(d) and (not self.race_week or (self.plan.event_start - d['date']).days >= RACE_WEEK_CLEAR)
        on = _key_days(self.days, len(picks), self.hard, self.prev_hard, far)
        if len(on) < len(picks):
            inside = self._work_in_long(picks)
            picks = [p for p in picks if p is not inside]
        if len(on) < len(picks):
            self.note('key_dropped', 'info', f"{len(picks) - len(on)} key session(s) left out: no day free that isn't next to "
                                             'another hard day.')
        return picks[:len(on)], on

    def _work_in_long(self, picks):
        """More key sessions than days that keep the spacing: puts the work of one inside the long ride, which is a hard
        day already (ADR 0066). The lowest zone goes there: it does best on tired legs, and the harder work is done
        fresh. Returns the pick that went in, or None."""
        s = next((p for p in self.placed if p.get('template') == f'{self.main}_long' and not p['pinned']), None)
        fits = [p for z in LONG_WORK.get(self.main, ()) for p in picks if p[0] == z]
        if not s or not fits or s['hours'] < LONG_WORK_MIN_H or self.w['recovery'] or self.w['phase'] == 'Taper':
            return None
        _, tid, take = fits[0]
        family = library.KEYS[tid]['family']
        new = library.long_with_work(self.main, s['hours'], tid, take, max(1, min(10, self._level(family))))
        if new is None:
            return None
        s.update(library.finish(self.main, new, self.th),
                 why=s['why'] + f" With {library.KEYS[tid]['name'].lower()} in it: no other day is free that isn't next to a hard one.")
        self.plan.levels[family] = min(10, self.plan.levels.get(family, self.plan.start_level) + 1)
        return fits[0]

    def _key_count(self):
        hours = self.target['hours']
        k = min(1 if hours <= 4 else 2 if hours <= 8 else 3, self.plan.max_key) \
            - sum(1 for f in self.fixed if f.get('key') and f.get('priority') != 'A') - sum(1 for g in self.skipped if g['key'] and g['sport'] == self.main)
        if self.w['recovery'] or any(f['template'] == 'race' for f in self.fixed):
            k = min(k, 1)
        if 'durability' in self.xs and self.long_day is not None:
            k -= 1
        return min(k, int(self.hours_left / KEY_MIN_H.get(self.main, 0.8)))   # keys must fit the hours left

    def _pick_zones(self, k):
        picks: list[Any] = []
        while len(picks) < k:
            cands = [z for z in ('z6', 'z5', 'z4', 'z3') if self.allowed(z) and self.zones.get(z, 0) >= MIN_WORK[z]
                     and library.key_template(self.main, z, self.prof['discipline'])]
            if not cands:
                break
            z = max(cands, key=lambda z: (self.zones[z] / MIN_WORK[z], demand.ZONES.index(z)))
            tid = library.key_template(self.main, z, self.prof['discipline'])
            take = min(self.zones[z], library.KEYS[tid]['work_max'] * (RACE_WEEK_WORK if self.race_week else 1))
            picks.append((z, tid, take))
            self.zones[z] -= take
        return picks

    def _level(self, family):
        """The level this week's session of a family is at, unclamped: two lower in a recovery week."""
        return self.plan.levels.get(family, self.plan.start_level) - (2 if self.w['recovery'] else 0)

    def build_keys(self, picks, on):
        """[(day index, session, why, family)]: the key sessions, shortened to fit their days. They are placed last, so
        that hours left over can lengthen them."""
        out = []
        for (z, tid, take), i in zip(picks, on):
            if z == 'test':
                out.append((i, library.test_session(self.main),
                            'Benchmark at the start of Build: sets the zones the next weeks use.', 'test'))
                continue
            t, level, cap = library.KEYS[tid], self._level(library.KEYS[tid]['family']), self.days[i]['cap']
            s = library.key_session(tid, take, level)
            while _work(s) > take * 1.25 and level > 1:   # a high level's one long rep, in a week with less to do
                level -= 1
                s = library.key_session(tid, take, level)
            while cap is not None and library.minutes(s['steps']) > cap * 60 and take > t['work_min']:
                take = max(t['work_min'], take * 0.8)   # less work to fit the day
                s = library.key_session(tid, take, level)
            while cap is not None and library.minutes(s['steps']) > cap * 60 and level > 1:
                level -= 1   # a high level's long intervals don't fit a short day: the same work in shorter ones does
                s = library.key_session(tid, take, level)
            if cap is not None and library.minutes(s['steps']) > cap * 60:
                self.note('key_dropped', 'info', f"{s['name']} doesn't fit the {cap:g} h on {periodise.DAYS[i]}: left out.")
                continue
            why = f"{round(take)} min of {z.upper()} ({demand.ZONE_NAMES[z]}) this week; level {max(1, min(10, level))}."
            s['_level'] = level
            out.append((i, s, why, t['family']))
        self.hard.update(i for i, *_ in out)
        self.hours_left -= sum(library.minutes(s['steps']) / 60 for _, s, _, _ in out)
        return out

    def place_keys(self, keys):
        """What is left lengthens the key sessions (endurance before the intervals), up to the day's cap."""
        most = min(library.LONG_EASY.get(self.main, 2.0), RACE_WEEK_MOST_H if self.race_week else 99)
        share = max(1, sum(1 for x in keys if x[3] != 'test'))
        for i, s, why, family in keys:
            now = library.minutes(s['steps']) / 60   # already counted
            if family != 'test' and s.get('template') in library.KEYS and self.hours_left > 0.15:
                cap = self.days[i]['cap'] if self.days[i]['cap'] is not None else most
                to = min(cap, now + self.hours_left / share, most)
                if to * 60 >= library.minutes(s['steps']) + 10:
                    s = library.key_session(s['template'], _work(s), max(1, min(10, s.get('_level', self._level(family)))),
                                            pad_to_h=to)
            s = {k: v for k, v in s.items() if k != '_level'}
            f = self.put(self.days[i], library.finish(self.main, s, self.th), why)
            self.hours_left -= f['hours'] - now
            if family != 'test' and not self.w['recovery']:
                self.plan.levels[family] = min(10, self.plan.levels.get(family, self.plan.start_level) + 1)

    # ---------------------------------------------------------------- 4. easy sessions
    def place_easy(self, days):
        """Easy sessions fill the rest: a recovery session after a hard day first, then endurance."""
        main, short = self.main, library.SHORT.get(self.main, 0.5)
        z1_left = self.zones.get('z1', 0) / 60
        rec = next((d for d in days if d['i'] - 1 in self.hard or (d['i'] == 0 and self.prev_hard)), None)
        if rec and z1_left >= 0.4 and self.hours_left >= short:
            h = library.within(round(min(max(short, z1_left), 1.0) * 4) / 4, rec['cap'])
            f = self.put(rec, library.finish(main, library.easy(main, h, 'z1'), self.th), 'Recovery the day after a hard session.')
            self.hours_left -= f['hours']
            days = [d for d in days if d is not rec]
        if not days or self.hours_left < short:
            return
        n = max(1, min(len(days), int(self.hours_left // short), round(self.hours_left / TYPICAL_EASY_H.get(main, 1.0))))
        # the days with the most room first, then the earliest
        chosen = sorted(sorted(days, key=lambda d: (-(d['cap'] if d['cap'] is not None else 99), d['i']))[:n],
                        key=lambda d: d['i'])
        most = library.LONG_EASY.get(main, 2.0)
        if self.race_week:
            most = min(most, RACE_WEEK_MOST_H)
        if self.long_hours:   # an easy session is never longer than the week's long one
            most = min(most, self.long_hours)
        amounts = _water_fill(self.hours_left, [min(d['cap'], most) if d['cap'] is not None else most for d in chosen])
        for d, h in zip(chosen, amounts):
            if h < short - 1e-9:
                continue
            s, why = library.easy(main, h), "Endurance: the week's remaining hours."
            if main == 'run' and self.prof['discipline'] in STRIDES and self.w['phase'] != 'Base' and self.allowed('z6') \
                    and not any(p.get('template') == 'run_easy_strides' for p in self.placed):
                s, why = library.with_strides(s), 'Easy run with strides: speed without fatigue.'
            self.hours_left -= self.put(d, library.finish(main, s, self.th), why)['hours']

    # ---------------------------------------------------------------- 5. other sports
    def place_other(self, sport, t):
        """Easy, on a free day or as a second session on an easy day. The minimum running dose (ADR 0031) is its number
        of short runs, spread out: never on a hard day, and not on the day next to another if the week allows it."""
        n = t.get('sessions')
        size = t['hours'] / n if n else 1.0
        own = [f for f in self.fixed if f.get('pinned') and f['sport'] == sport and f['template'] != 'race']   # they count
        gone = [g for g in self.skipped if g['sport'] == sport]
        mine: list[Any] = [self.index(f) for f in own]
        h_left = size * max(0, n - len(own) - len(gone)) if n else t['hours'] - sum(f['hours'] for f in own + gone)
        why = (f'Minimum running dose: short and easy (heart rate in Z2). Impact keeps bones strong, which '
               f'{self.main} does not (ADR 0031).' if t.get('minimum') else
               f"Easy, in place of the {self.main}: {t['stand_in']} allows only {sport}." if t.get('stand_in') else
               f'Cross-training: easy {sport}.')
        for spread in ((True, False) if n else (False,)):
            for d in sorted(self.days, key=lambda d: (d['i'] in self.used, d['i'] in self.hard, d['i'])):
                if h_left < 0.25 or not allows(d, sport) or d['i'] in self.hard or d['i'] in mine:
                    continue
                if spread and any(abs(d['i'] - j) == 1 for j in mine):
                    continue
                slots = self.used.get(d['i'], [])
                if len(slots) >= d['slots'] or (slots and d['slots'] < 2):
                    continue
                room = (d['cap'] if d['cap'] is not None else 99) - sum(p['hours'] for p in self.placed if p['date'] == d['date'])
                h = round(min(h_left, size) * (60 if n else 4)) / (60 if n else 4)   # minimum runs: whole minutes
                h = library.within(h, room, 1 if n else 5)
                if h < 0.25:
                    continue
                self.put(d, library.finish(sport, library.easy(sport, h, step=1 if n else 5), self.th), why,
                         slot=_slot(self.placed, d['date']))
                mine.append(d['i'])
                h_left -= h
        if h_left >= 0.25:
            self.note('unplaced', 'info', f'{h_left:.1f} h of {sport} not placed: no free day or second session left.')


def strength_week(w, days, placed, cfg, events, event_start, note, skipped=()):
    """The week's strength sessions (ADR 0035): after the key session on its day (hard days hard) or on an easy day;
    never the day before a key or long session, nor two days running, nor in the last days before the goal event,
    nor on a race or openers day. Each day's limits pick the exercises (bodyweight only, no strength, what equipment
    is there). skipped: what the athlete took out of the week, which
    keeps its place."""
    t = w['sports']['strength']
    own = [(p['date'] - days[0]['date']).days for p in placed if p.get('pinned') and _is_strength(p)] \
        + [(g['date'] - days[0]['date']).days for g in skipped if g['strength']]
    want = t['sessions'] - len(own)   # the ones you pinned, or took out, count
    last_week = cfg.get('_last')
    if own:
        cfg['_last'] = max(cfg.get('_last') or days[0]['date'], days[max(own)]['date'])
    most = (w.get('set') or {}).get('hours')
    if most is not None:   # the athlete set the week's hours: strength fits in them too
        room, one = most - sum(p['hours'] for p in placed if p['template'] != 'race'), t['hours'] / t['sessions']
        want = min(want, int((room + 0.25) / one)) if one else want
    if want <= 0:
        return []
    hard = {(p['date'] - days[0]['date']).days for p in placed if p.get('key') or p.get('family') == 'long'} \
        | {(g['date'] - days[0]['date']).days for g in skipped if g['key'] or g['long']}
    keyday = {(p['date'] - days[0]['date']).days for p in placed if p.get('key') and p.get('family') != 'long'}
    busy = {(p['date'] - days[0]['date']).days for p in placed if p.get('template') == 'race' or p.get('family') == 'opener'}
    last = strength_mod.last_day(event_start)
    cands = []
    for d in days:
        i = d['i']
        if not allows(d, 'other') or i in busy or d['date'] > last or i + 1 in hard:
            continue
        if any(abs(i - j) < 2 for j in own) or last_week and (d['date'] - last_week).days < 2:   # last week's Sunday
            continue
        on = [p for p in placed if p['date'] == d['date']]
        n_on = len(on) or int(any(g['date'] == d['date'] for g in skipped))
        if n_on >= d['slots'] or (n_on and d['slots'] < 2):
            continue
        lim, _ = periodise.limits_on(d['date'], events)
        s = strength_mod.session(cfg['profile'], t['stage'], t['stage_week'], w['recovery'],
                                 lim.get('equipment') or cfg['equipment'], lim.get('strength'), cfg.get('maxes'), d['date'])
        if s is None:
            continue
        room = (d['cap'] if d['cap'] is not None else 99) - sum(p['hours'] for p in on)
        if room + 1e-9 < s['hours']:
            continue
        rank = 0 if i in keyday else 1 if not n_on else 2   # after a key session, then a free day, then a second session
        cands.append((rank, i, d, s, _slot(placed, d['date'])))
    best = None
    for n in range(want, 0, -1):
        for combo in combinations(sorted(cands, key=lambda c: c[1]), n):
            if any(b[1] - a[1] < 2 for a, b in zip(combo, combo[1:])):
                continue
            score = (-sum(c[0] for c in combo), min([b[1] - a[1] for a, b in zip(combo, combo[1:])] or [7]))
            if best is None or score > best[0]:
                best = (score, combo)
        if best:
            break
    chosen = best[1] if best else ()
    if len(chosen) < want:
        note(w['week'], 'strength', 'info', f"{want - len(chosen)} strength session(s) left out: no day free "
                                            'that isn\'t the day before a hard session, next to another strength '
                                            'day, or in the last days before the event.')
    why = strength_mod.STAGE_WHY[t['stage']] + (' Recovery week: half the sets, the same load.' if w['recovery'] else '')
    out = []
    if chosen:
        cfg['_last'] = max([chosen[-1][2]['date']] + [days[j]['date'] for j in own])
    for rank, _i, d, s, slot in chosen:
        lim, names = periodise.limits_on(d['date'], events)
        extra = f" {', '.join(names)}: bodyweight only." if lim.get('strength') == 'bodyweight' else ''
        out.append(dict(s, date=d['date'], slot=slot, pinned=0,
                        why=(('After the key session: hard days hard. ' if rank == 0 else '') + why + extra)))
    return out


def _take(zones, used):
    for z, m in used.items():
        if z in zones:
            zones[z] = max(0, zones[z] - m)


def _work(s):
    """Minutes of work in a key session (its repeats' work steps)."""
    for step in s['steps']:
        if step[0] == 'repeat':
            inner = step[2][0]
            if inner[0] == 'repeat':
                return step[1] * inner[1] * inner[2][0][0]
            return step[1] * inner[0]
    return 0


def _key_days(days, k, hard, prev_hard, free):
    """Up to k day indexes for key sessions: free, never next to another hard day (or each other), preferring Tue and
    Thu. Fewer if k don't fit."""
    cands = [d['i'] for d in days if free(d) and d['i'] not in hard
             and (d['cap'] is None or d['cap'] >= 1.0)
             and d['i'] - 1 not in hard and d['i'] + 1 not in hard and not (d['i'] == 0 and prev_hard)]
    for n in range(k, 0, -1):
        best = None
        for combo in combinations(cands, n):
            if any(b - a == 1 for a, b in zip(combo, combo[1:])):
                continue
            gap = min([b - a for a, b in zip(combo, combo[1:])] or [7])
            score = (min(gap, 2), -sum(PREFERRED_KEY_DAYS.index(i) for i in combo))   # a day between is enough
            if best is None or score > best[0]:
                best = (score, combo)
        if best:
            return list(best[1])
    return []


def _water_fill(total, caps):
    """Split total hours as evenly as the caps allow: [hours per cap]."""
    out = [0.0] * len(caps)
    left, open_ = total, list(range(len(caps)))
    while left > 1e-6 and open_:
        share = left / len(open_)
        nxt = []
        for i in open_:
            give = min(share, caps[i] - out[i])
            out[i] += give
            left -= give
            if caps[i] - out[i] > 1e-6:
                nxt.append(i)
        if len(nxt) == len(open_):
            break
        open_ = nxt
    return [library.within(round(x * 4) / 4, cap) for x, cap in zip(out, caps)]
