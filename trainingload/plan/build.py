"""Read a plan folder and the analysis run it starts from; write the plan next to them (ADR 0024).

mode "manual" (the default): plan.json + sessions.csv you write -> plan_schedule.csv and
plan_meta.json. The projection continues the run's own CTL/ATL with the same model.

mode "generate" (ADR 0024, 0025): plan.json names a goal event in events.csv (or the next A race), weekly hours and an
approach; an optional availability.csv says how long each day can be. The builder writes plan_targets.csv (per week
and sport: hours, long session, minutes in each zone), sessions.csv (each session placed on a day, with its
structure in your units, planned TSS computed from it, and why it is there; pinned=1 rows are kept when you build
again), then plan_schedule.csv and plan_meta.json as for a manual plan, and plan_decisions.json
(the event's profile, your zones, phases and every guardrail decision)."""
import contextlib, math, os
from datetime import date, datetime, timedelta
from typing import Any

from trainingload.analysis import runs
from trainingload.analysis.runs import latest_run
from trainingload.domain import load, schema, thresholds as thr, zones
from trainingload.athlete import availability as your_time, config, events as events_mod
from trainingload.platform import files, plan_folders
from trainingload.platform.errors import DataError
from trainingload.plan import demand, guard, library, periodise, place, projection, strength as strength_mod, workout

PLAN_VERSION = '1.31'   # bump when plan files change (and add a CHANGELOG.md entry)
MODES = ('manual', 'generate')
TARGET_COLUMNS = ['week', 'start', 'phase', 'recovery', 'sport', 'hours', 'long_h'] + [z + '_min' for z in demand.ZONES] \
    + ['tss', 'ctl_end', 'limits']
SESSION_COLUMNS = ['week', 'phase', 'day', 'slot', 'date', 'sport', 'session', 'hours', 'planned_tss', 'key', 'template',
                   'structure', 'steps', 'pinned', 'why']


def build(paths, folder, extra_events=(), dates=None):
    """Returns (rows, summary dict): schedule rows (manual) or session rows (generate). extra_events: events not yet in
    events.csv that a generated plan counts as if they were (tl plan new previews a goal it would add). dates: your
    time as it would be (ADR 0064; default: availability.csv in the data folder), for a preview."""
    folder = os.path.abspath(folder)
    meta = read_plan_json(folder)
    start = datetime.strptime(meta['start'], '%Y-%m-%d').date()
    run_dir, hist, goal, last, gap_days, ctl0, atl0 = starting_state(paths, meta, start)
    if meta['mode'] == 'manual' and not os.path.exists(os.path.join(folder, 'sessions.csv')):
        raise DataError(f'No sessions.csv in {folder} (start from examples/plan/, or set "mode": "generate").')
    if meta['mode'] == 'generate' and not meta.get('ended'):   # an ended plan keeps its sessions (ADR 0063)
        return generate(paths, folder, meta, start, run_dir, hist, last, gap_days, ctl0, atl0, goal, extra_events, dates)
    rows, meta_out = schedule(folder, meta, start, run_dir, hist, gap_days, ctl0, atl0, goal)
    return rows, dict(meta_out, mode=meta['mode'], ended=meta.get('ended'), start_ctl=ctl0, goal=goal, goal_date=projection.goal_date(rows, goal),
                      out=os.path.join(folder, 'plan_schedule.csv'))


def starting_state(paths, meta, start):
    """The run the plan starts from and its fitness the day before start: (run_dir, daily history, goal CTL, the
    run's last day, days without a plan between it and start, CTL, ATL)."""
    run_dir = os.path.join(paths.runs, meta['analysis_run']) if meta.get('analysis_run') else latest_run(paths)
    if not os.path.isdir(run_dir):
        raise DataError(f'plan.json analysis_run: no analysis run {os.path.basename(run_dir)!r} in {paths.runs}')
    runs.check(run_dir)   # a run in a format this toolkit can't read is a clear error, not a KeyError
    run = runs.Run(run_dir)
    hist = run.rows('daily')
    goal = run.config.get('goal', {}).get('ctl')
    prev = [h for h in hist if h['date'] < str(start)]   # the last day of history before the plan
    if not prev:
        raise DataError(f'The analysis run {os.path.basename(run_dir)} has no history before {start}.')
    # the run ends at its as-of date; the days between it and the plan's start are as the plans that hold them say, else rest
    last = datetime.strptime(prev[-1]['date'], '%Y-%m-%d').date()
    planned = planned_between(paths, last, start)
    gap_days = max(0, (start - last).days - 1 - len(planned))
    ctl0, atl0 = float(prev[-1]['ctl_fitness']), float(prev[-1]['atl_fatigue'])
    for n in range(1, (start - last).days):
        ctl0, atl0, _ = load.step(ctl0, atl0, sum(s['tss'] for s in planned.get(last + timedelta(days=n), ())))
    return run_dir, hist, goal, last, gap_days, ctl0, atl0


def planned_between(paths, last, start):
    """{day: [dict(sport, hours, tss)]} of the days after last and before start that a plan holds, a rest day with none:
    what is to come before a plan that starts later (ADR 0114). Each day is of the newest plan dated on or before it."""
    out: dict[Any, Any] = {}
    held = [(on, f) for on, f in plan_folders.dated(paths) if on < start]   # oldest first; each until the next one's day
    for i, (on, folder) in enumerate(held):
        if (i + 1 < len(held) and held[i + 1][0] <= last + timedelta(days=1)) or (start - last).days < 2:
            continue   # none of its days are asked for: a damaged old plan is no matter here
        out = {d: v for d, v in out.items() if d < on}
        _, rows, _ = files.read_user_csv(os.path.join(folder, 'plan_schedule.csv'))
        days = {date.fromisoformat(r['date']) for r in rows}
        out.update({d: [] for d in days if max(on, last + timedelta(days=1)) <= d < start})
        meta = read_plan_json(folder)
        _, records, lines = files.read_user_csv(os.path.join(folder, 'sessions.csv'))
        for (week, day, _), s in projection.parse_sessions(records, meta.get('sport'), lines).items():
            d = date.fromisoformat(meta['start']) + timedelta(days=7 * (week - 1) + projection.DAYS.index(day))
            if d in out:
                out[d].append(dict(sport=s['sport'], hours=float(s['hours'] or 0), tss=float(s['planned_tss'] or 0)))
    return out


def schedule(folder, meta, start, run_dir, hist, gap_days, ctl0, atl0, goal, built_on=None):
    """sessions.csv -> plan_schedule.csv and plan_meta.json. Returns (rows, plan_meta). built_on:
    the run a generated plan's sessions were made from (generate names it; any other projection keeps the one
    plan_meta.json has), which a rebuild for a setting or a day starts from (ADR 0064)."""
    if built_on is None and meta.get('mode') == 'generate':
        built_on = (files.read_json(os.path.join(folder, 'plan_meta.json'), {}) or {}).get('built_on')
    _, records, lines = files.read_user_csv(os.path.join(folder, 'sessions.csv'))
    sessions = projection.parse_sessions(records, meta.get('sport'), lines, start)
    rows = projection.project(sessions, start, ctl0, atl0)
    files.write_csv(os.path.join(folder, 'plan_schedule.csv'), projection.COLUMNS, rows)
    goal_date = projection.goal_date(rows, goal)
    # what the schedule was built from, stamped with the builder's version (no clock: the same inputs give the same file)
    meta_out = dict(plan_version=PLAN_VERSION, **({'mode': 'generate'} if meta['mode'] == 'generate' else {}),
                    run=os.path.basename(run_dir), start=str(start), end=str(rows[-1][2]),
                    gap_days=gap_days, start_ctl=round(ctl0, 1), start_atl=round(atl0, 1), goal_ctl=goal,
                    goal_date=str(goal_date) if goal_date else None, weeks=projection.weeks(rows),
                    **({'built_on': built_on} if built_on else {}))
    files.write_json(os.path.join(folder, 'plan_meta.json'), meta_out)
    with contextlib.suppress(FileNotFoundError):
        os.remove(os.path.join(folder, 'projected_ctl.png'))   # drawn before plan builder 1.29: out of date from now on
    return rows, meta_out


def generate(paths, folder, meta, start, run_dir, hist, as_of, gap_days, ctl0, atl0, goal, extra_events=(), dates=None):
    evs, problems = events_mod.read(paths)
    if problems:
        raise DataError(f'events.csv has {len(problems)} problem(s):', problems)
    evs = evs + [e for e in extra_events if all(x['id'] != e['id'] for x in evs)]
    event = pick_event(evs, meta['goal'].get('event_id'), start)
    demand.require_supported(event)
    prof = demand.profile(event)
    evs = [e for e in evs if not (e['type'] == 'race' and e.get('status') == 'dns')]   # withdrawn: not planned for
    sports = meta.get('sports') or [prof['sport']]
    if prof['sport'] not in sports:
        sports = [prof['sport']] + sports
    run = runs.Run(run_dir)
    acts = run.rows('activities')
    # rebuilt from a later week (tl plan rebuild, ADR 0063): its targets start from the fitness actually trained to
    # then, and the weeks before it keep their targets and sessions
    rf = date.fromisoformat(meta['rebuilt_from']) if meta.get('rebuilt_from') else None
    rf = rf if rf and rf > start else None
    ctl_s, atl_s = ctl0, atl0
    if rf:
        _, _, _, as_of, _, ctl_s, atl_s = starting_state(paths, meta, rf)
    planned = planned_between(paths, as_of, rf or start)   # a session in it counts as recent training, as a done one does
    acts = acts + [dict(start=str(d), sport=s['sport'], hours=s['hours']) for d, ss in planned.items() for s in ss]
    state = dict(ctl=ctl_s, atl=atl_s, **recent(acts, max([as_of, *planned])))
    th = {**run.metrics.get('thresholds', {}), **meta['working_values']}
    avail = read_availability(folder, your_time.read_checked(paths) if dates is None else dates)
    st = None
    if meta['strength']:
        st = dict(meta['strength'], profile=strength_mod.profile_for(prof['discipline']),
                  maxes=config.strength_history(paths))
    plan = periodise.targets(rf or start, event, prof, meta['approach'], meta['weekly_hours'], sports, state, avail,
                             meta['long_day'], evs, run_minimum=meta['run_minimum'], strength=st, origin=start,
                             set_weeks=meta['weeks'])
    early_targets, early_sessions = _before(folder, start, rf, plan) if rf else ([], [])
    levels = _levels(early_targets, early_sessions, place.START_LEVEL.get(meta['approach'], 3))
    rows = early_targets + [[w['week'], w['start'], w['phase'], int(w['recovery']), s, sp['hours'], sp['long_h']]
            + [sp['zones'].get(z, 0) for z in demand.ZONES] + [sp['tss'], w['ctl_end'], '; '.join(w['limits'])]
            for w in plan['weeks'] for s, sp in w['sports'].items()]
    files.write_csv(os.path.join(folder, 'plan_targets.csv'), TARGET_COLUMNS, rows)
    phases: list[Any] = []
    for w in _weeks_of(early_targets) + plan['weeks']:
        if not phases or phases[-1]['phase'] != w['phase']:
            phases.append(dict(phase=w['phase'], start=w['start'], weeks=[w['week'], w['week']]))
        phases[-1]['weeks'][1] = w['week']
    decisions = dict(
        plan_version=PLAN_VERSION, mode='generate', run=os.path.basename(run_dir), start=str(start), gap_days=gap_days,
        event={k: event.get(k) for k in ('id', 'name', 'start', 'end', 'priority', 'sport', 'distance_km', 'elevation_m',
                                         'duration_h', 'target')},
        profile={k: v for k, v in prof.items() if k != 'dist'}, distribution=prof['dist'],
        approach=meta['approach'], weekly_hours=meta['weekly_hours'], sports=sports, long_day=meta['long_day'],
        run_minimum=meta['run_minimum'] and prof['sport'] != 'run',
        strength=dict(st, maxes=len(st['maxes'])) if st else None,
        **({'assumes': dict(days=len(planned), hours=round(sum(s['hours'] for ss in planned.values() for s in ss), 1))} if planned else {}),
        state=dict(state, ctl=round(ctl_s, 1), atl=round(atl_s, 1)), rebuilt_from=str(rf) if rf else None,
        zones={s: demand.zone_table(s, th) for s in sports if s in ('bike', 'run')},
        phases=phases, summary=plan['summary'], decisions=plan['decisions'], weeks=plan['weeks'])
    # sessions: placed on days, checked, then projected as any plan is
    pinned = read_pinned(folder, rf or start, th.get('zone_limits'))
    sessions, placing = place.plan_weeks(plan, prof, event, evs, avail, th, meta['approach'], meta['max_key_sessions'],
                                         meta['long_day'], pinned, state, strength=st, levels=levels,
                                         skipped=read_skipped(meta))
    if st:
        placing += strength_notes(sessions, st['maxes'])
    sessions, guarding = guard.check(sessions, plan, state, meta['weekly_hours'], evs, th)
    srows = [[s['week'], s['phase'], periodise.DAYS[s['date'].weekday()], s['slot'], str(s['date']), s['sport'], s['name'],
              s['hours'], s['planned_tss'], int(bool(s.get('key'))), s.get('template', ''), s.get('structure', ''),
              workout.encode(s.get('steps')), int(bool(s.get('pinned'))), s.get('why', '')] for s in sessions]
    files.write_csv(os.path.join(folder, 'sessions.csv'), SESSION_COLUMNS, early_sessions + srows)
    sched, meta_out = schedule(folder, meta, start, run_dir, hist, gap_days, ctl0, atl0, goal,
                               built_on=os.path.basename(run_dir))
    weeks_out = meta_out['weeks']
    checks: list[Any] = []
    if prof['chosen_by'].startswith('guessed') and event.get('type') == 'race':
        checks.append(dict(week=None, rule='race_type', severity='warn', message=f"{event['name']} is planned as "
                           f"{prof['discipline'].replace('_', ' ')}, {prof['chosen_by']}. If it is something else, give the event a "
                           'discipline and rebuild.'))
    guard.ramp(weeks_out, periodise.APPROACHES[meta['approach']][0], ctl0, checks,
               {s['week'] for s in sessions if s['template'] == 'race'})
    goal_date = projection.goal_date(sched, goal)
    decisions['decisions'] = periodise.merged(
        [dict(d, week=w) for d in plan['decisions'] for w in (d['weeks'] or [None])] + placing + guarding + checks)
    decisions['summary'] = dict(plan['summary'], sessions=len(sessions), ctl_at_event=_ctl_on(sched, event['start']),
                                key_sessions=sum(1 for s in sessions if s.get('key') and s['template'] != 'race'),
                                pinned=len(pinned))
    files.write_json(os.path.join(folder, 'plan_decisions.json'), decisions)
    return srows, dict(decisions, goal=goal, goal_date=goal_date, start_ctl=ctl0, sessions=[_brief(s) for s in sessions],
                       plan_weeks=weeks_out,
                       out=os.path.join(folder, 'sessions.csv'))


def _before(folder, start, rf, plan):
    """A plan rebuilt from the Monday rf: (its plan_targets.csv rows and sessions.csv rows before rf, as written), and
    the new targets' weeks numbered on from them."""
    path = os.path.join(folder, 'plan_targets.csv')
    targets = [r for r in files.read_csv(path) if r.get('start', '') < str(rf)] if os.path.exists(path) else []
    path = os.path.join(folder, 'sessions.csv')
    sessions = [r for r in files.read_csv(path) if r.get('date', '') < str(rf)] if os.path.exists(path) else []
    shift = (rf - start).days // 7
    for w in plan['weeks']:
        w['week'] += shift
    for w in plan.get('layout') or []:   # its own dicts, numbered as the weeks were
        w['week'] += shift
    for d in plan['decisions']:
        d['weeks'] = [x + shift for x in d.get('weeks') or []]
    return ([[r.get(c, '') for c in TARGET_COLUMNS] for r in targets],
            [[r.get(c, '') for c in SESSION_COLUMNS] for r in sessions])


def _levels(target_rows, session_rows, start_level):
    """{key family: level} the key sessions of the weeks kept before a rebuild reached: one up for each in a load
    week, as place.py raised them when it placed them."""
    recovery = {r[0] for r in target_rows if str(r[3]) == '1'}
    out: dict[str, int] = {}
    at = {c: SESSION_COLUMNS.index(c) for c in ('week', 'key', 'template')}
    for r in session_rows:
        fam = library.KEYS.get(r[at['template']], {}).get('family') or _long_family(r[at['template']])
        if fam and str(r[at['key']]) == '1' and r[at['week']] not in recovery:
            out[fam] = min(10, out.get(fam, start_level) + 1)
    return out


def _long_family(template):
    """The key family whose work a long session holds (library.long_with_work), or None."""
    fam = template.partition('_long_')[2]
    return fam if any(t['family'] == fam for t in library.KEYS.values()) else None


def _weeks_of(target_rows):
    """plan_targets rows (lists, TARGET_COLUMNS order) -> one {week, start, phase} a week, for the phases."""
    out: list[Any] = []
    for r in target_rows:
        if not out or out[-1]['week'] != int(r[0]):
            out.append(dict(week=int(r[0]), start=r[1], phase=r[2]))
    return out


def strength_notes(sessions, maxes):
    """Decisions about the strength sessions' loads: lifts prescribed by % of a max the athlete hasn't recorded, and
    maxes older than 12 weeks (ADR 0035)."""
    out, missing, old = [], set(), set()
    for s in sessions:
        for step in s.get('steps') or ():
            if step[0] != 'exercise' or not step[1].get('pct'):
                continue
            ex = step[1]['e']
            kg, _ = strength_mod.max_on(maxes, ex, s['date'])
            if not kg:
                missing.add(ex)
            elif strength_mod.stale(maxes, ex, s['date']):
                old.add(ex)
    if missing:
        out.append(dict(week=None, rule='strength_max', severity='info', message=(
            'Strength loads are by reps in reserve (RIR); record a max to see kilograms too: tl strength set '
            + ' '.join(f'{e}=<kg or reps x kg>' for e in sorted(missing)[:3]) + '.')))
    if old:
        out.append(dict(week=None, rule='strength_max', severity='info', message=(
            f"Your max for {', '.join(sorted(old))} is over 12 weeks old by then: the kilograms are about; re-estimate it "
            'from a recent set (tl strength set <exercise>=<reps>x<kg>).')))
    return out


def _ctl_on(sched, day):
    return next((r[7] for r in sched if str(r[2]) == day), sched[-1][7])


def _brief(s):
    return dict(date=str(s['date']), week=s['week'], slot=s['slot'], sport=s['sport'], name=s['name'], hours=s['hours'],
                planned_tss=s['planned_tss'], key=bool(s.get('key')), structure=s.get('structure', ''), why=s.get('why', ''))


def read_pinned(folder, start, limits=None):
    """The pinned rows of a generated sessions.csv, to keep on regenerating. A hand-written sessions.csv (no template
    column) is refused rather than replaced."""
    path = os.path.join(folder, 'sessions.csv')
    if not os.path.exists(path):
        return []
    _, rows, lines = files.read_user_csv(path)
    if rows and 'template' not in rows[0]:
        raise DataError(f'{path} was written by hand (no template column); "mode": "generate" would replace it. Move it '
                        'out of the folder, or start a new plan folder.')
    out = []
    for n, r in zip(lines, rows):
        if (r.get('pinned') or '').strip() not in ('1', 'yes', 'true'):
            continue
        try:
            d = date.fromisoformat(r['date'])
            hours, tss = float(r['hours'] or 0), float(r['planned_tss'] or 0)
        except (KeyError, ValueError):
            raise DataError(f'sessions.csv line {n}: a pinned row needs date (YYYY-MM-DD), hours and planned_tss.')
        if not (0 <= hours < 1000 and 0 <= tss < 100000):
            raise DataError(f"sessions.csv line {n}: hours and planned_tss can't be negative")
        if d < start:
            continue
        sport, steps = r.get('sport') or 'bike', workout.decode(r.get('steps'), f'sessions.csv line {n}')
        out.append(dict(date=d, slot=int(r.get('slot') or 1), sport=sport, name=r['session'],
                        hours=hours, planned_tss=round(tss), key=(r.get('key') or '') in ('1', 'yes', 'true'),
                        template=r.get('template') or 'pinned', family='pinned', structure=zones.fast_first(r.get('structure')),
                        zones=library.zone_minutes(sport, steps, limits), steps=steps, why=r.get('why') or ''))
    return out


def read_skipped(meta):
    """plan.json skipped (ADR 0066) as place.plan_weeks takes it."""
    return [dict(date=date.fromisoformat(g['date']), sport=g['sport'], hours=float(g.get('hours') or 0),
                 zones=g.get('zones') or {}, key=bool(g.get('key')), long=bool(g.get('long')),
                 strength=bool(g.get('strength'))) for g in meta['skipped']]


def pick_event(evs, event_id, start):
    """The goal: plan.json goal.event_id, else the first A race on or after the plan's start."""
    if event_id:
        e = next((e for e in evs if e['id'] == event_id), None)
        if not e:
            raise DataError(f'plan.json goal.event_id {event_id!r} is not in events.csv (tl events lists the ids).')
        if e['type'] not in ('race', 'test'):   # a test as the goal: "raise my FTP" (ADR 0035)
            raise DataError(f"plan.json goal.event_id {event_id!r} is a {e['type']}, not a race or a test.")
        if e.get('status') == 'dns':
            raise DataError(f"You have withdrawn from the plan's goal, {e['name']} (status dns in events.csv): choose another.")
        return e
    races = sorted((e for e in evs if e['type'] == 'race' and e['priority'] == 'A' and e['start'] >= str(start)
                    and e.get('status') != 'dns'),
                   key=lambda e: e['start'])
    if not races:
        raise DataError('No A race on or after the plan\'s start in events.csv: add one (type race, priority A) or set '
                        'plan.json goal.event_id.')
    return races[0]


def recent(acts, as_of):
    """From activities.csv: average weekly hours per sport group over the 28 days to as_of, and each group's longest
    session in the 30 days to as_of (hours)."""
    hours: dict[Any, Any] = {}
    longest: dict[Any, Any] = {}
    for a in acts:
        d = datetime.strptime(a['start'][:10], '%Y-%m-%d').date()
        h = float(a['hours'] or 0)
        if as_of - timedelta(days=27) <= d <= as_of:
            hours[a['sport']] = hours.get(a['sport'], 0) + h / 4
        if as_of - timedelta(days=29) <= d <= as_of:
            longest[a['sport']] = max(longest.get(a['sport'], 0), h)
    return dict(hours_4wk={k: round(v, 2) for k, v in hours.items()}, longest_30d={k: round(v, 2) for k, v in longest.items()})


def read_availability(folder, dates=None):
    """availability.csv in the plan folder, if any: {Mon..Sun or YYYY-MM-DD: dict(max_h, sport, slots, indoor)},
    with your time's dates over it (dates: {YYYY-MM-DD: dict(max_h, sport, slots)}, ADR 0064)."""
    path = os.path.join(folder, 'availability.csv')
    out = {}
    if os.path.exists(path):
        _, rows, lines = files.read_user_csv(path)
        out = periodise.parse_availability(rows, lines)
    for d, v in (dates or {}).items():
        out[d] = dict(max_h=float(v['max_h']), sport=v.get('sport') or 'any', slots=int(v.get('slots') or 2), indoor=False)
    return out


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
        raise DataError(f'No plan.json in {folder} (start from examples/plan/).', code='not_found')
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
    for k in ('ended', 'rebuilt_from'):   # the last day of a plan another replaced; the Monday it was rebuilt from
        if meta.get(k) is not None:
            try:
                date.fromisoformat(str(meta[k]))
            except ValueError:
                problems.append(f'{k}: expected a date "YYYY-MM-DD", got {meta[k]!r}')
    meta['working_values'], bad = thr.working(meta)
    problems += bad
    problems += check_generate_keys(meta)
    if problems:
        raise DataError(f'plan.json has {len(problems)} problem(s):', problems)
    return meta


MAX_WEEK_H = 40


def _is_day(v, monday=False):
    try:
        d = date.fromisoformat(v)
    except (TypeError, ValueError):
        return False
    return str(d) == v and not (monday and d.weekday())


def _check_weeks(meta):
    """plan.json weeks: {"2027-01-04": {"hours": 7, "easy": true}}, either part alone too (ADR 0066)."""
    weeks, problems = meta.get('weeks') or {}, []
    if not isinstance(weeks, dict):
        problems.append(f'weeks: {{"2027-01-04": {{"hours": 7, "easy": true}}}}, got {weeks!r}')
        weeks = {}
    for k, v in weeks.items():
        h = v.get('hours') if isinstance(v, dict) else None
        if not _is_day(k, monday=True):
            problems.append(f'weeks: {k!r} is not a Monday (YYYY-MM-DD)')
        elif not isinstance(v, dict) or v.get('easy') not in (None, True, False) or h is not None and (
                isinstance(h, bool) or not isinstance(h, (int, float)) or not 0 <= h <= MAX_WEEK_H):
            problems.append(f'weeks.{k}: {{"hours": 0 to {MAX_WEEK_H}, "easy": true or false}}, got {v!r}')
    meta['weeks'] = {} if problems else weeks
    return problems


def _check_skipped(meta):
    """plan.json skipped: [{date, sport, session, hours, key, long, strength, zones}]."""
    rows = meta.get('skipped') or []
    num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v < 100000
    ok = isinstance(rows, list) and all(
        isinstance(g, dict) and _is_day(g.get('date')) and g.get('sport') in schema.GROUPS and num(g.get('hours') or 0)
        and isinstance(g.get('zones') or {}, dict) and all(num(x) for x in (g.get('zones') or {}).values()) for g in rows)
    meta['skipped'] = rows if ok else []
    return [] if ok else ['skipped: the sessions tl plan skip took out, each {"date": "YYYY-MM-DD", "sport", "hours", ...}']


def check_generate_keys(meta):
    """mode, and for "generate": goal {event_id, ctl}, approach, weekly_hours {min, max}, sports, long_day, run_minimum,
    strength ({"sessions": "auto" or 0-2, "equipment": "bodyweight" | "dumbbells" | "gym"}, or false), weeks ({a
    Monday: {hours, easy}}: weeks you set) and skipped (sessions you took out; tl plan skip writes it). Fills in the
    defaults. Returns problems."""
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
    if not isinstance(meta['approach'], str) or meta['approach'] not in periodise.APPROACHES:
        problems.append(f"approach: one of {', '.join(periodise.APPROACHES)}, got {meta['approach']!r}")
    meta['max_key_sessions'] = meta.get('max_key_sessions', 2 if meta['approach'] == 'conservative' else 3)
    if not isinstance(meta['max_key_sessions'], int) or isinstance(meta['max_key_sessions'], bool) \
            or not 0 <= meta['max_key_sessions'] <= 4:
        problems.append(f"max_key_sessions: a whole number 0-4 (hard sessions a week), got {meta['max_key_sessions']!r}")
        meta['max_key_sessions'] = 3
    meta['long_day'] = meta.get('long_day') or 'Sat'
    if meta['long_day'] not in periodise.DAYS:
        problems.append(f"long_day: one of {', '.join(periodise.DAYS)}, got {meta['long_day']!r}")
    meta['run_minimum'] = meta.get('run_minimum', True)
    if not isinstance(meta['run_minimum'], bool):
        problems.append(f"run_minimum: true (a minimum of easy running, ADR 0031) or false, got {meta['run_minimum']!r}")
        meta['run_minimum'] = True
    st = meta.get('strength', {})
    if st is False:
        meta['strength'] = None
    elif not isinstance(st, dict):
        problems.append(f'strength: {{"sessions": "auto", "equipment": "dumbbells"}} or false, got {st!r}')
        meta['strength'] = None
    else:
        sessions, equip = st.get('sessions', 'auto'), st.get('equipment', 'dumbbells')
        if sessions != 'auto' and (not isinstance(sessions, int) or isinstance(sessions, bool) or not 0 <= sessions <= 2):
            problems.append(f'strength.sessions: "auto" or 0, 1 or 2 a week, got {sessions!r}')
            sessions = 'auto'
        if equip not in strength_mod.EQUIPMENT:
            problems.append(f"strength.equipment: one of {', '.join(strength_mod.EQUIPMENT)}, got {equip!r}")
            equip = 'dumbbells'
        meta['strength'] = dict(sessions=sessions, equipment=equip) if sessions != 0 else None
    sports = meta.get('sports') or []
    if not isinstance(sports, list) or any(x not in schema.GROUPS for x in sports):
        problems.append(f"sports: a list of {', '.join(schema.GROUPS)}, got {meta.get('sports')!r}")
    problems += _check_weeks(meta) + _check_skipped(meta)
    wh = meta.get('weekly_hours')
    num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v >= 0
    if meta['mode'] == 'generate':
        if not isinstance(wh, dict) or not num(wh.get('max')) or not wh.get('max'):
            problems.append('weekly_hours: required for "generate", e.g. {"min": 6, "max": 10} (hours a week; max is the '
                            'most the plan will ask for)')
        elif wh.get('min') is not None and (not num(wh['min']) or wh['min'] > wh['max']):
            problems.append(f"weekly_hours.min: a number no bigger than max, got {wh['min']!r}")
    return problems
