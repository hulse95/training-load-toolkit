"""Read a plan folder and the analysis run it starts from; write the plan next to them (ADR 0024).

mode "manual" (the default): plan.json + sessions.csv you write -> plan_schedule.csv, plan_meta.json and
projected_ctl.png. The projection continues the run's own CTL/ATL with the same model.

mode "generate": plan.json names a goal event in events.csv (or the next A race), weekly hours and an approach; an
optional availability.csv says how long each day can be -> plan_targets.csv (per week and sport: hours, long
session, minutes in each zone, estimated TSS, projected CTL), plan_decisions.json (the event's profile, your zones
in watts / pace / heart rate, phases, and every guardrail decision) and projected_ctl.png. Sessions come in a later
version; until then the dashboard doesn't show a generated plan."""
import os
from datetime import date, datetime, timedelta

from trainingload.analysis import runs
from trainingload.analysis.runs import latest_run
from trainingload.domain import schema, thresholds as thr
from trainingload.platform import events as events_mod, files
from trainingload.platform.errors import DataError
from trainingload.plan import demand, periodise, projection

PLAN_VERSION = '1.3'   # bump when plan files change (and add a CHANGELOG.md entry)
MODES = ('manual', 'generate')
TARGET_COLUMNS = ['week', 'start', 'phase', 'recovery', 'sport', 'hours', 'long_h'] + [z + '_min' for z in demand.ZONES] \
    + ['tss', 'ctl_end', 'limits']


def build(paths, folder):
    """Returns (rows, summary dict): schedule rows (manual) or target rows (generate)."""
    folder = os.path.abspath(folder)
    meta = read_plan_json(folder)
    start = datetime.strptime(meta['start'], '%Y-%m-%d').date()
    run_dir = os.path.join(paths.runs, meta['analysis_run']) if meta.get('analysis_run') else latest_run(paths)
    if not os.path.isdir(run_dir):
        raise DataError(f'plan.json analysis_run: no analysis run {os.path.basename(run_dir)!r} in {paths.runs}')
    runs.check(run_dir)   # a run in a format this toolkit can't read is a clear error, not a KeyError
    if meta['mode'] == 'manual' and not os.path.exists(os.path.join(folder, 'sessions.csv')):
        raise DataError(f'No sessions.csv in {folder} (start from examples/plan/, or set "mode": "generate").')
    hist = files.read_csv(os.path.join(run_dir, 'daily_load.csv'))
    goal = (files.read_json(os.path.join(run_dir, 'config_used.json')) or {}).get('goal', {}).get('ctl')
    prev = [h for h in hist if h['date'] < str(start)]   # the last day of history before the plan
    if not prev:
        raise DataError(f'The analysis run {os.path.basename(run_dir)} has no history before {start}.')
    # the run ends at its as-of date; days between it and the plan's start have no recorded training, so they are rest
    last = datetime.strptime(prev[-1]['date'], '%Y-%m-%d').date()
    gap_days = (start - last).days - 1
    ctl0, atl0 = projection.rest(float(prev[-1]['ctl_fitness']), float(prev[-1]['atl_fatigue']), gap_days)
    if meta['mode'] == 'generate':
        return generate(paths, folder, meta, start, run_dir, hist, last, gap_days, ctl0, atl0, goal)
    sessions = projection.parse_sessions(files.read_csv(os.path.join(folder, 'sessions.csv')), meta.get('sport'))
    rows = projection.project(sessions, start, ctl0, atl0)
    files.write_csv(os.path.join(folder, 'plan_schedule.csv'), projection.COLUMNS, rows)
    goal_date = projection.goal_date(rows, goal)
    # what the schedule was built from, stamped with the builder's version (no clock: the same inputs give the same file)
    meta_out = dict(plan_version=PLAN_VERSION, run=os.path.basename(run_dir), start=str(start), end=str(rows[-1][2]),
                    gap_days=gap_days, start_ctl=round(ctl0, 1), start_atl=round(atl0, 1), goal_ctl=goal,
                    goal_date=str(goal_date) if goal_date else None, weeks=projection.weeks(rows))
    files.write_json(os.path.join(folder, 'plan_meta.json'), meta_out)
    chart(folder, start, hist, [(r[2], r[7]) for r in rows], goal)
    return rows, dict(meta_out, mode='manual', start_ctl=ctl0, goal=goal, goal_date=goal_date,
                      out=os.path.join(folder, 'plan_schedule.csv'))


def generate(paths, folder, meta, start, run_dir, hist, as_of, gap_days, ctl0, atl0, goal):
    evs, problems = events_mod.read(paths)
    if problems:
        raise DataError(f'events.csv has {len(problems)} problem(s):', problems)
    event = pick_event(evs, meta['goal'].get('event_id'), start)
    prof = demand.profile(event)
    sports = meta.get('sports') or [prof['sport']]
    if prof['sport'] not in sports:
        sports = [prof['sport']] + sports
    acts = files.read_csv(os.path.join(run_dir, 'activities.csv'))
    state = dict(ctl=ctl0, atl=atl0, **recent(acts, as_of))
    th = {**(files.read_json(os.path.join(run_dir, 'metrics.json')) or {}).get('thresholds', {}), **meta['working_values']}
    avail = read_availability(folder)
    plan = periodise.targets(start, event, prof, meta['approach'], meta['weekly_hours'], sports, state, avail,
                             meta['long_day'], evs)
    rows = [[w['week'], w['start'], w['phase'], int(w['recovery']), s, sp['hours'], sp['long_h']]
            + [sp['zones'].get(z, 0) for z in demand.ZONES] + [sp['tss'], w['ctl_end'], '; '.join(w['limits'])]
            for w in plan['weeks'] for s, sp in w['sports'].items()]
    files.write_csv(os.path.join(folder, 'plan_targets.csv'), TARGET_COLUMNS, rows)
    phases = []
    for w in plan['weeks']:
        if not phases or phases[-1]['phase'] != w['phase']:
            phases.append(dict(phase=w['phase'], start=w['start'], weeks=[w['week'], w['week']]))
        phases[-1]['weeks'][1] = w['week']
    decisions = dict(
        plan_version=PLAN_VERSION, mode='generate', run=os.path.basename(run_dir), start=str(start), gap_days=gap_days,
        event={k: event.get(k) for k in ('id', 'name', 'start', 'end', 'priority', 'sport', 'distance_km', 'elevation_m',
                                         'duration_h', 'target')},
        profile={k: v for k, v in prof.items() if k != 'dist'}, distribution=prof['dist'],
        approach=meta['approach'], weekly_hours=meta['weekly_hours'], sports=sports, long_day=meta['long_day'],
        state=dict(state, ctl=round(ctl0, 1), atl=round(atl0, 1)),
        zones={s: demand.zone_table(s, th) for s in sports if s in ('bike', 'run')},
        phases=phases, summary=plan['summary'], decisions=plan['decisions'], weeks=plan['weeks'])
    files.write_json(os.path.join(folder, 'plan_decisions.json'), decisions)
    points = [(date.fromisoformat(w['start']) + timedelta(days=6), w['ctl_end']) for w in plan['weeks']]
    chart(folder, start, hist, [(start - timedelta(days=1), ctl0)] + points, goal)
    return rows, dict(decisions, goal=goal, out=os.path.join(folder, 'plan_targets.csv'))


def pick_event(evs, event_id, start):
    """The goal: plan.json goal.event_id, else the first A race on or after the plan's start."""
    if event_id:
        e = next((e for e in evs if e['id'] == event_id), None)
        if not e:
            raise DataError(f'plan.json goal.event_id {event_id!r} is not in events.csv (tl events lists the ids).')
        if e['type'] != 'race':
            raise DataError(f"plan.json goal.event_id {event_id!r} is a {e['type']}, not a race.")
        return e
    races = sorted((e for e in evs if e['type'] == 'race' and e['priority'] == 'A' and e['start'] >= str(start)),
                   key=lambda e: e['start'])
    if not races:
        raise DataError('No A race on or after the plan\'s start in events.csv: add one (type race, priority A) or set '
                        'plan.json goal.event_id.')
    return races[0]


def recent(acts, as_of):
    """From activities.csv: average weekly hours per sport group over the 28 days to as_of, and each group's longest
    session in the 30 days to as_of (hours)."""
    hours, longest = {}, {}
    for a in acts:
        d = datetime.strptime(a['start'][:10], '%Y-%m-%d').date()
        h = float(a['hours'] or 0)
        if as_of - timedelta(days=27) <= d <= as_of:
            hours[a['sport']] = hours.get(a['sport'], 0) + h / 4
        if as_of - timedelta(days=29) <= d <= as_of:
            longest[a['sport']] = max(longest.get(a['sport'], 0), h)
    return dict(hours_4wk={k: round(v, 2) for k, v in hours.items()}, longest_30d={k: round(v, 2) for k, v in longest.items()})


def read_availability(folder):
    """availability.csv in the plan folder, if any: {Mon..Sun or YYYY-MM-DD: max hours}."""
    path = os.path.join(folder, 'availability.csv')
    return periodise.parse_availability(files.read_csv(path)) if os.path.exists(path) else {}


def read_plan_json(folder):
    """plan.json, validated: start (a date), analysis_run (a run folder name or null), sport (a sport group, optional),
    working (the thresholds the sessions are written against, e.g. {"ftp_w": 250} or {"run_threshold_pace": "4:15"};
    the older working_ftp still works), notes. Adds working_values: {field: number}."""
    path = os.path.join(folder, 'plan.json')
    try:
        meta = files.read_json(path)
    except ValueError as e:
        raise DataError(f'{path} is not valid JSON: {e}')
    if meta is None:
        raise DataError(f'No plan.json in {folder} (start from examples/plan/).')
    problems = []
    if not isinstance(meta, dict):
        raise DataError('plan.json must be a JSON object (see examples/plan/plan.json).')
    try:
        datetime.strptime(str(meta.get('start')), '%Y-%m-%d')
    except ValueError:
        problems.append(f"start: expected a date \"YYYY-MM-DD\" (a Monday), got {meta.get('start')!r}")
    if meta.get('analysis_run') is not None and not isinstance(meta['analysis_run'], str):
        problems.append('analysis_run: expected a run folder name or null (the latest run)')
    if meta.get('sport') is not None and meta['sport'] not in schema.GROUPS:
        problems.append(f"sport: expected one of {', '.join(schema.GROUPS)} or null, got {meta['sport']!r}")
    meta['working_values'], bad = thr.working(meta)
    problems += bad
    problems += check_generate_keys(meta)
    if problems:
        raise DataError(f'plan.json has {len(problems)} problem(s):', problems)
    return meta


def check_generate_keys(meta):
    """mode, and for "generate": goal {event_id, ctl}, approach, weekly_hours {min, max}, sports, long_day. Fills in
    the defaults. Returns problems."""
    problems = []
    meta['mode'] = meta.get('mode') or 'manual'
    if meta['mode'] not in MODES:
        problems.append(f"mode: \"manual\" (sessions.csv you write) or \"generate\", got {meta['mode']!r}")
    goal = meta.setdefault('goal', {}) if isinstance(meta.get('goal', {}), dict) else None
    if goal is None:
        problems.append('goal: expected {"event_id": "<an events.csv id>"} or leave it out (the next A race)')
        meta['goal'] = {}
    elif goal.get('event_id') is not None and not isinstance(goal['event_id'], str):
        problems.append('goal.event_id: expected an events.csv id (tl events lists them)')
    meta['approach'] = meta.get('approach') or 'balanced'
    if meta['approach'] not in periodise.APPROACHES:
        problems.append(f"approach: one of {', '.join(periodise.APPROACHES)}, got {meta['approach']!r}")
    meta['long_day'] = meta.get('long_day') or 'Sat'
    if meta['long_day'] not in periodise.DAYS:
        problems.append(f"long_day: one of {', '.join(periodise.DAYS)}, got {meta['long_day']!r}")
    sports = meta.get('sports') or []
    if not isinstance(sports, list) or any(x not in schema.GROUPS for x in sports):
        problems.append(f"sports: a list of {', '.join(schema.GROUPS)}, got {meta.get('sports')!r}")
    wh = meta.get('weekly_hours')
    num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0
    if meta['mode'] == 'generate':
        if not isinstance(wh, dict) or not num(wh.get('max')) or not wh.get('max'):
            problems.append('weekly_hours: required for "generate", e.g. {"min": 6, "max": 10} (hours a week; max is the '
                            'most the plan will ask for)')
        elif wh.get('min') is not None and (not num(wh['min']) or wh['min'] > wh['max']):
            problems.append(f"weekly_hours.min: a number no bigger than max, got {wh['min']!r}")
    return problems


def chart(folder, start, hist, points, goal):
    """projected_ctl.png: the run's CTL for 120 days before start, then the plan's points [(date, ctl)]."""
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    BLUE, ORANGE, INK2 = '#257de0', '#f47230', '#666666'
    lo = str(start - timedelta(days=120))
    H = [(datetime.strptime(h['date'], '%Y-%m-%d').date(), float(h['ctl_fitness'])) for h in hist if lo <= h['date'] < str(start)]
    fig, ax = plt.subplots(figsize=(11, 4))
    for side in ('top', 'right'):
        ax.spines[side].set_visible(False)
    ax.grid(color='#eeeeee')
    ax.plot([h[0] for h in H], [h[1] for h in H], color=BLUE, lw=2, label='Fitness (CTL): actual')
    ax.plot([p[0] for p in points], [p[1] for p in points], color=BLUE, lw=2, ls='--', label='Fitness (CTL): planned')
    if goal:
        ax.axhline(goal, color=ORANGE, lw=1.2, ls=':', label=f'Goal CTL {goal}')
    ax.set_title(f"Plan from {start:%d %b %Y}: projected fitness", loc='left', fontweight='bold')
    ax.legend(frameon=False, loc='upper left')
    ax.tick_params(colors=INK2)
    fig.tight_layout(); fig.savefig(os.path.join(folder, 'projected_ctl.png'), dpi=130); plt.close(fig)
