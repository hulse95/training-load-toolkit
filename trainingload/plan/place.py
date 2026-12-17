"""Pure: weekly targets -> sessions on days (ADR 0025).

For each week and the event's sport: the long session first (on the long day), then the key sessions (the zones
with the most minutes left, at most max_key_sessions, never on consecutive hard days), then easy sessions filling the
hours on the days left; other sports' easy sessions go on free days or as a second session on an easy day. Races,
pinned sessions and limits are fixed first. Everything placed is a dict(date, slot, sport, session...) with a `why`.

Rules (reports/Adaptive training plan design.md, "The algorithm"): no hard sessions on consecutive days (practice);
at most 2-3 intensity sessions a week, 1 when time is short (Runna's experience); key sessions scaled, not swapped;
the day before a race is short with openers; nothing after the goal race. Strength (ADR 0035) goes after a key
session on its day or on an easy day, never the day before a key or long session, never on consecutive days, and not
in the last days before the goal event.
"""
from datetime import date, timedelta
from itertools import combinations
from typing import Any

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


def plan_weeks(targets, prof, event, events, availability, th, approach, max_key, long_day, pinned=(), state=None,
               strength=None):
    """All weeks: (sessions [dict(date, slot, week, phase, sport, ...session)], decisions). strength: dict(profile,
    equipment, maxes) for the targets' strength sessions (ADR 0035)."""
    main = prof['sport']
    xs = extras(targets['weeks'], prof['discipline'], main)
    levels: dict[Any, Any] = {}
    start_level = START_LEVEL.get(approach, 3)
    event_start = date.fromisoformat(event['start'])
    event_end = date.fromisoformat(event.get('end') or event['start'])
    out, decisions, prev_hard = [], [], False
    note = lambda wk, rule, sev, msg: decisions.append(dict(week=wk, rule=rule, severity=sev, message=msg))
    fixed_all = fixed_sessions(event, prof, events, pinned, th, targets['weeks'][0]['start'], event_end)
    for w in targets['weeks']:
        monday = date.fromisoformat(w['start'])
        lim, _ = periodise.limits_in(monday, events)
        days = week_days(monday, availability, lim, event_end)
        fixed = [f for f in fixed_all if monday <= f['date'] <= monday + timedelta(days=6)]
        placed, prev_hard = week(w, days, fixed, main, prof, th, levels, start_level, max_key, long_day, lim,
                                 xs.get(w['week'], []), prev_hard, event_start, note)
        if strength and w['sports'].get('strength'):
            placed += strength_week(w, days, placed, strength, events, event_start, note)
        for s in placed:
            s.update(week=w['week'], phase=w['phase'])
        out += placed
    return out, decisions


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


def _is_long(p):
    """Whether a pinned row is the week's long session (by its template, or its name if written by hand)."""
    return '_long' in p['template'] or (p['template'] == 'pinned' and p['name'].lower().startswith('long'))


def _is_strength(p):
    return strength_mod.is_strength(p) or p['template'].startswith('strength') or (
        p['sport'] == 'other' and p['name'].lower().startswith('strength'))


def week_days(monday, availability, lim, event_end):
    """[dict(date, i, cap, sport, slots)] for the week; cap 0 = no training (a day off, or after the goal event)."""
    out = []
    for i in range(7):
        d = monday + timedelta(days=i)
        a = availability.get(str(d)) or availability.get(periodise.DAYS[i]) or {}
        cap = a.get('max_h')
        if lim.get('max_h') is not None:
            cap = lim['max_h'] if cap is None else min(cap, lim['max_h'])
        if d > event_end:
            cap = 0.0
        out.append(dict(date=d, i=i, cap=cap, sport=a.get('sport', 'any'), slots=a.get('slots', 2)))
    return out


def allows(day, sport):
    return day['cap'] != 0 and day['sport'] in ('any', sport)


def week(w, days, fixed, main, prof, th, levels, start_level, max_key, long_day, lim, xs, prev_hard, event_start,
         note):
    """One week's sessions. Returns (placed, whether Sunday was hard)."""
    wk = w['week']
    tgt = w['sports'].get(main, dict(hours=0, long_h=0, zones={}))
    hours_left = tgt['hours']
    zones = dict(tgt['zones'])
    top = min([c for c in (lim.get('cap_all'), lim.get('cap_' + main)) if c] or ['z6'])
    allowed = lambda z: demand.ZONES.index(z) <= demand.ZONES.index(top)
    placed: list[Any] = []
    hard: set[Any] = set()
    used: dict[Any, Any] = {}   # {day index: [slots]}
    is_race_week = any(f['template'] == 'race' for f in fixed)

    def put(day, s, why, slot=1):
        s = dict(s, date=day['date'], slot=slot, why=why)
        s.setdefault('pinned', 0)
        placed.append(s)
        used.setdefault(day['i'], []).append(slot)
        return s

    for f in fixed:   # races and pinned sessions
        i = (f['date'] - days[0]['date']).days
        placed.append(f)
        used.setdefault(i, []).append(f['slot'])
        if f.get('key'):
            hard.add(i)
        if f['sport'] == main and f.get('priority') != 'A':   # a B or C race counts towards its week; the goal doesn't
            hours_left -= f['hours']
            if f.get('pinned'):
                _take(zones, f['zones'])
    race_days = sorted(i for i in used if any(p['template'] == 'race' and (p['date'] - days[0]['date']).days == i for p in placed))
    if race_days:
        first_race = race_days[0]
        before = days[first_race - 1] if first_race > 0 else None
        if before and allows(before, main) and before['i'] not in used and allowed('z5'):
            put(before, library.finish(main, library.opener(main), th), 'The day before a race: short, with openers.')
            hours_left -= placed[-1]['hours']
    free = lambda d: allows(d, main) and d['i'] not in used and d['date'] < event_start

    # 1. the long session
    long_h = tgt.get('long_h') or 0
    long_i, long_hours = None, None
    own_long = next((f for f in fixed if f.get('pinned') and f['sport'] == main and _is_long(f)), None)
    if own_long:   # you pinned the week's long session: no second one
        long_h, long_hours = 0, own_long['hours']
        hard.add((own_long['date'] - days[0]['date']).days)
    if any(f['template'] == 'race' and f['family'] == 'race' and f.get('priority') == 'B' for f in fixed):
        long_h = 0   # a B race week: the race is the week's long session
    if long_h >= library.SHORT.get(main, 0.5):
        cands = [d for d in days if free(d) and d['i'] not in hard]
        pref = next((d for d in cands if periodise.DAYS[d['i']] == long_day and (d['cap'] is None or d['cap'] >= min(long_h, 1.5))), None)
        day = pref or max(cands, key=lambda d: (d['cap'] is None, d['cap'] or 0, d['i']), default=None)
        if day:
            if day['cap'] is not None and day['cap'] < long_h:
                note(wk, 'long_cap', 'info', f"The long session fits {day['cap']:g} h on {periodise.DAYS[day['i']]}.")
                long_h = day['cap']
            variant, qmin, why = None, 0, f"Long session, building towards the {prof['long_target_h']:g} h the event calls for."
            if 'overnight' in xs:
                variant, why = 'overnight', 'Rehearses riding through the night, as the event will need.'
            elif 'kit' in xs:
                variant, why = 'kit', 'The last big week: ride with everything you will race with.'
            elif 'durability' in xs and allowed('z4'):
                variant, why = 'durability', ('Durability benchmark: the best 20 min late in a long ride, against '
                                              'your fresh FTP. Note the power; under 5-10% lower is a good sign.')
            elif w['phase'] in ('Build', 'Specific') and not w['recovery'] and allowed('z3'):
                if prof['discipline'] in LONG_TEMPO and main == 'bike':
                    variant, qmin = 'tempo', min(zones.get('z3', 0) * 0.5, 40)
                elif prof['discipline'] in LONG_MP and main == 'run':
                    variant, qmin = 'mp', min(zones.get('z3', 0) * 0.6, 45)
            s = library.finish(main, library.long_session(main, long_h, variant, qmin), th)
            put(day, s, why)
            long_i, long_hours = day['i'], s['hours']
            hard.add(day['i'])
            hours_left -= s['hours']
            _take(zones, s['zones'])
            if 'b2b' in xs:
                nxt = days[day['i'] + 1] if day['i'] < 6 else None
                if nxt and free(nxt):
                    h2 = round(min(long_h * 0.6, nxt['cap'] if nxt['cap'] is not None else 99), 2)
                    if h2 >= library.SHORT.get(main, 0.5):
                        s2 = library.finish(main, library.long_session(main, h2, 'b2b'), th)
                        put(nxt, s2, 'Back-to-back: the second long day trains riding on tired legs, as in a multi-day event.')
                        hard.add(nxt['i'])
                        hours_left -= s2['hours']
                        _take(zones, s2['zones'])

    # 2. key sessions
    k = 1 if tgt['hours'] <= 4 else 2 if tgt['hours'] <= 8 else 3
    k = min(k, max_key) - sum(1 for f in fixed if f.get('key'))
    if w['recovery']:
        k = min(k, 1)
    if is_race_week:
        k = min(k, 1)
    if 'durability' in xs and long_i is not None:
        k -= 1
    k = min(k, int(hours_left / KEY_MIN_H.get(main, 0.8)))   # keys must fit the hours left
    picks: list[Any] = []
    while len(picks) < k:
        cands = [z for z in ('z6', 'z5', 'z4', 'z3') if allowed(z) and zones.get(z, 0) >= MIN_WORK[z]
                 and library.key_template(main, z, prof['discipline'])]
        if not cands:
            break
        z = max(cands, key=lambda z: (zones[z] / MIN_WORK[z], demand.ZONES.index(z)))
        tid = library.key_template(main, z, prof['discipline'])
        t = library.KEYS[tid]
        take = min(zones[z], t['work_max'])
        picks.append((z, tid, take))
        zones[z] -= take
    if 'test' in xs and allowed('z5') and picks:
        picks[0] = ('test', None, 0)
    days_for_keys = _key_days(days, len(picks), hard, prev_hard, free)
    if len(days_for_keys) < len(picks):
        dropped = picks[len(days_for_keys):]
        picks = picks[:len(days_for_keys)]
        note(wk, 'key_dropped', 'info', f"{len(dropped)} key session(s) left out: no day free that isn't next to "
                                        'another hard day.')
    easy_days = [d for d in days if free(d) and d['i'] not in days_for_keys and d['i'] != long_i]
    sessions = []
    for (z, tid, take), i in zip(picks, days_for_keys):
        if z == 'test':
            s, why = library.test_session(main), 'Benchmark at the start of Build: sets the zones the next weeks use.'
            fam = 'test'
        else:
            fam = library.KEYS[tid]['family']
            lvl = levels.get(fam, start_level) - (2 if w['recovery'] else 0)
            s = library.key_session(tid, take, lvl)
            cap = days[i]['cap']
            while cap is not None and library.minutes(s['steps']) > cap * 60 and take > library.KEYS[tid]['work_min']:
                take = max(library.KEYS[tid]['work_min'], take * 0.8)   # less work to fit the day
                s = library.key_session(tid, take, lvl)
            if cap is not None and library.minutes(s['steps']) > cap * 60:
                note(wk, 'key_dropped', 'info', f"{s['name']} doesn't fit the {cap:g} h on {periodise.DAYS[i]}: left out.")
                continue
            why = f"{round(take)} min of {z.upper()} ({demand.ZONE_NAMES[z]}) this week; level {max(1, min(10, lvl))}."
        sessions.append((i, s, why, fam))
    for i, *_ in sessions:
        hard.add(i)
    hours_left -= sum(library.minutes(s['steps']) / 60 for _, s, _, _ in sessions)

    # 3. easy sessions fill the rest: a recovery session after a hard day first, then endurance
    short = library.SHORT.get(main, 0.5)
    z1_left = zones.get('z1', 0) / 60
    rec = next((d for d in easy_days if (d['i'] - 1 in hard or (d['i'] == 0 and prev_hard))), None)
    if rec and z1_left >= 0.4 and hours_left >= short:
        h_rec = library.within(round(min(max(short, z1_left), 1.0) * 4) / 4, rec['cap'])
        f = put(rec, library.finish(main, library.easy(main, h_rec, 'z1'), th), 'Recovery the day after a hard session.')
        hours_left -= f['hours']
        easy_days = [d for d in easy_days if d is not rec]
    if easy_days and hours_left >= short:
        n = max(1, min(len(easy_days), int(hours_left // short), round(hours_left / TYPICAL_EASY_H.get(main, 1.0))))
        # the days with the most room first, then the earliest
        chosen = sorted(sorted(easy_days, key=lambda d: (-(d['cap'] if d['cap'] is not None else 99), d['i']))[:n],
                        key=lambda d: d['i'])
        most = library.LONG_EASY.get(main, 2.0)
        if long_hours:   # an easy session is never longer than the week's long one
            most = min(most, long_hours)
        amounts = _water_fill(hours_left, [min(d['cap'], most) if d['cap'] is not None else most for d in chosen])
        for d, h in zip(chosen, amounts):
            if h < short - 1e-9:
                continue
            s = library.easy(main, h)
            why = "Endurance: the week's remaining hours."
            if main == 'run' and prof['discipline'] in STRIDES and w['phase'] != 'Base' and allowed('z6') \
                    and not any(p.get('template') == 'run_easy_strides' for p in placed):
                s = library.with_strides(s)
                why = 'Easy run with strides: speed without fatigue.'
            f = put(d, library.finish(main, s, th), why)
            hours_left -= f['hours']
    # 4. what is left lengthens the key sessions (endurance before the intervals), up to the day's cap
    for i, s, why, fam in sessions:
        now = library.minutes(s['steps']) / 60   # already counted
        if fam != 'test' and s.get('template') in library.KEYS and hours_left > 0.15:
            cap = days[i]['cap'] if days[i]['cap'] is not None else library.LONG_EASY.get(main, 2.0)
            to = min(cap, now + hours_left / max(1, sum(1 for x in sessions if x[3] != 'test')), library.LONG_EASY.get(main, 2.0))
            if to * 60 >= library.minutes(s['steps']) + 10:
                lvl = max(1, min(10, levels.get(fam, start_level) - (2 if w['recovery'] else 0)))
                s = library.key_session(s['template'], _work(s), lvl, pad_to_h=to)
        f = put(days[i], library.finish(main, s, th), why)
        hours_left -= f['hours'] - now
        if fam != 'test' and not w['recovery']:
            levels[fam] = min(10, levels.get(fam, start_level) + 1)
    if hours_left >= max(0.5, short):   # less than a session's worth is rounding, not a shortfall
        note(wk, 'unplaced', 'warn', f'{hours_left:.1f} h of {main} could not be placed: not enough days free '
                                     '(availability.csv) after the long and key sessions.')

    # 4. other sports: easy, on a free day or as a second session on an easy day. The minimum running dose (ADR
    # 0031) is its number of short runs, spread out: never on a hard day, and not on the day next to another if
    # the week allows it
    for sport, t in w['sports'].items():
        if sport in (main, 'strength') or t['hours'] < 0.25:
            continue
        h_left, n = t['hours'], t.get('sessions')
        size = t['hours'] / n if n else 1.0
        own = [f for f in fixed if f.get('pinned') and f['sport'] == sport and f['template'] != 'race']   # they count
        mine: list[Any] = [(f['date'] - days[0]['date']).days for f in own]
        h_left = size * max(0, n - len(own)) if n else h_left - sum(f['hours'] for f in own)
        for spread in ((True, False) if n else (False,)):
            for d in sorted(days, key=lambda d: (d['i'] in used, d['i'] in hard, d['i'])):
                if h_left < 0.25 or not allows(d, sport) or d['i'] in hard or d['i'] in mine:
                    continue
                if spread and any(abs(d['i'] - j) == 1 for j in mine):
                    continue
                slots = used.get(d['i'], [])
                if len(slots) >= d['slots'] or (slots and d['slots'] < 2):
                    continue
                room = (d['cap'] if d['cap'] is not None else 99) - sum(p['hours'] for p in placed if p['date'] == d['date'])
                h = round(min(h_left, size) * (60 if n else 4)) / (60 if n else 4)   # minimum runs: whole minutes
                h = library.within(h, room, 1 if n else 5)
                if h < 0.25:
                    continue
                why = (f'Minimum running dose: short and easy (heart rate in Z2). Impact keeps bones strong, which '
                       f'{main} does not (ADR 0031).' if t.get('minimum') else f'Cross-training: easy {sport}.')
                put(d, library.finish(sport, library.easy(sport, h, step=1 if n else 5), th), why, slot=_slot(placed, d['date']))
                mine.append(d['i'])
                h_left -= h
        if h_left >= 0.25:
            note(wk, 'unplaced', 'info', f'{h_left:.1f} h of {sport} not placed: no free day or second session left.')
    return placed, 6 in hard


def strength_week(w, days, placed, cfg, events, event_start, note):
    """The week's strength sessions (ADR 0035): after the key session on its day (hard days hard) or on an easy day;
    never the day before a key or long session, nor two days running, nor in the last days before the goal event,
    nor on a race or openers day. Each day's limits pick the exercises (bodyweight only, no strength, what equipment
    is there)."""
    t = w['sports']['strength']
    own = [(p['date'] - days[0]['date']).days for p in placed if p.get('pinned') and _is_strength(p)]
    want = t['sessions'] - len(own)   # the ones you pinned count
    last_week = cfg.get('_last')
    if own:
        cfg['_last'] = max(cfg.get('_last') or days[0]['date'], days[max(own)]['date'])
    if want <= 0:
        return []
    hard = {(p['date'] - days[0]['date']).days for p in placed if p.get('key') or p.get('family') == 'long'}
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
        if len(on) >= d['slots'] or (on and d['slots'] < 2):
            continue
        lim, _ = periodise.limits_on(d['date'], events)
        s = strength_mod.session(cfg['profile'], t['stage'], t['stage_week'], w['recovery'],
                                 lim.get('equipment') or cfg['equipment'], lim.get('strength'), cfg.get('maxes'), d['date'])
        if s is None:
            continue
        room = (d['cap'] if d['cap'] is not None else 99) - sum(p['hours'] for p in on)
        if room + 1e-9 < s['hours']:
            continue
        rank = 0 if i in keyday else 1 if not on else 2   # after a key session, then a free day, then a second session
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
