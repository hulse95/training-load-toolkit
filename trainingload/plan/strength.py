"""Pure: strength sessions (ADR 0035). The exercise library, the goal's strength profile, the prescription by stage,
the athlete's maxes, and a session's time, planned TSS and structure text.

A strength session is a list of exercise steps, ('exercise', dict(e, sets, reps | sec, pct, rir, rpe, rest, bw)):
e an exercise id below, reps per set (per leg or side when the exercise is one-sided) or sec for a hold, pct the
fraction of the athlete's max the load aims at (shown in kg when a max is known), rir the reps in reserve, rpe the
set's effort (0-10, for the planned TSS), rest seconds between sets, bw true when a limit allows bodyweight only.

What is evidenced (Rønnestad & Mujika 2014; Blagrove et al. 2018): heavy work, about 3-4 sets of 4-10 reps near
80-90% of a one-rep max, twice a week and then once to maintain, improves cycling and running economy; plyometrics
help runners most. Which exercises, and the ladders below, are coaching practice, labelled as such.
"""
import math
from datetime import date, timedelta
from typing import Any

EQUIPMENT = ('bodyweight', 'dumbbells', 'gym')   # each includes what comes before it
LIMIT_LEVELS = ('none', 'bodyweight')            # strength: limits, most restrictive first

# id -> name, pattern, least equipment, one-sided, how it is loaded (max: % of a one-rep max; added: weight held,
# optional; bodyweight: reps; time: a hold), flags a clinician's limit reads (spinal: heavy load on the spine; strain:
# a heavy lift held against a closed airway; impact: jumping), easier, harder, seconds a rep
EXERCISES: dict[str, dict[str, Any]] = {}


def _ex(id_, name, pattern, equip, side, load, flags=(), easier=None, harder=None, rep_s=4.0):
    EXERCISES[id_] = dict(id=id_, name=name, pattern=pattern, equipment=equip, side=side, load=load, flags=tuple(flags),
                          easier=easier, harder=harder, rep_s=rep_s)


_ex('split_squat', 'Split squat', 'single_leg', 'bodyweight', True, 'added', harder='bulgarian_split_squat')
_ex('bulgarian_split_squat', 'Bulgarian split squat', 'single_leg', 'bodyweight', True, 'added', easier='split_squat')
_ex('step_up', 'Step-up', 'single_leg', 'bodyweight', True, 'added', easier='split_squat', harder='bulgarian_split_squat')
_ex('reverse_lunge', 'Reverse lunge', 'single_leg', 'bodyweight', True, 'added', easier='split_squat')
_ex('bodyweight_squat', 'Bodyweight squat', 'squat', 'bodyweight', False, 'bodyweight', harder='goblet_squat')
_ex('goblet_squat', 'Goblet squat', 'squat', 'dumbbells', False, 'added', easier='bodyweight_squat', harder='front_squat')
_ex('front_squat', 'Front squat', 'squat', 'gym', False, 'max', ('spinal',), easier='goblet_squat', harder='back_squat')
_ex('back_squat', 'Back squat', 'squat', 'gym', False, 'max', ('spinal', 'strain'), easier='goblet_squat')
_ex('glute_bridge', 'Glute bridge', 'hinge', 'bodyweight', False, 'bodyweight', harder='hip_thrust')
_ex('single_leg_rdl', 'Single-leg RDL', 'hinge', 'bodyweight', True, 'added', easier='glute_bridge',
    harder='romanian_deadlift')
_ex('romanian_deadlift', 'Romanian deadlift', 'hinge', 'gym', False, 'max', ('spinal', 'strain'), easier='single_leg_rdl',
    harder='trap_bar_deadlift')
_ex('trap_bar_deadlift', 'Trap-bar deadlift', 'hinge', 'gym', False, 'max', ('spinal', 'strain'), easier='romanian_deadlift')
_ex('hip_thrust', 'Hip thrust', 'hinge', 'gym', False, 'max', easier='glute_bridge')
_ex('calf_raise', 'Single-leg calf raise', 'calf', 'bodyweight', True, 'added', harder='seated_calf_raise', rep_s=3.0)
_ex('seated_calf_raise', 'Seated calf raise (soleus)', 'calf', 'gym', False, 'max', easier='calf_raise', rep_s=3.0)
_ex('pogo_jumps', 'Pogo jumps', 'plyo', 'bodyweight', False, 'bodyweight', ('impact',), harder='bounds', rep_s=1.0)
_ex('box_jump', 'Box jump', 'plyo', 'bodyweight', False, 'bodyweight', ('impact',), easier='pogo_jumps', rep_s=2.0)
_ex('bounds', 'Bounding', 'plyo', 'bodyweight', False, 'bodyweight', ('impact',), easier='pogo_jumps', rep_s=1.0)
_ex('step_down', 'Slow step-down (3 s down)', 'eccentric', 'bodyweight', True, 'added', easier='split_squat', rep_s=5.0)
_ex('inverted_row', 'Inverted row', 'pull', 'bodyweight', False, 'bodyweight', harder='pull_up')
_ex('dumbbell_row', 'One-arm dumbbell row', 'pull', 'dumbbells', True, 'added', easier='inverted_row')
_ex('pull_up', 'Pull-up', 'pull', 'gym', False, 'bodyweight', easier='inverted_row')
_ex('push_up', 'Push-up', 'push', 'bodyweight', False, 'bodyweight', harder='bench_press')
_ex('bench_press', 'Bench press', 'push', 'gym', False, 'max', ('strain',), easier='push_up')
_ex('side_plank', 'Side plank', 'trunk', 'bodyweight', True, 'time', harder='copenhagen_plank')
_ex('dead_bug', 'Dead bug', 'trunk', 'bodyweight', False, 'bodyweight', harder='pallof_press', rep_s=3.0)
_ex('pallof_press', 'Pallof press', 'trunk', 'gym', True, 'added', easier='dead_bug', rep_s=3.0)
_ex('bird_dog', 'Bird dog', 'trunk', 'bodyweight', True, 'bodyweight', harder='back_extension', rep_s=3.0)
_ex('back_extension', 'Back extension', 'trunk', 'gym', False, 'bodyweight', easier='bird_dog', rep_s=3.0)
_ex('copenhagen_plank', 'Copenhagen plank', 'hip', 'bodyweight', True, 'time', easier='side_plank')

# a profile's slot asks for one of these, best first; the first the equipment and limits allow is used
PICK = {
    'squat': ['back_squat', 'front_squat', 'goblet_squat', 'bodyweight_squat'],
    'hinge': ['romanian_deadlift', 'single_leg_rdl', 'glute_bridge'],
    'single_leg': ['bulgarian_split_squat', 'step_up', 'split_squat'],
    'calf': ['seated_calf_raise', 'calf_raise'],
    'plyo_bike': ['box_jump', 'pogo_jumps'],
    'plyo_run': ['pogo_jumps', 'bounds'],
    'eccentric': ['step_down'],
    'pull': ['pull_up', 'dumbbell_row', 'inverted_row'],
    'trunk': ['pallof_press', 'side_plank', 'dead_bug'],
    'trunk_back': ['back_extension', 'bird_dog'],
    'hip': ['copenhagen_plank', 'side_plank'],
}
# strength profiles: (pick, role) slots, and the plyometric slot from the power stage on (None: none)
PROFILES: dict[str, dict[str, Any]] = {
    'bike': dict(name='cycling: force and economy',
                 slots=[('squat', 'main'), ('hinge', 'main'), ('single_leg', 'main'), ('trunk', 'trunk')],
                 plyo='plyo_bike'),
    'bike_ultra': dict(name='ultra cycling: force, plus trunk, back and hip stability for long hours in one position',
                       slots=[('squat', 'main'), ('hinge', 'main'), ('single_leg', 'main'), ('trunk', 'trunk'),
                              ('trunk_back', 'trunk'), ('pull', 'support')],
                       plyo=None),
    'run': dict(name='running: single-leg and calf strength, plyometrics for economy',
                slots=[('single_leg', 'main'), ('hinge', 'main'), ('calf', 'main'), ('hip', 'trunk'), ('trunk', 'trunk')],
                plyo='plyo_run'),
    'run_trail': dict(name='trail and ultra running: as for running, plus eccentric quad work for descents',
                      slots=[('single_leg', 'main'), ('eccentric', 'support'), ('calf', 'main'), ('hinge', 'main'),
                             ('trunk', 'trunk')],
                      plyo='plyo_run'),
}
RUN_DISCIPLINES = ('5k', '10k', 'half', 'marathon')
TRAIL_DISCIPLINES = ('trail', 'ultra_run')

STAGES = ('adapt', 'max', 'power', 'maintain')
STAGE_NAMES = {'adapt': 'adaptation', 'max': 'maximum strength', 'power': 'power', 'maintain': 'maintenance'}
STAGE_OF_PHASE = {'Base': 'max', 'Build': 'power', 'Specific': 'maintain', 'Taper': 'maintain'}
PER_WEEK = {'adapt': 2, 'max': 2, 'power': 2, 'maintain': 1}
STAGE_WHY = {
    'adapt': 'Adaptation: moderate loads and higher reps prepare tendons and technique for heavier work.',
    'max': 'Maximum strength: heavy, low-rep sets improve economy without adding bulk (Rønnestad & Mujika 2014).',
    'power': 'Power: fewer heavy sets, and explosive work that turns strength into speed.',
    'maintain': 'Maintenance: one short heavy session a week keeps the strength gained.',
}
NO_STRENGTH_DAYS = 9   # no strength session in the last days before the goal event (ADR 0035: 7-10)
STALE_DAYS = 84        # a max older than this is "about", and the plan suggests re-estimating it

# (sets, reps, pct, rir, rpe, rest s) by stage and role; ladders are by week of the stage (the last value repeats)
MAIN = {'adapt': dict(sets=[3], reps=[12, 10, 10], pct=[0.65, 0.68, 0.70], rir=3, rpe=6, rest=60),
        'max': dict(sets=[3, 3, 4], reps=[6, 6, 5, 5, 4], pct=[0.78, 0.80, 0.82, 0.84, 0.85], rir=2, rpe=8, rest=120),
        'power': dict(sets=[3], reps=[4], pct=[0.85, 0.86, 0.87], rir=2, rpe=8, rest=120),
        'maintain': dict(sets=[2], reps=[5, 4, 4, 3], pct=[0.85, 0.86, 0.87, 0.88], rir=2, rpe=8, rest=120)}
SUPPORT = {'adapt': dict(sets=[3], reps=[12], rir=3, rpe=6, rest=45),
           'max': dict(sets=[3], reps=[8], rir=2, rpe=7, rest=60),
           'power': dict(sets=[3], reps=[6], rir=2, rpe=7, rest=60),
           'maintain': dict(sets=[2], reps=[8], rir=2, rpe=7, rest=60)}
TRUNK = {'adapt': dict(sets=[3], reps=[10], sec=[30], rpe=5, rest=30),
         'max': dict(sets=[3], reps=[12], sec=[40], rpe=6, rest=30),
         'power': dict(sets=[3], reps=[12], sec=[45], rpe=6, rest=30),
         'maintain': dict(sets=[2], reps=[12], sec=[45], rpe=6, rest=30)}
PLYO = {'power': dict(sets=[3], reps=[6, 8], rpe=7, rest=60), 'maintain': dict(sets=[2], reps=[8], rpe=7, rest=60)}
BODYWEIGHT_REPS = 12   # a lift done at bodyweight only (a limit): at least this many reps, a moderate effort
WARM_MIN, WARM_RPE = 8, 4
# session RPE -> an IF-like intensity, so strength scores on the same hours x IF^2 x 100 scale as everything else
RPE_IF = {0: 0.0, 3: 0.50, 4: 0.55, 5: 0.65, 6: 0.70, 7: 0.75, 8: 0.80, 9: 0.88, 10: 0.95}


def profile_for(discipline):
    """The strength profile for a goal's discipline (plan/demand.py's)."""
    if discipline == 'ultra_bike':
        return 'bike_ultra'
    if discipline in TRAIL_DISCIPLINES:
        return 'run_trail'
    if discipline in RUN_DISCIPLINES:
        return 'run'
    return 'bike'


def stage_for(phase, recovery, week_index, adapt_weeks):
    """The stage of a plan week: the first adapt_weeks are adaptation, then the phase's stage."""
    return 'adapt' if week_index < adapt_weeks and phase != 'Taper' else STAGE_OF_PHASE.get(phase, 'maintain')


def adapt_weeks(weeks):
    """How many of the first weeks are adaptation: 3 when Base has 6 weeks or more, else 2 in a plan of 6 weeks or
    more, else none (a short runway goes straight to the phase's work)."""
    base = sum(1 for w in weeks if w['phase'] == 'Base')
    return 3 if base >= 6 else 2 if len(weeks) >= 6 else 0


def allowed(ex_id, equipment='gym', limit=None):
    """Whether an exercise can be done with this equipment and under a strength limit (None, 'bodyweight', 'none')."""
    ex = EXERCISES[ex_id]
    if limit == 'none':
        return False
    if limit == 'bodyweight':   # no external load: what needs no equipment, nothing heavy for the spine
        equipment = 'bodyweight'
    if EQUIPMENT.index(ex['equipment']) > EQUIPMENT.index(equipment):
        return False
    if limit == 'bodyweight' and (ex['load'] == 'max' or {'spinal', 'strain'} & set(ex['flags'])):
        return False
    return True


def choose(pick, equipment, limit):
    """The exercise for a slot: the first of PICK[pick] allowed, else the easier versions of the first."""
    for ex_id in PICK[pick]:
        if allowed(ex_id, equipment, limit):
            return ex_id
    return usable(PICK[pick][0], equipment, limit)


def usable(ex_id, equipment, limit):
    """ex_id, or its easier version (and so on) where it isn't allowed; None if none is."""
    seen = set()
    while ex_id and ex_id not in seen:
        if allowed(ex_id, equipment, limit):
            return ex_id
        seen.add(ex_id)
        ex_id = EXERCISES[ex_id]['easier']
    return None


def _at(ladder, i):
    return ladder[min(i, len(ladder) - 1)]


def prescribe(ex_id, role, stage, week_i=0, recovery=False, limit=None, equipment='gym'):
    """One exercise step for a stage and the week of the stage (0-based): ('exercise', dict). A recovery week halves the
    sets and keeps the load (ADR 0035). Without weights (a bodyweight limit, or only bodyweight there), a lift that
    would be loaded is done for more reps instead."""
    ex = EXERCISES[ex_id]
    table = {'main': MAIN, 'support': SUPPORT, 'trunk': TRUNK, 'plyo': PLYO}[role]
    p = table[stage] if stage in table else table['maintain']
    sets = _at(p['sets'], week_i)
    if recovery:
        sets = max(1, math.ceil(sets / 2))
    d: dict[str, Any] = dict(e=ex_id, sets=sets, rpe=p['rpe'], rest=p['rest'])
    if ex['load'] == 'time':
        d['sec'] = _at(p.get('sec', [30]), week_i)
    else:
        d['reps'] = _at(p['reps'], week_i)
    if 'rir' in p and ex['load'] in ('max', 'added'):
        d['rir'] = p['rir']
    if 'pct' in p and ex['load'] in ('max', 'added'):
        d['pct'] = _at(p['pct'], week_i)
    if ex['load'] == 'bodyweight' and role in ('main', 'support'):   # no load to make low reps heavy
        d['reps'] = max(d['reps'], BODYWEIGHT_REPS)
        d['rpe'] = min(d['rpe'], 7)
    if (limit == 'bodyweight' or equipment == 'bodyweight') and ex['load'] == 'added':
        d.pop('pct', None)
        d.pop('rir', None)
        d.update(bw=True, rpe=min(d['rpe'], 6), reps=max(d.get('reps', 0), BODYWEIGHT_REPS))
    return ('exercise', d)


def session(profile, stage, week_i=0, recovery=False, equipment='dumbbells', limit=None, maxes=None, day=None):
    """A strength session for the profile and stage: dict(template, family, name, key, steps, sport, hours,
    planned_tss, zones, structure). None if the limit rules strength out."""
    if limit == 'none':
        return None
    prof = PROFILES[profile]
    slots = list(prof['slots'])
    if prof['plyo'] and stage in PLYO and limit != 'bodyweight':
        slots.insert(1, (prof['plyo'], 'plyo'))
    steps, seen = [], set()
    for pick, role in slots:
        ex_id = choose(pick, equipment, limit)
        if ex_id is None or ex_id in seen:
            continue
        seen.add(ex_id)
        steps.append(prescribe(ex_id, role, stage, week_i, recovery, limit, equipment))
    return finish(dict(template=f'strength_{stage}', family='strength', key=False, steps=steps), maxes, day)


def custom(ids, stage='max', equipment='gym', limit=None, maxes=None, day=None, most_min=None):
    """A strength session from named exercises (tl plan add/edit --exercises): the first two are the main lifts,
    holds are trunk work, jumps are plyometrics, the rest support. An exercise a limit rules out is replaced by its
    easier version, or left out."""
    steps, seen = [], set()
    for n, ex_id in enumerate(ids):
        if ex_id not in EXERCISES:
            raise ValueError(f'{ex_id!r} is not in the exercise library')
        use = usable(ex_id, equipment, limit)
        if use is None or use in seen:
            continue
        seen.add(use)
        ex = EXERCISES[use]
        role = ('plyo' if ex['pattern'] == 'plyo' else 'trunk' if ex['pattern'] in ('trunk', 'hip')
                else 'main' if n < 2 or ex['load'] == 'max' else 'support')
        if role == 'plyo' and stage not in PLYO:
            role = 'support'
        steps.append(prescribe(use, role, stage, 0, False, limit, equipment))
    if not steps:
        raise ValueError('none of those exercises can be done under the limits that hold that day')
    while most_min and minutes(steps) > most_min and any(s[1]['sets'] > 1 for s in steps):   # fewer sets to fit
        i = max(range(len(steps)), key=lambda n: (steps[n][1]['sets'], n))
        steps[i] = ('exercise', dict(steps[i][1], sets=steps[i][1]['sets'] - 1))
    return finish(dict(template='strength_custom', family='strength', key=False, steps=steps), maxes, day)


def set_seconds(d):
    """(work, rest) seconds of one exercise step, all its sets (both sides of a one-sided exercise)."""
    ex = EXERCISES[d['e']]
    each = d['sec'] if 'sec' in d else d['reps'] * ex['rep_s']
    sides = 2 if ex['side'] else 1
    return d['sets'] * each * sides, d['sets'] * d['rest']   # one rest per set: after both sides


def minutes(steps):
    """A session's minutes: the warm-up, then every set and rest (rounded up to 5 minutes)."""
    sec = sum(sum(set_seconds(s[1])) for s in steps if s[0] == 'exercise')
    return int(math.ceil((WARM_MIN + sec / 60) / 5) * 5)


def intensity(rpe):
    """RPE (0-10) -> an IF-like intensity, interpolated in RPE_IF."""
    keys = sorted(RPE_IF)
    rpe = max(keys[0], min(keys[-1], rpe))
    lo = max(k for k in keys if k <= rpe)
    hi = min(k for k in keys if k >= rpe)
    if lo == hi:
        return RPE_IF[lo]
    return RPE_IF[lo] + (RPE_IF[hi] - RPE_IF[lo]) * (rpe - lo) / (hi - lo)


def planned_tss(steps):
    """Hours x IF^2 x 100 for the warm-up and each exercise (its sets and rests at the set's RPE), on the scale every
    other session uses. The rounding to 5 minutes is easy time."""
    tss = WARM_MIN / 60 * intensity(WARM_RPE) ** 2 * 100
    used = WARM_MIN
    for s in steps:
        if s[0] != 'exercise':
            continue
        m = sum(set_seconds(s[1])) / 60
        used += m
        tss += m / 60 * intensity(s[1]['rpe']) ** 2 * 100
    tss += max(0, minutes(steps) - used) / 60 * intensity(WARM_RPE) ** 2 * 100
    return round(tss)


def max_on(maxes, ex_id, day=None):
    """(kg, from date) of the athlete's max for ex_id in force on `day` (the latest on or before it; without a day,
    the latest), else (None, None). maxes: [{"from": "YYYY-MM-DD", "<exercise>": kg, ...}] in any order."""
    best = None
    for e in maxes or ():
        if not isinstance(e, dict) or ex_id not in e or not isinstance(e.get(ex_id), (int, float)):
            continue
        frm = str(e.get('from') or '')
        if day is not None and frm > str(day):
            continue
        if best is None or frm > best[1]:
            best = (float(e[ex_id]), frm)
    return best if best else (None, None)


def estimate_max(reps, kg):
    """A one-rep max from a set of `reps` at `kg` (Epley): 8 x 80 kg -> about 101 kg."""
    return kg if reps <= 1 else kg * (1 + reps / 30)


def stale(maxes, ex_id, day):
    """Whether the max in force on `day` is older than STALE_DAYS."""
    kg, frm = max_on(maxes, ex_id, day)
    return bool(kg and day and (day - date.fromisoformat(frm)).days > STALE_DAYS)


def _kg(ex, v):
    step = 2.5 if ex['load'] == 'max' else 2.0
    return f'{round(v / step) * step:g}'


def step_text(d, maxes=None, day=None):
    """One exercise as the calendar shows it: 'Back squat 4x5 @ ≈80 kg (82%, 2 RIR)'."""
    ex = EXERCISES[d['e']]
    per = ('/side' if ex['pattern'] in ('trunk', 'hip') else '/arm' if ex['pattern'] in ('pull', 'push')
           else '/leg') if ex['side'] else ''
    amount = f"{d['sets']}x{d['sec']} s{per}" if 'sec' in d else f"{d['sets']}x{d['reps']}{per}"
    if ex['pattern'] == 'plyo':
        return f"{ex['name']} {amount}, explosive"
    load = []
    kg, _ = max_on(maxes, d['e'], day)
    if d.get('bw'):
        load.append('bodyweight')
    elif d.get('pct') and kg:
        load.append(f"{round(d['pct'] * 100)}%")
        if d.get('rir') is not None:
            load.append(f"{d['rir']} RIR")
        return f"{ex['name']} {amount} @ ≈{_kg(ex, d['pct'] * kg)} kg ({', '.join(load)})"
    if d.get('rir') is not None:
        load.append(f"{d['rir']} RIR")
    return f"{ex['name']} {amount}" + (f" ({', '.join(load)})" if load else '')


def render(steps, maxes=None, day=None):
    return ' · '.join(step_text(s[1], maxes, day) for s in steps if s[0] == 'exercise')


def name_of(steps, m):
    names = [EXERCISES[s[1]['e']]['name'] for s in steps if s[0] == 'exercise']
    short = [n if n.startswith(('Romanian', 'Bulgarian', 'Copenhagen', 'Pallof')) else n[0].lower() + n[1:] for n in names]
    return f'Strength {m} min: ' + ', '.join(short)


def finish(s, maxes=None, day=None):
    """A strength session with its derived fields: sport (other), hours, planned_tss, zones (none), structure, name."""
    m = minutes(s['steps'])
    return dict(s, sport='other', hours=round(m / 60, 2), planned_tss=planned_tss(s['steps']), zones={},
                structure=render(s['steps'], maxes, day), name=s.get('name') or name_of(s['steps'], m))


def is_strength(s):
    return bool(s.get('steps')) and all(x[0] == 'exercise' for x in s['steps'])


def last_day(event_start):
    """The last day a strength session may go before the goal event."""
    return event_start - timedelta(days=NO_STRENGTH_DAYS)
