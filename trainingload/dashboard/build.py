"""Build the self-contained HTML dashboard for one analysis run.

Reads only the run folder, the newest plan folder dated on or before the run's as-of date (and a summary of every
other plan folder, for the Plan page; the schedules of those that start later, for the calendar), and (for one display-only setting) the live config. All data is embedded, so the page works offline.
"""
import json, os, re
from datetime import datetime, timedelta

from trainingload.analysis import runs
from trainingload.analysis.runs import latest_run  # noqa: F401  (re-exported for the CLI)
from trainingload.dashboard import actions as actions_mod, plan_files, review as review_mod, page
from trainingload.dashboard.plan_files import DAYS, archived, from_schedule, mark_clashes, mark_done, overview as plans_overview, plan_json, plan_sessions  # noqa: F401  (DAYS re-exported)
from trainingload.domain.platforms import NAMES, label
from trainingload.domain.readiness import assess
from trainingload.domain import alcohol, dictionary, load, schema, thresholds as thr, zone_methods, zones
from trainingload.athlete import alcohol as alcohol_log, dashboard_layout, availability as your_time, config, events as events_mod, injuries as injuries_mod, lab_tests, personal_calendar, race_details, routes
from trainingload.platform import clock, files
from trainingload.platform.plan_folders import ahead, newest as find_plan
from trainingload.platform.numbers import to_float as num

DASHBOARD_VERSION = '1.97.0'   # bump with every dashboard change and add a CHANGELOG.md entry
PC_COLS = ('5s', '1min', '5min', '20min', '60min')


def read_run(run_dir):
    """The run folder's series, as the arrays the template expects."""
    rows = runs.Run(run_dir, check_format=True).rows   # a clear error for a format this toolkit doesn't read
    return dict(
        daily=[[r['date'], num(r['tss']), num(r['ctl_fitness']), num(r['atl_fatigue']), num(r['tsb_form']), num(r['hours'])]
               for r in rows('daily')],
        weekly=[[r['week_start'], num(r['hours']), num(r['bike_hours']), num(r['tss']), num(r['bike_km']), int(r['activities']),
                 by_sport(r)] for r in rows('weekly')],
        # runs before Analysis 3.8 have one curve and one EF series, both cycling
        pc=[{'name': r['window'], 'values': [num(r[k]) for k in PC_COLS], 'sport': r.get('sport') or 'bike'}
            for r in rows('power_curve')],
        ef=[[r['date'], num(r['ef']), r.get('sport') or 'bike', r.get('setting') or '', num(r.get('avg_temp_c') or ''), num(r.get('ef_cool') or '')] for r in rows('ef')],   # setting: Analysis 3.23+; the heat's: 3.54+
        hrv=[[r['date'], num(r['last_night_avg']), num(r['weekly_avg']), num(r['baseline_low']), num(r['baseline_high'])]
             for r in rows('hrv')],
        rhr=[[r['date'], num(r['resting_hr'])] for r in rows('rhr')],
        weight=[[r['date'], num(r['weight_kg'])] for r in rows('weight') if num(r['weight_kg'])],   # Analysis 3.22+
        sleep=[[r['date'], num(r['sleep_score']), num(r['total_min']), num(r['deep_min']), num(r['light_min']), num(r['rem_min']),
                num(r['awake_min']), num(r['need_min']), r['bedtime'], r['wake_time'], num(r['avg_hr']), num(r['respiration']),
                num(r['body_battery_change']), r['quality']] for r in rows('sleep')],
        recent=[dict(r, links=activity_links(r.get('source_ids', '')), **fixed(r, corrected))
                for corrected in [{a['uid']: a.get('corrected', '') for a in rows('activities')}] for r in rows('recent')],
        activities=rows('activities'),
        # time in zones (Analysis 3.44+, ADR 0072): uid -> [basis, minutes in z1 to z6]
        zones={u: [z['basis'], *(num(f'{v:g}') for v in z['minutes'].values())] for u, z in runs.Run(run_dir).zones().items()},
        # long rides (Analysis 3.53+, ADR 0086), in runs.DURABILITY_COLUMNS' order
        durability=[[r['uid'], r['date'], r['setting'], *(num(r[c]) for c in runs.DURABILITY_COLUMNS[3:])] for r in rows('durability')],
        heat=[[r['date'], num(r['warm_hours']), num(r['heat_adapted'])] for r in rows('heat')],
    )


def older(activities, recent):
    """The sessions before the recent ones, newest first, for the activity log (ADR 0060): {cols, rows}, each row a list
    without its trailing blanks, as there can be thousands. The page turns them into the shape of `recent` (data.js)."""
    have = {r.get('uid') for r in recent}
    left = [a for a in reversed(activities) if a['uid'] not in have]
    cols = [c for c in (left[0] if left else ()) if c != 'race']
    out = []
    for a in left:
        row = [a[c] for c in cols]
        while row and row[-1] == '':
            row.pop()
        out.append(row)
    return dict(cols=['group' if c == 'sport' else c for c in cols], rows=out)


def fixed(r, corrected):
    """A recent session's uid and the fields the athlete corrected (Analysis 3.21+, ADR 0036), for the table."""
    uid = (r.get('source_ids') or '').split(' ')[0]
    return dict(uid=uid, corrected=(corrected.get(uid) or '').split()) if uid else {}


def by_sport(week):
    """A weekly_summary row -> {sport group: [hours, km]} for groups with hours. Runs before Analysis 3.8 only split
    bike from the rest, which is reported as 'other'."""
    if 'run_hours' not in week:
        rest = (num(week['hours']) or 0) - (num(week['bike_hours']) or 0)
        out = {'bike': [num(week['bike_hours']), num(week['bike_km'])], 'other': [round(rest, 1), None]}
    else:
        out = {g: [num(week[f'{g}_hours']), num(week[f'{g}_km'])] for g in schema.GROUPS}
    return {g: v for g, v in out.items() if v[0]}


def activity_links(source_ids):
    """'garmin:1 strava:2' -> [{'source': 'garmin', 'url': ...}, ...] for the ids that have a web page.
    Runs before Analysis 3.5 have no source_ids, so their rows get no links."""
    out = []
    for uid in source_ids.split():
        url = schema.activity_url(uid)
        if url:
            out.append({'source': uid.partition(':')[0], 'url': url})
    return out


def read_plan(plan_dir, as_of, goal_ctl, limits=None):
    """(schedule rows, plan info), or ([], None) for a schedule with no rows (cut short: tl plan writes it again)."""
    plan = [dict(r, hours=num(r['hours']), planned_tss=num(r['planned_tss']), projected_ctl=num(r['projected_ctl']),
                 projected_tsb=num(r['projected_tsb']), week=int(r['week']))
            for r in files.read_csv(os.path.join(plan_dir, 'plan_schedule.csv'))]
    if not plan:
        return [], None
    # working thresholds: plan.json "working" / "working_ftp" (plan builder format), else a FTP0 = ... line in a
    # hand-written plan.py. Unreadable values are left out here; the plan builder reports them.
    pj = plan_json(plan_dir)
    working, _ = thr.working(pj) if isinstance(pj, dict) else ({}, [])
    ftp0 = re.search(r'FTP0\s*=\s*(\d+)', files.read_text(os.path.join(plan_dir, 'plan.py'), ''))
    if ftp0 and 'ftp_w' not in working:
        working['ftp_w'] = int(ftp0.group(1))
    upcoming = [p for p in plan if p['date'] >= str(as_of)]
    sessions = plan_sessions(plan_dir, pj, plan[0]['date'], limits) or from_schedule(plan, pj.get('sport'))
    info = dict(folder=os.path.basename(plan_dir), working_ftp=working.get('ftp_w'), working=working,
                sport=pj.get('sport') if isinstance(pj, dict) else None,
                start=plan[0]['date'], end=plan[-1]['date'], weeks=plan[-1]['week'],
                current_week=upcoming[0]['week'] if upcoming else plan[-1]['week'],
                started=plan[0]['date'] <= str(as_of), finished=plan[-1]['date'] < str(as_of),
                tests=[p for p in plan if 'test' in p['session'].lower()],
                goal_ctl_date=next((p['date'] for p in plan if (p['projected_ctl'] or 0) >= goal_ctl), None),
                sessions=sessions)
    return plan, info


def later_plans(paths, as_of, current, goal_ctl, limits=None):
    """The plans dated after the one in force, each taking over on its folder's date (ADR 0062), for the calendar:
    from (that date), its schedule rows and its info as read_plan gives them, oldest first."""
    out = []
    for folder in ahead(paths, as_of):
        if folder == current:
            continue
        rows, info = read_plan(folder, as_of, goal_ctl, limits)
        if info:
            name = os.path.basename(folder)
            out.append(dict(info, rows=rows, **{'from': f'{name[:4]}-{name[5:7]}-{name[8:10]}'},
                            name=plan_json(folder).get('name')))
    return out


def session(a, pair):
    """One of an event's sessions for the page: the activities.csv row (if the run has it) and how it was matched."""
    if not a:
        return dict(uid=pair['uid'], matched_by=pair['matched_by'], links=activity_links(pair['uid']))
    return dict(uid=a['uid'], matched_by=pair['matched_by'], start=a['start'], name=a['name'], sport=a['sport'],
                hours=num(a['hours']), km=num(a['km']), elev_m=num(a['elev_m']), tss=num(a['tss']),
                ids=a['source_ids'].split(), links=activity_links(a['source_ids']))


def capabilities(m, s):
    """Which cards have data and where it came from (the template hides cards without data)."""
    src = m.get('sources') or {}
    top = lambda d: label(max(d, key=d.get)) if d else None
    spans = src.get('spans') or {}   # Analysis 3.18+: each source's first and last date

    def by_source(name):
        """'Garmin', or for a card that mixes devices 'WHOOP Jan 2019 – Feb 2021, Garmin Mar 2024 – Dec 2026'."""
        sp = {k: v for k, v in (spans.get(name) or {}).items() if k}
        if len(sp) < 2:
            return top(src.get(name))
        mon = lambda s: datetime.strptime(s[:7], '%Y-%m').strftime('%b %Y')
        return ', '.join(f'{label(k)} {mon(a)} – {mon(b)}' for k, (a, b) in sp.items())
    hrv, sleep = s['hrv'], s['sleep']
    return dict(
        hrv=bool(hrv), hrv_band=any(r[3] is not None and r[4] is not None for r in hrv),
        hrv_band_source=label((m.get('hrv_latest') or {}).get('baseline_source')), hrv_source=by_source('hrv'),
        rhr=bool(s['rhr']), rhr_source=by_source('rhr'),
        weight=bool(s.get('weight')), weight_source=top(src.get('weight')),
        sleep=bool(sleep), sleep_source=top(src.get('sleep')), sleep_sources=by_source('sleep'), sleep_stages=any(r[3] is not None for r in sleep),
        sleep_score=any(r[1] is not None for r in sleep), sleep_need=any(r[7] for r in sleep),
        power=any(v for p in s['pc'] for v in p['values']), ef=bool(s['ef']),
        power_sports=[g for g in schema.GROUPS if any(v for p in s['pc'] if p['sport'] == g for v in p['values'])],
        ef_sports=[g for g in schema.GROUPS if any(r[2] == g for r in s['ef'])],
        activity_sources={label(k): v for k, v in (src.get('activities') or {}).items()},
        merged=src.get('cross_source_duplicates_merged', 0),
        multi_source=len(src.get('activities') or {}) > 1,
    )



def read_events(run_dir, cfg):
    """The run's events (events.csv, Analysis 3.10+), numbers parsed, each with its sessions: joined from
    event_activities.csv (event id -> uid) and activities.csv (uid -> the session), Analysis 3.11+. A 3.10 run has
    each event's uids in act_uids, so its sessions carry only their links. Older runs: config_used.json's events and
    markers, without what the data says about them."""
    run = runs.Run(run_dir)
    if not run.has('events'):
        return events_mod.merged([], events_mod.from_config(cfg))
    pairs = run.rows('event_links') if run.has('event_links') else None
    acts = {}
    if pairs:
        want = {p['uid'] for p in pairs}
        acts = {r['uid']: r for r in run.rows('activities') if r['uid'] in want}
    out = []
    for r in run.rows('events'):
        e = dict(r)
        for k in ('expected_temp_c', 'distance_km', 'elevation_m', 'days_to_go', 'ctl_before', 'atl_before', 'tsb_before', 'act_n',
                  'act_hours', 'act_km', 'act_elev_m', 'act_tss'):
            e[k] = num(e.get(k))
        if pairs is None:   # Analysis 3.10: the event's uids (and merged duplicates') in one column
            e['id'] = e.get('id') or events_mod.derived_id(e['start'], e['name'])
            e['sessions'] = [dict(uid=u, links=activity_links(u)) for u in (e.pop('act_uids', '') or '').split()]
        else:
            e['sessions'] = [session(acts.get(p['uid']), p) for p in pairs if p['event_id'] == e['id']]
        out.append(e)
    return out


def with_details(paths, cal):
    """The run's events with what a race's own columns say and its routes, neither of which a run keeps: as they are now, by id."""
    now = {e['id']: e for e in events_mod.read(paths)[0]}
    out = []
    for e in cal:
        mine = {k: now[e['id']][k] for k in race_details.COLUMNS if now[e['id']][k] not in (None, '')} if e.get('id') in now else {}
        held = routes.read(paths, e['id']) if e.get('id') in now else []
        out.append(dict(e, **mine, **(dict(routes=held) if held else {})))
    return out


def estimate_note(c):
    """A threshold tile's note when an estimate is in use, the rule and the source's own value beside it; or, for one
    shown for comparison (thresholds.compare), the source the tile's value comes from and the estimate beside it."""
    check = thr.check_text(c)
    check = f' · {check}' if check else ''
    rule = ', '.join(x for x in (c['estimate_rule'], thr.behind_text(c)) if x)   # ...from an indoor ride on <date> (ADR 0039)
    if not c.get('in_use'):
        src = f"{label(c['source'])} {c['source_value']} W · " if c.get('source_value') else ''
        return f"{src}own estimate {c['estimate']} W ({rule}){check}"
    src = f" · {label(c['source'])} {c['source_value']} W" if c.get('source_value') else ''
    return f"estimated ({rule}){src}{check}"

def chosen_events(paths):
    """The events chosen from the athlete's own calendar, for the plan calendar: not the trips, which are in events.csv,
    and nothing of the rest."""
    words = {'off': "can't train", 'limit': 'less time', 'show': 'only shown'}
    return [dict(title=c['title'], words=words[c['choice']], days=c['dates'])
            for _, c in sorted(personal_calendar.read(paths)[0].items()) if c['choice'] in words]


def _injuries(paths):
    """The injury list as the page takes it (ADR 0087): the entries, and how many lines of the file can't be read."""
    got, problems = injuries_mod.read(paths)
    return dict(list=got, problems=len(problems))


def _lab_tests(paths):
    """The lab tests as the page takes them (ADR 0096), as _injuries."""
    got, problems = lab_tests.read(paths)
    return dict(list=got, problems=len(problems))


def _alcohol(paths, signals, as_of):
    """The alcohol log as the page takes it (ADR 0116), and the line beside today's readiness, or None. Said on the page only:
    tl status and the assistant's tools, which read the same verdict, don't have it."""
    got, problems = alcohol_log.read(paths)
    return dict(list=got, problems=len(problems), note=alcohol.beside(signals, got, as_of))


def build(paths, run_dir, current=True):
    """Write <run>/dashboard.html and, for the current run, copy it to dashboard.html at the root. Returns the run's
    page path."""
    run_dir = os.path.abspath(run_dir)
    run = runs.Run(run_dir)
    m, meta, cfg = run.metrics, run.meta, run.config
    as_of = datetime.strptime(m['as_of'], '%Y-%m-%d').date()
    s = read_run(run_dir)
    # display-only setting: the run's config snapshot wins, else the live config (a rebuild picks it up without a new run)
    sleep_start = cfg.get('dashboard_sleep_start') or config.load_optional(paths).get('dashboard_sleep_start') or ''
    s['sleep'] = [r for r in s['sleep'] if r[0] >= sleep_start]   # earlier nights: movement-only tracking, not comparable

    plan_dir = find_plan(paths, as_of)
    limits = (m.get('thresholds') or {}).get('zone_limits')
    plan, plan_info = read_plan(plan_dir, as_of, cfg['goal']['ctl'], limits) if plan_dir else ([], None)
    if plan_info:
        plan_info['drift'] = mark_done(plan_dir, plan_info['sessions'], as_of, run.done(), run.zones())
    if plan_info and not plan_info['finished']:
        plan_info['outlook'] = plan_files.outlook(paths, plan_dir, plan, plan_info, m['thresholds'], cfg['goal'], as_of)
    plan_next = later_plans(paths, as_of, plan_dir, cfg['goal']['ctl'], limits)
    rules = cfg.get('readiness_rules', {})
    sig, worst, verdict, advice, zname = assess(m, cfg, s['rhr'])
    cal = with_details(paths, read_events(run_dir, cfg))
    for info in [plan_info, *plan_next]:
        if info:
            mark_clashes(info['sessions'], as_of, worst, actions_mod.with_limits(paths, cal))

    daily, pc = s['daily'], s['pc']
    wk_ago = {r[0]: r for r in daily}.get(str(as_of - timedelta(days=7)))
    tiles = dict(
        ctl=m['now']['ctl'], ctl_delta_7d=round(m['now']['ctl'] - wk_ago[2], 1) if wk_ago else None,
        atl=m['now']['atl'], atl_delta_7d=round(m['now']['atl'] - wk_ago[3], 1) if wk_ago else None,
        tsb=m['now']['tsb'], tsb_zone=zname, goal_ctl=cfg['goal']['ctl'], goal_name=cfg['goal']['name'],
        ftp_source_w=m['thresholds']['ftp_w'],
        ftp_source=label((m['thresholds'].get('sources') or {}).get('ftp_w')),
        ftp_working=plan_info['working_ftp'] if plan_info else None,
        ftp_goal=cfg['goal'].get('ftp_w'),
        # FTPs estimated: "estimated (95% of best 20 min, 90 days) · Garmin 300 W"; or compared, not used:
        # "Garmin 300 W · own estimate 290 W (...)"
        estimates={f: estimate_note(c) for f, c in (m['thresholds'].get('compared') or {}).items()
                   if f in ('ftp_w', 'run_ftp_w') and c.get('estimate') is not None
                   and (m['thresholds'].get('sources', {}).get(f) == 'estimate' or not c.get('in_use'))},
        best20_recent=next((p['values'][3] for p in pc if p['sport'] == 'bike' and p['name'].startswith('Last 28')), None),
        last28=m['last_28d'], baseline=m['baseline'],
        # today's weight (the newest weigh-in, if recent), for W/kg beside FTP (Analysis 3.22+, ADR 0037)
        weight_now=dict(zip(('date', 'kg'), (m.get('weight') or {}).get('current') or ())) or None,
    )
    hrv, rhr, sleep = s['hrv'], s['rhr'], s['sleep']
    data = dict(
        as_of=m['as_of'], caps=capabilities(m, s), model=load.MODEL,
        # where the athlete is, so the page's "today" is the server's (clock.today): home's zone, and each trip's
        zone=dict(home=clock.zone_name(paths), trips=[dict(first=str(a), last=str(b), zone=z.key) for a, b, z in clock.trips(paths)]),
        generated=clock.now().isoformat(timespec='minutes'), run=meta['run_folder'],
        analysis_version=meta['analysis_version'], dashboard_version=DASHBOARD_VERSION, extracts=meta['extracts_in_master'],
        master_sha=meta['master_activities_sha256'][:12], code_sha=(meta.get('code_sha256') or meta.get('script_sha256') or '')[:12],   # script_sha256: runs before 3.4
        tss_counts=m['tss_method_counts'], thresholds=m['thresholds'],
        # shaded spans and labelled dates come from the events; races are drawn as flags (calendar)
        events=events_mod.spans(cal), markers=events_mod.markers(cal, races=False), calendar=cal,
        race_suggestions=(m.get('races') or {}).get('suggestions') or [],
        benchmarks=m.get('benchmarks') or [],   # test events, measured alike (Analysis 3.16+)
        baseline_window=cfg['baseline_window'], goal=cfg['goal'],
        readiness=dict(verdict=verdict, advice=advice, level=worst, signals=sig),
        readiness_rules={k: v for k, v in rules.items() if not k.startswith('_')},
        tiles=tiles, daily=daily, weekly=s['weekly'], power_curve=pc, ef=s['ef'], hrv=hrv, rhr=rhr, sleep=sleep,
        zones=s['zones'], zone_names=zones.ZONE_NAMES, zone_tables=zone_methods.tables(cfg.get('zones'), m['thresholds']),
        zone_methods={ch: [[k, v['name'], bool(v.get('of'))] for k, v in x.items()] + [[zone_methods.OWN, zone_methods.OWN_NAME, False]]
                      for ch, x in zone_methods.METHODS.items()}, durability=s['durability'], heat=s['heat'], heat_now=m.get('heat'),
        weight=s['weight'], weight_summary=m.get('weight'),
        sleep_summary=m.get('sleep'),
        ef_baseline=m['baseline']['ef_median'], rhr_baseline=(m.get('rhr') or {}).get('baseline_avg'),
        # per sport (Analysis 3.8+); older runs: cycling only
        ef_info=m.get('ef') or {'bike': {'unit': 'W per bpm', 'baseline_median': m['baseline']['ef_median']}},
        sports=m.get('sports') or [{'group': 'bike', 'hours': None, 'share': 1}],
        recent=[dict(r, group=schema.sport_group(r['type'], cfg.get('sport_groups'))) for r in s['recent']],   # the last 90 days
        older=older(s['activities'], s['recent']), source_names=NAMES, activity_pages=schema.ACTIVITY_PAGES,   # the rest, for the activity log
        # what the column picker offers without a column of its own in the page (ADR 0057): field -> [type, unit, what it is]
        activity_fields={k: dictionary.COLUMNS[k] for k in (*runs.SESSION_FIELDS, *runs.SESSION_PEAKS)},
        # threshold tests and weigh-ins due (ADR 0053); runs before Analysis 3.36 have no measured, so every test is due
        actions=actions_mod.gather(paths, m, cfg, actions_mod.with_limits(paths, cal), as_of) if 'measured' in m else [],
        power_meters=m.get('power_meters'),   # two power meters on one ride (Analysis 3.38+, ADR 0054)
        review=review_mod.gather(paths, run_dir, as_of, s['recent']),   # the Data & tools tab
        plan=plan, plan_info=plan_info, plans=plans_overview(paths.plans, as_of, plan_dir, cal), plans_archived=archived(paths.plans), plan_next=plan_next,
        injuries=_injuries(paths), lab_tests=_lab_tests(paths), alcohol=_alcohol(paths, sig, as_of), vo2max=m.get('vo2max') or {},
        layout=dashboard_layout.read(paths),   # how they arranged the tiles, or None (ADR 0085)
        my_calendar=chosen_events(paths),   # only what was chosen from their own calendar (ADR 0076)
        your_time=your_time.read(paths)[0], sport_names=sorted(schema.SPORTS),   # for the Correct form under tl serve
        coverage=dict(activities=[daily[0][0] if daily else None, m['last_session']],
                      hrv=[hrv[0][0], hrv[-1][0]] if hrv else None, rhr=[rhr[0][0], rhr[-1][0]] if rhr else None,
                      sleep=[sleep[0][0], sleep[-1][0]] if sleep else None,
                      weight=[s['weight'][0][0], s['weight'][-1][0]] if s['weight'] else None),
    )
    payload = json.dumps(data, separators=(',', ':'), default=str).replace('<', '\\u003c')   # no tag or comment can start inside the script
    html = page.template().replace('/*__DATA__*/null', payload)
    out = os.path.join(run_dir, 'dashboard.html')
    files.write_text(out, html)
    if current:
        files.write_text(paths.dashboard_copy, html)
    return out
