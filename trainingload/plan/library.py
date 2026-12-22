"""Pure: the session library (ADR 0025). What a workout looks like, how it is scaled to a target time in zone, its
planned TSS computed from its structure, and how it reads in the athlete's own units.

A session is a list of steps. A step is (minutes, target, label): target is a zone ('z2') or a fraction range of
the sport's anchor, (lo, hi) of FTP for cycling and of threshold speed for running. A repeat is
('repeat', reps, [steps]). Templates are scaled, not swapped: the selector asks for a number of minutes in the
session's main zone, and the template picks an interval length from its ladder (by level, 1-10) and a number of
repeats within its bounds.

Contents are coaching practice (Seiler; Coggan; Daniels; TrainerRoad's and Runna's published structures), not
evidence-graded prescriptions: the research found no basis for one interval format over another at equal time in
zone. Accumulated work per session follows common practice: VO2max about 12-30 min, threshold 16-60, tempo 20-90.
"""
from typing import Any
from trainingload.domain import load
from trainingload.plan import demand

ANCHOR = {'bike': 'power', 'run': 'speed'}          # zone bounds per sport (demand.BOUNDS); other sports: by zone
# a typical effort in each zone, as a fraction of the anchor (for TSS: IF; running IF = speed / threshold speed)
ZONE_FRACTION = {'power': demand.ZONE_IF, 'speed': demand.ZONE_IF_RUN}
WARM, COOL = 15, 10
NOUN = {'bike': 'ride', 'run': 'run', 'swim': 'swim', 'other': 'session', 'multi': 'session'}

# key-session templates: sport, family, the zone the work counts in, work target (a zone or a fraction range),
# interval ladder by level (minutes), rest (minutes) or rest_frac (a fraction of the interval), bounds on accumulated work (min),
# repeats bounds, and a name
KEYS: dict[str, dict[str, Any]] = {
    'bike_tempo':      dict(sport='bike', family='tempo', zone='z3', work=(0.80, 0.86), ladder=[15, 15, 20, 20, 25, 30, 30, 40, 45, 60],
                            rest=5, work_min=20, work_max=90, reps=(1, 4), name='Tempo'),
    'bike_sweet_spot': dict(sport='bike', family='sweet_spot', zone='z3', work=(0.87, 0.92), ladder=[10, 12, 12, 15, 15, 20, 20, 25, 30, 40],
                            rest=5, work_min=20, work_max=75, reps=(1, 5), name='Sweet spot'),
    'bike_threshold':  dict(sport='bike', family='threshold', zone='z4', work=(0.95, 1.02), ladder=[6, 8, 8, 10, 10, 12, 15, 15, 20, 20],
                            rest_frac=0.5, work_min=16, work_max=60, reps=(2, 6), name='Threshold'),
    'bike_vo2':        dict(sport='bike', family='vo2', zone='z5', work=(1.06, 1.15), ladder=[2, 3, 3, 3, 4, 4, 5, 5, 6, 6],
                            rest_frac=1.0, work_min=10, work_max=30, reps=(3, 8), name='VO2max'),
    'bike_30_15':      dict(sport='bike', family='anaerobic', zone='z6', work=(1.20, 1.35), ladder=None,
                            rest=None, work_min=4, work_max=12, reps=(1, 3), name='30/15s'),
    'run_tempo':       dict(sport='run', family='tempo', zone='z3', work='z3', ladder=[15, 15, 20, 20, 25, 25, 30, 30, 35, 40],
                            rest=3, work_min=15, work_max=50, reps=(1, 3), name='Tempo run'),
    'run_marathon_pace': dict(sport='run', family='marathon_pace', zone='z3', work=(0.89, 0.93), ladder=[10, 12, 15, 15, 20, 20, 25, 30, 30, 40],
                            rest=3, work_min=20, work_max=60, reps=(1, 4), name='Marathon pace'),
    'run_threshold':   dict(sport='run', family='threshold', zone='z4', work=(0.97, 1.01), ladder=[5, 6, 6, 8, 8, 10, 10, 12, 15, 15],
                            rest_frac=0.25, work_min=15, work_max=40, reps=(2, 6), name='Threshold'),
    'run_vo2':         dict(sport='run', family='vo2', zone='z5', work=(1.03, 1.08), ladder=[2, 3, 3, 3, 4, 4, 4, 5, 5, 5],
                            rest_frac=0.8, work_min=10, work_max=24, reps=(3, 8), name='Intervals'),
    'run_hills':       dict(sport='run', family='hills', zone='z5', work='z5', ladder=[1, 1, 1.5, 1.5, 2, 2, 2.5, 2.5, 3, 3],
                            rest=1.5, work_min=8, work_max=20, reps=(6, 12), name='Hill repeats'),
}
# which key template serves a zone, by discipline (first match wins), per sport
KEY_FOR: dict[str, dict[str, Any]] = {
    'bike': {'z6': ['bike_30_15'], 'z5': ['bike_vo2'], 'z4': ['bike_threshold'],
             'z3': {'crit': 'bike_tempo', 'mtb_xc': 'bike_tempo', 'default': 'bike_sweet_spot'}},
    'run': {'z6': [], 'z5': {'trail': 'run_hills', 'ultra_run': 'run_hills', 'default': 'run_vo2'}, 'z4': ['run_threshold'],
            'z3': {'marathon': 'run_marathon_pace', 'half': 'run_marathon_pace', 'default': 'run_tempo'}},
}
SHORT = {'bike': 0.75, 'run': 0.5}                   # the shortest easy session worth doing, hours
LONG_EASY = {'bike': 3.0, 'run': 1.5}                # the longest easy (non-long) session, hours


def key_template(sport, zone, discipline):
    """The key template for work in `zone`, or None."""
    choice = KEY_FOR.get(sport, {}).get(zone)
    if isinstance(choice, dict):
        return choice.get(discipline, choice['default'])
    return choice[0] if choice else None


def key_session(tid, target_min, level, pad_to_h=None):
    """A key session from template tid with about target_min minutes of work, at level 1-10: dict(template, family,
    name, steps, key=True). pad_to_h: extend the warm-up with endurance to this many hours (a longer slot)."""
    t = KEYS[tid]
    level = max(1, min(10, level))
    work = max(t['work_min'], min(t['work_max'], target_min))
    if tid == 'bike_30_15':   # sets of 13 x 30 s on / 15 s easy, 5 min between sets
        sets = max(t['reps'][0], min(t['reps'][1], round(work / 6.5)))
        main = [('repeat', sets, [('repeat', 13, [(0.5, t['work'], ''), (0.25, 'z1', '')]), (5, 'z1', '')])]
        name = f"{t['name']} {sets}x13"
    else:
        length = t['ladder'][level - 1]
        reps = max(t['reps'][0], min(t['reps'][1], round(work / length)))
        while reps > t['reps'][0] and reps * length > t['work_max']:
            reps -= 1
        rest = t['rest'] if 'rest' in t else max(1, round(length * t['rest_frac'] * 2) / 2)
        main = [('repeat', reps, [(length, t['work'], ''), (rest, 'z1', 'easy')])]
        name = f"{t['name']} {reps}x{length:g} min"
    steps = [(WARM, 'z2', 'warm up')] + main + [(COOL, 'z1', 'cool down')]
    pad = round((pad_to_h or 0) * 60 - minutes(steps))
    if pad >= 10:
        steps[0] = (WARM + pad, 'z2', 'warm up, then endurance')
    return dict(template=tid, family=t['family'], name=name, steps=steps, key=True)


def easy(sport, hours, zone='z2', label=None, step=5):
    """An easy session: endurance (z2) or recovery (z1), rounded to `step` minutes."""
    m = round(hours * 60 / step) * step
    kind = 'Recovery' if zone == 'z1' else 'Endurance' if sport == 'bike' else 'Easy'
    name = label or f"{kind} {NOUN.get(sport, 'session')} {fmt_h(m)}"
    return dict(template=f'{sport}_{"recovery" if zone == "z1" else "endurance"}', family='recovery' if zone == 'z1' else 'endurance',
                name=name, steps=[(m, zone, '')], key=False)


def long_session(sport, hours, variant=None, quality_min=0, step=5):
    """The long session; variant: None (steady), 'tempo' (quality_min of tempo blocks in the last third), 'mp'
    (marathon pace, run), 'durability' (20 min hard after the first 70%), 'overnight', 'kit', 'b2b' (day 2 of a
    back-to-back). Rounded to `step` minutes."""
    m = round(hours * 60 / step) * step
    noun = NOUN.get(sport, 'session')
    if variant in ('tempo', 'mp') and quality_min >= 10 and m >= 90:
        block = 20 if quality_min >= 40 else max(10, round(quality_min / 2 / 5) * 5)
        reps = max(1, min(4, round(quality_min / block)))
        target = 'z3' if variant == 'tempo' else (0.89, 0.93)
        work = reps * block + (reps - 1) * 5
        steps = [(m - work - 15, 'z2', ''), ('repeat', reps, [(block, target, ''), (5, 'z2', '')]), (10, 'z2', '')]
        steps = _fit(steps, m)
        what = 'tempo' if variant == 'tempo' else 'at marathon pace'
        return dict(template=f'{sport}_long_{variant}', family='long', key=False, steps=steps,
                    name=f'Long {noun} {fmt_h(m)} with {reps}x{block} min {what} in the last third')
    if variant == 'durability' and m >= 150:
        first = round(m * 0.7 / 5) * 5
        steps = [(first, 'z2', 'steady, fuel as in the race'), (5, 'z1', ''), (20, (0.95, 1.05) if sport == 'bike' else 'z4', 'hard: best 20 min'),
                 (max(10, m - first - 25), 'z1', '')]
        return dict(template=f'{sport}_long_durability', family='test', key=True, steps=steps,
                    name=f'Durability test: long {noun} {fmt_h(m)}, best 20 min after {fmt_h(first)}')
    label = {'overnight': f'Overnight {noun} {fmt_h(m)}: start at dusk; lights, layers, fuelling and sleepiness',
             'kit': f'Long {noun} {fmt_h(m)}: full kit and fuelling rehearsal, set up as on race day',
             'b2b': f'Back-to-back day 2: {NOUN.get(sport, "session")} {fmt_h(m)} on tired legs'}.get(variant,
             f'Long {noun} {fmt_h(m)}')
    return dict(template=f"{sport}_long{'_' + variant if variant in ('overnight', 'kit', 'b2b') else ''}",
                family='long', key=False, steps=[(m, 'z2', '')], name=label)


LONG_WORK_LEAD, LONG_WORK_TAIL = 30, 15             # endurance before and after the work in a long session, minutes
LONG_WORK_MAX = {'z3': 60, 'z4': 30}                 # the most of it: threshold work costs more inside a long ride


def long_with_work(sport, hours, tid, target_min, level, step=5):
    """The long session with a key session's work inside it (ADR 0066): endurance, the intervals of template tid,
    endurance to the end; the same length as without. Less work, or shorter intervals, where it wouldn't fit. None if
    even the least doesn't."""
    m, t, take = round(hours * 60 / step) * step, KEYS[tid], min(target_min, LONG_WORK_MAX[KEYS[tid]['zone']])
    while True:
        main = key_session(tid, take, level)['steps'][1]
        spare = m - minutes([main])
        fits, much = spare >= LONG_WORK_LEAD + LONG_WORK_TAIL, main[1] * main[2][0][0] > take * 1.25
        if fits and (not much or level == 1):
            break
        if level > 1 and (much or take <= t['work_min']):
            level -= 1   # shorter intervals
        elif take > t['work_min']:
            take = max(t['work_min'], take * 0.8)
        else:
            return None
    lead = max(LONG_WORK_LEAD, round(spare * 0.6 / 5) * 5)
    noun, what = NOUN.get(sport, 'session'), t['name'][0].lower() + t['name'][1:]
    return dict(template=f"{sport}_long_{t['family']}", family='long', key=True,
                steps=[(lead, 'z2', 'endurance first'), main, (spare - lead, 'z2', 'endurance to the end')],
                name=f"Long {noun} {fmt_h(m)} with {what} {main[1]}x{main[2][0][0]:g} min")


def test_session(sport, protocol='20min'):
    """The benchmark test for the sport: 20-minute FTP test (bike), or a ramp test (protocol 'ramp'); 30-minute
    threshold run (run); 400 m and 200 m for CSS (swim). The same protocol each time, so tests compare (ADR 0053)."""
    steps: list[Any]
    if sport == 'bike' and protocol == 'ramp':
        steps = [(10, 'z2', 'warm up'), (20, (0.5, 1.3), 'ramp: 1-minute steps, each harder, until you can\'t hold it'),
                 (10, 'z1', 'cool down')]
        return dict(template='bike_ramp_test', family='test', key=True, steps=steps,
                    name='FTP ramp test (record it as a test in events.csv)')
    if sport == 'swim':
        steps = [(15, 'z2', 'warm up'), (7, (1.0, 1.05), '400 m all-out'), (8, 'z1', 'full rest'),
                 (3, (1.0, 1.1), '200 m all-out'), (10, 'z1', 'cool down')]
        return dict(template='swim_css_test', family='test', key=True, steps=steps,
                    name='CSS test: 400 m and 200 m all-out (record it as a test in events.csv)')
    if sport == 'bike':
        steps = [(15, 'z2', 'warm up'), ('repeat', 3, [(1, 'z5', ''), (1, 'z1', '')]), (5, 'z1', ''),
                 (20, (1.0, 1.1), 'all-out, even pacing'), (14, 'z1', 'cool down')]   # an hour: it fits a 1 h day
        return dict(template='bike_ftp_test', family='test', key=True, steps=steps,
                    name='FTP test: 20 min all-out (record it as a test in events.csv)')
    steps = [(15, 'z2', 'warm up'), ('repeat', 4, [(0.33, 'z5', 'stride'), (1, 'z1', '')]), (30, (0.97, 1.03), 'all-out solo 30 min'),
             (9, 'z1', 'cool down')]
    return dict(template='run_threshold_test', family='test', key=True, steps=steps,
                name='Threshold test: 30 min all-out run (record it as a test in events.csv)')


def opener(sport, most_min=None):
    """The day before a race: short, with a few hard efforts. most_min: the day's time, which a shorter warm-up fits
    (None if not even 5 minutes of it would)."""
    steps = [(25 if sport == 'bike' else 15, 'z2', ''), ('repeat', 3, [(1, 'z5', ''), (2, 'z1', '')]), (10, 'z1', '')]
    total = minutes(steps) if most_min is None else min(minutes(steps), most_min)
    if total - minutes(steps[1:]) < 5:
        return None
    return dict(template=f'{sport}_opener', family='opener', key=False, steps=_fit(steps, total),
                name=f"Openers: easy {NOUN.get(sport, 'session')} with 3x1 min hard")


def with_strides(session, reps=6):
    """An easy run with strides at the end (counted as z6)."""
    steps = list(session['steps'])
    steps[0] = (max(10, steps[0][0] - 8), *steps[0][1:])
    steps.append(('repeat', reps, [(0.33, 'z6', 'stride'), (1, 'z1', '')]))
    return dict(session, template='run_easy_strides', name=session['name'] + f' + {reps} strides', steps=steps)


def _fit(steps, total):
    """Stretch or shrink the first step so the session lasts `total` minutes."""
    first = steps[0]
    steps = [(max(5, first[0] + total - minutes(steps)), *first[1:])] + steps[1:]
    return steps


def flat(steps, times=1):
    """Steps with repeats expanded: [(minutes, target, label)] (each repeat's minutes multiplied, not listed)."""
    out = []
    for s in steps:
        if s[0] == 'exercise':   # strength (plan/strength.py) has no zone time
            continue
        if s[0] == 'repeat':
            out += flat(s[2], times * s[1])
        else:
            out.append((s[0] * times, s[1], s[2]))
    return out


def within(hours, most, step=5):
    """hours, or where it is over `most` (None: no limit), `most` rounded down to whole `step` minutes."""
    return hours if most is None or hours <= most + 1e-9 else int(most * 60 / step + 0.01) * step / 60


def minutes(steps):
    return sum(m for m, _, _ in flat(steps))


def fraction(sport, target):
    """A step's typical fraction of the anchor (its IF)."""
    kind = ANCHOR.get(sport, 'power')
    if isinstance(target, tuple):
        return (target[0] + target[1]) / 2
    return ZONE_FRACTION[kind][target]


def zone_of(sport, target):
    if isinstance(target, str):
        return target
    f = fraction(sport, target)
    bounds = demand.BOUNDS[ANCHOR.get(sport, 'power')]
    return next(z for z in demand.ZONES if bounds[z][1] is None or f < bounds[z][1])


def zone_minutes(sport, steps):
    out: dict[Any, Any] = {}
    for m, target, _ in flat(steps):
        z = zone_of(sport, target)
        out[z] = out.get(z, 0) + m
    return {z: round(v, 1) for z, v in out.items()}


def planned_tss(sport, steps):
    """TSS from the structure: each step's hours x IF^2 x 100 (load.power_tss against a unit anchor; for running IF is
    speed over threshold speed, as rTSS scores it). Swims and other sports by their zone's power-scale IF."""
    return round(sum(load.power_tss(fraction(sport, t), 1.0, m * 60)[0] for m, t, _ in flat(steps) if m))


def render(sport, steps, th):
    """The structure in the athlete's units: '15m 140-190 W · 4x(8m 238-255 W / 4m <138 W) · 10m <138 W'."""
    parts = []
    for s in steps:
        if s[0] == 'repeat':
            inner = ' / '.join(_step(sport, x, th) if x[0] != 'repeat' else f"{x[1]}x({render(sport, x[2], th)})" for x in s[2])
            parts.append(f'{s[1]}x({inner})')
        else:
            parts.append(_step(sport, s, th))
    return ' · '.join(parts)


def _step(sport, step, th):
    m, target, label = step
    dur = f'{round(m * 60)}s' if m < 1 else fmt_m(m)
    return f'{dur} {target_text(sport, target, th)}' + (f' ({label})' if label else '')


def target_text(sport, target, th):
    zt = demand.zone_table(sport, th)
    zone = zone_of(sport, target)
    if sport == 'bike' and th.get('ftp_w'):
        if isinstance(target, tuple):
            return f"{round(th['ftp_w'] * target[0])}-{round(th['ftp_w'] * target[1])} W"
        lo, hi = zt[zone]['watts']
        return f'<{hi} W' if lo is None else f'{lo}+ W' if hi is None else f'{lo}-{hi} W'
    if sport == 'run' and th.get('run_threshold_pace'):
        p = th['run_threshold_pace']
        if isinstance(target, tuple):
            return f'{pace(p / target[0])}-{pace(p / target[1])}/km'
        slow, fast = zt[zone]['pace_s_per_km']
        return f'slower than {pace(fast)}/km' if slow is None else f'faster than {pace(slow)}/km' if fast is None \
            else f'{pace(slow)}-{pace(fast)}/km'
    if 'hr' in zt[zone]:
        lo, hi = zt[zone]['hr']
        return f'{zone.upper()} (<{hi} bpm)' if lo is None else f'{zone.upper()} ({lo}+ bpm)' if hi is None \
            else f'{zone.upper()} ({lo}-{hi} bpm)'
    if isinstance(target, tuple):
        anchor = 'FTP' if ANCHOR.get(sport) == 'power' else 'threshold pace'
        return f'{round(target[0] * 100)}-{round(target[1] * 100)}% {anchor}'
    return zone.upper()


def pace(seconds):
    seconds = round(seconds)
    return f'{seconds // 60}:{seconds % 60:02d}'


def fmt_m(m):
    if m < 60 and abs(m - round(m)) >= 0.05:   # a 1.5 min rest: '1m30s'
        return f'{int(m)}m{round(m % 1 * 60):02d}s'
    m = round(m)
    return f'{m}m' if m < 60 else f'{m // 60}h{m % 60:02d}' if m % 60 else f'{m // 60}h'


def fmt_h(m):
    """Minutes as a name reads them: '45 min', '1.5 h', '2 h 20'."""
    m = round(m)
    if m < 60:
        return f'{m} min'
    return f'{m / 60:g} h' if m % 30 == 0 else f'{m // 60} h {m % 60:02d}'


def finish(sport, s, th):
    """A session with its derived fields: hours, planned_tss, zones, structure (text)."""
    return dict(s, sport=sport, hours=round(minutes(s['steps']) / 60, 2), planned_tss=planned_tss(sport, s['steps']),
                zones=zone_minutes(sport, s['steps']), structure=render(sport, s['steps'], th))
