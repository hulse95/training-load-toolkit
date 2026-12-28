"""Read-only questions about the athlete's data, for any front-end (ADR 0028): today, activities, fitness, weeks,
the plan, events and thresholds. Each returns a plain dict of the latest analysis run's numbers (and the plan
folder's), never raw samples or GPS, and a date range is capped at MAX_DAYS so an answer stays a summary.

Dates are date objects (front-ends parse words such as "today" with ops/dates.py first).
"""
import os
from datetime import date, timedelta

from trainingload.analysis import runs
from trainingload.dashboard import build as dashboard, plan_files
from trainingload.ops import plan as op_plan, plan_base
from trainingload.domain import intervals as intervals_mod, platforms
from trainingload.domain.readiness import assess
from trainingload.ingestion import samples
from trainingload.athlete import config, config_checks, events as events_mod, race_details, routes
from trainingload.platform import clock, files, plan_folders
from trainingload.platform.errors import DataError
from trainingload.plan import build as plan_build, revise, strength as strength_mod, workout

MAX_DAYS = 400
MAX_ACTIVITIES = 300


def _range(start, end, default_days, today):
    end = end or today
    try:
        start = start or end - timedelta(days=default_days - 1)
    except OverflowError:   # an end in year 1: nothing before it
        raise DataError(f'{end} is too early: the calendar starts on 0001-01-01.') from None
    if end < start:
        raise DataError(f'The range ends ({end}) before it starts ({start}).')
    if (end - start).days + 1 > MAX_DAYS:
        raise DataError(f'Ask for at most {MAX_DAYS} days at a time ({start} to {end} is {(end - start).days + 1}).')
    return start, end


def _num(v, nd=2):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return round(x, nd)


def run_summary(run):
    """The numbers that matter today, from one run folder (as the dashboard computes them)."""
    r = runs.Run(run)
    m, cfg = r.metrics, r.config
    signals, level, verdict, advice, zone = assess(m, cfg, dashboard.read_run(run)['rhr'])
    n = m['now']
    return dict(run=r.name, as_of=m['as_of'],
                readiness=dict(level=level, verdict=verdict, advice=advice, signals=signals),
                ctl=n['ctl'], atl=n['atl'], tsb=n['tsb'], form_zone=zone,
                goal_ctl=cfg['goal']['ctl'], gap_to_goal_ctl=m['gap_to_goal_ctl'],
                next_race=(m.get('races') or {}).get('next'), next_a_race=(m.get('races') or {}).get('next_a'))


def clashes(paths, run, today):
    """[(date, session with its clash)] of the plans in force from today on (plan_files.mark_clashes). Readiness counts
    only on the day it was analysed for."""
    r = runs.Run(run)
    level = assess(r.metrics, r.config, dashboard.read_run(run)['rhr'])[1] if r.metrics['as_of'] == str(today) else 'neutral'
    events, out = dashboard.actions_mod.with_limits(paths, dashboard.read_events(run, r.config)), []
    now = dashboard.find_plan(paths, today)
    plans = [i for i in [dashboard.read_plan(now, today, r.config['goal']['ctl'])[1] if now else None,
                         *dashboard.later_plans(paths, today, now, r.config['goal']['ctl'])] if i]
    for n, info in enumerate(plans):
        if n == 0 and now:
            dashboard.mark_done(now, info['sessions'], today, r.done(), r.zones())
        until = plans[n + 1]['from'] if n + 1 < len(plans) else '9999'
        dashboard.mark_clashes(info['sessions'], today, level, events)
        out += [(date.fromisoformat(d), s) for d, ss in sorted(info['sessions'].items()) if info.get('from', '') <= d < until
                for s in ss if s.get('clash')]
    return out


def outlook(paths, run, today):
    """How likely the plan in force makes its goal, and what it leaves out (plan_files.outlook), or None without a plan."""
    r, now = runs.Run(run), dashboard.find_plan(paths, today)
    rows, info = dashboard.read_plan(now, today, r.config['goal']['ctl']) if now else ([], None)
    return plan_files.outlook(paths, now, rows, info, r.metrics['thresholds'], r.config['goal'], today) if info else None


def today(paths, today=None):
    """Readiness and its signals, fitness (CTL), fatigue (ATL), form (TSB), the goal, the next race, the last
    session, all as of the latest analysis, and the plan's sessions for today and tomorrow themselves."""
    today = today or clock.today(paths)
    run = runs.latest(paths)
    s = run_summary(run.folder)
    m = run.metrics
    s['last_session'] = m.get('last_session')
    s['last_28_days'] = m.get('last_28d')
    s['today'] = str(today)
    s['planned'] = plan(paths, today, today + timedelta(days=1), today=today)['sessions']
    marked = {(str(d), x['slot']): x['clash']['text'] for d, x in clashes(paths, run.folder, today)}
    for x in s['planned']:   # what readiness or an event says about it
        if (x['date'], x['slot']) in marked:
            x['clash'] = marked[x['date'], x['slot']]
    old = (today - date.fromisoformat(s['as_of'])).days
    s['note'] = ('Numbers are from the latest analysis, as of ' + s['as_of']
                 + (f', {old} day(s) ago: readiness and form are for then, not today; a refresh updates them' if old > 0 else '')
                 + '. Coaching guidance, not medical advice.')
    return s


def zones_of(in_zones, uid):
    """{'zones': {basis, minutes in each}} of a session, from Run.zones(); {} for one without."""
    z = in_zones.get(uid)
    return dict(zones=dict(basis=z['basis'], minutes={k: round(v) for k, v in z['minutes'].items()})) if z else {}


def activities(paths, start=None, end=None, sport=None, today=None):
    """Sessions between two dates (default: the last 28 days), newest first: when, what, how long and hard."""
    run = runs.latest(paths)
    start, end = _range(start, end, 28, today or clock.today(paths))
    out, in_zones = [], run.zones()
    for a in run.rows('activities'):
        d = a['start'][:10]
        if not (str(start) <= d <= str(end)) or (sport and a['sport'] != sport):
            continue
        out.append(dict(uid=a['uid'], start=a['start'], name=a['name'], sport=a['sport'], type=a['type'],
                        hours=_num(a['hours']), km=_num(a['km'], 1), elevation_m=_num(a['elev_m'], 0),
                        tss=_num(a['tss'], 0), np_w=_num(a['np'], 0), avg_hr=_num(a['avg_hr'], 0),
                        intensity_factor=_num(a['if']), race=bool(a.get('race')), tss_method=a.get('tss_method'),
                        rated_effort=_num(a.get('rated_effort')), rated_feel=_num(a.get('rated_feel'), 0),
                        rated_source=a.get('rated_source') or None,
                        corrected=(a.get('corrected') or '').split(),
                        **zones_of(in_zones, a['uid'])))
    out.sort(key=lambda a: a['start'], reverse=True)
    return dict(as_of=run.metrics['as_of'], start=str(start), end=str(end), sport=sport, count=len(out), truncated=len(out) > MAX_ACTIVITIES,
                activities=out[:MAX_ACTIVITIES])


def fitness(paths, start=None, end=None, today=None):
    """Day by day (default: the last 42 days): TSS, fitness (CTL), fatigue (ATL), form (TSB) and hours."""
    run = runs.latest(paths)
    start, end = _range(start, end, 42, today or clock.today(paths))
    days = [dict(date=r['date'], tss=_num(r['tss'], 0), ctl=_num(r['ctl_fitness'], 1), atl=_num(r['atl_fatigue'], 1),
                 tsb=_num(r['tsb_form'], 1), hours=_num(r['hours']))
            for r in run.rows('daily') if str(start) <= r['date'] <= str(end)]
    return dict(as_of=run.metrics['as_of'], start=str(start), end=str(end), days=days)


def weeks(paths, start=None, end=None, today=None):
    """Monday-weeks (default: the last 12): sessions, hours and distance by sport, TSS, CTL at the week's end."""
    run = runs.latest(paths)
    start, end = _range(start, end, 84, today or clock.today(paths))
    keep = ('week_start', 'activities', 'hours', 'tss', 'ctl_end_of_week', 'bike_hours', 'bike_km', 'run_hours',
            'run_km', 'swim_hours', 'swim_km', 'low_hours', 'low_km', 'other_hours', 'other_km')
    out = [{k: (_num(r[k], 1) if k != 'week_start' else r[k]) for k in keep if k in r}
           for r in run.rows('weekly') if str(start - timedelta(days=6)) <= r['week_start'] <= str(end)]
    return dict(as_of=run.metrics['as_of'], start=str(start), end=str(end), weeks=out)


def plan(paths, start=None, end=None, today=None):
    """The plan in force between two dates (default: this Monday to the Sunday after next): each session with its
    structure and why, the projected CTL, and the activities done on past days."""
    today = today or clock.today(paths)
    folder = revise.find_plan(paths, today)
    if not folder:
        return dict(plan=None, sessions=[], note='No plan in force: tl plan new makes one.')
    monday = today - timedelta(days=today.weekday())
    if not start:   # only an end, before this week: the two weeks up to it
        start = monday if not end or end >= monday else end - timedelta(days=13)
    start, end = _range(start, end or max(monday, start) + timedelta(days=13), 14, today)
    meta = plan_build.read_plan_json(folder)
    p_start = date.fromisoformat(meta['start'])
    limits = (runs.latest(paths).metrics.get('thresholds') or {}).get('zone_limits') if runs.latest_run(paths) else None
    rows = [revise.normalise(r, p_start, meta, limits) for r in files.read_csv(os.path.join(folder, 'sessions.csv'))]
    sched = {r['date']: r for r in files.read_csv(os.path.join(folder, 'plan_schedule.csv'))}
    sessions = [dict(date=str(s['date']), day=s['day'], slot=s['slot'], sport=s['sport'], session=s['session'],
                     hours=round(s['hours'], 2), planned_tss=round(s['planned_tss'] or 0), key=bool(s['key']),
                     structure=s['structure'] or None, why=s['why'] or None,
                     phase=(sched.get(str(s['date'])) or {}).get('phase'))
                for s in rows if start <= s['date'] <= end]
    sessions.sort(key=lambda s: (s['date'], s['slot']))
    past = activities(paths, start, min(end, today), today=today) if start <= today else dict(as_of=None, activities=[])
    dates_ = sorted(sched)
    return dict(plan=dict(folder=os.path.basename(folder), start=meta['start'], end=dates_[-1] if dates_ else None,
                          mode=meta.get('mode'), approach=meta.get('approach'), working=meta.get('working') or {},
                          goal_event_id=(meta.get('goal') or {}).get('event_id')),
                start=str(start), end=str(end), as_of=past['as_of'], sessions=sessions,
                projected_ctl={d: _num(r.get('projected_ctl'), 1) for d, r in sched.items() if str(start) <= d <= str(end)},
                done=[dict(start=a['start'], sport=a['sport'], name=a['name'], hours=a['hours'], tss=a['tss']) for a in past['activities']])


def events(paths):
    """Every event in events.csv: id, name, dates, type, race details, limits and routes, and any problems in the file."""
    evs, problems = events_mod.read(paths)
    keep = ('id', 'name', 'start', 'end', 'type', 'priority', 'sport', 'discipline', 'distance_km', 'elevation_m',
            'duration_h', 'target', 'result', 'status', 'limits', 'timezone', 'notes', 'expected_temp_c', *race_details.COLUMNS)
    out = [{k: e[k] for k in keep if e.get(k) not in (None, '')} for e in evs]
    for e in out:
        held = [{k: r.get(k) for k in ('name', 'km', 'up_m', 'down_m', 'lowest_m', 'highest_m')} for r in routes.read(paths, e['id'])]
        if held:
            e['routes'] = held
    return dict(events=out, problems=problems)


def thresholds(paths):
    """The thresholds in force (and where each came from) and the dated values recorded in config.json."""
    m = runs.latest(paths).metrics
    th = m.get('thresholds') or {}
    current = {k: th.get(k) for k in config_checks.THRESHOLD_FIELDS if th.get(k) is not None}
    hist = (config.raw(paths).get('thresholds') or {}).get('history') or []
    return dict(as_of=m['as_of'], current=current, sources=th.get('sources') or {}, recorded=hist,
                units=dict(ftp_w='W', lthr='bpm', resting_hr='bpm', run_ftp_w='W', run_lthr='bpm',
                           run_threshold_pace='seconds per km', swim_css='seconds per 100 m'))


def strength(paths, today=None, every=False):
    """The exercises a max can be recorded for (id, name, equipment) with the max in force, and the recorded history.
    every: the others too, which a strength session can also have (takes_max false)."""
    hist = config.strength_history(paths)
    day = today or clock.today(paths)
    out = []
    for k, v in strength_mod.EXERCISES.items():
        takes_max = v['load'] in ('max', 'added')
        if takes_max or every:
            kg, frm = strength_mod.max_on(hist, k, day) if takes_max else (None, None)
            out.append(dict(id=k, name=v['name'], equipment=v['equipment'], max=kg, since=frm,
                            **({'takes_max': takes_max} if every else {})))
    return dict(exercises=out, recorded=hist)


def your_time(paths, today=None):
    """The days marked from today (ADR 0064), and the events that limit days from today."""
    from trainingload.ops import availability as op_availability
    return op_availability.listing(paths, today or clock.today(paths))


def exports(paths, today=None):
    """What to do to get your history out of each platform as a file, for Import on the dashboard."""
    return dict(platforms=platforms.exports(), files=platforms.FILES)


def workouts(paths, today=None):
    """The written steps of the planned sessions from today, as text to edit (plan/workout.text, ADR 0068): {day: {slot:
    text}}, the plan holding each day as the calendar shows it. A session without any is left out."""
    today = today or clock.today(paths)
    out: dict[str, dict] = {}
    plans = plan_folders.ahead(paths, today)
    starts = [os.path.basename(f)[:10].replace('_', '-') for f in plans[1:]] + ['9999-12-31']
    for folder, until in zip(plans, starts):
        path = os.path.join(folder, 'sessions.csv')
        for r in files.read_csv(path) if os.path.exists(path) else []:
            if str(today) <= (r.get('date') or '') < until and (text := workout.text(workout.decode(r.get('steps')))):
                out.setdefault(r['date'], {})[r.get('slot') or '1'] = text
    return dict(workouts=out)


def intervals(paths, uid, day, slot=1, today=None):
    """Each hard effort of a planned session, as the activity that was it has them (domain/intervals.py, ADR 0078):
    {intervals: measure()'s, or None with why}. day, slot: the session in the plan in force."""
    run = runs.latest(paths)
    row = next((a for a in run.rows('activities') if a['uid'] == uid), None)
    if row is None:
        raise DataError(f'No activity {uid!r} in the latest analysis.', code='not_found')
    folder = revise.find_plan(paths, today or clock.today(paths))
    path = os.path.join(folder, 'sessions.csv') if folder else ''
    s = next((r for r in (files.read_csv(path) if os.path.exists(path) else [])
              if r.get('date') == str(day) and (r.get('slot') or '1') == str(slot)), None)
    steps = workout.decode(s.get('steps')) if s else None
    if not s or not steps:
        return dict(intervals=None, why='The planned session has no steps to look for.')
    zone = next((z for z in run.rows('zones') if z['uid'] == uid), None)
    ch = samples.channels(paths, dict.fromkeys([uid, *(row.get('source_ids') or '').split()]))
    if not zone or not ch:
        return dict(intervals=None, why='The recording has no second-by-second data here.')
    got = intervals_mod.measure(s['sport'] or zone['sport'], steps, ch, zone['basis'], float(zone['anchor']),
                                (run.metrics.get('thresholds') or {}).get('zone_limits'))
    return dict(intervals=got, why=None if got else 'The recording is too short for its efforts, or it has none.')


def plan_settings(paths, today=None):
    """The plan in force: its folder, whether it was generated (only then does it have settings), its settings as
    plan.json has them and its availability.csv rows."""
    folder = plan_base._in_force_or_next(paths, today or clock.today(paths))
    if not folder:
        return dict(folder=None, generated=False, settings={}, availability=[])
    try:
        name, st, avail = op_plan.settings(paths, folder, today)
    except DataError:
        return dict(folder=os.path.basename(folder), generated=False, settings={}, availability=[])
    return dict(folder=name, generated=True, settings=st, availability=avail)
