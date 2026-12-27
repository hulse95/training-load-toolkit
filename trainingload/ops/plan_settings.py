"""A generated plan's settings, availability and single weeks, each a rebuild from today, and tl plan rebuild (ADR 0063, 0066)."""
import os
import shutil
import tempfile
from datetime import date, timedelta

from trainingload.athlete import events as events_mod
from trainingload.domain import load
from trainingload.ops import changes, result
from trainingload.ops.plan_base import _diff, _in_force_or_next, _inputs_diff, _limits, _plan, _plan_on, _thresholds, AVAIL_COLUMNS, goal_check
from trainingload.plan import build, periodise, revise
from trainingload.platform import clock, files, plan_folders
from trainingload.platform.errors import DataError


SETTING_KEYS = ('weekly_hours', 'approach', 'long_day', 'sports', 'run_minimum', 'max_key_sessions', 'strength', 'goal')

SHOWN_KEYS = SETTING_KEYS + ('weeks', 'skipped')   # what tl plan settings lists: these two have commands of their own

INPUT_FILES = ('plan.json', 'availability.csv')


def _generated(paths, folder, today):
    folder, meta, start, records, sessions = _plan(paths, folder or _in_force_or_next(paths, today), today)
    raw = files.read_json(os.path.join(folder, 'plan.json')) or {}
    if raw.get('mode') != 'generate':
        raise DataError(f'{os.path.basename(folder)} was written by hand: its settings and availability are for a '
                        'generated plan (tl plan new). Change its sessions with tl plan edit, add, move or skip.')
    if raw.get('ended'):
        raise DataError(f"{os.path.basename(folder)} ended on {raw['ended']}"
                        + (f" when {raw['replaced_by']} took over" if raw.get('replaced_by') else '')
                        + ': it is kept as it was, and not rebuilt.')
    return folder, meta, start, records, sessions, raw


def _regenerate(paths, folder, today, change_inputs, op, what, apply, dates=None, fresh=False):
    """Build the plan again from changed inputs, keeping what is before today as it was planned. change_inputs(work)
    edits plan.json / availability.csv in a scratch copy of the folder. It starts from the analysis run the plan was
    last built on, so a setting or a day changes only what it changes; fresh (tl plan rebuild): from the latest.
    dates: your time as it would be (ADR 0064). Previews from the copy; with apply the current
    files are kept as a revision (tl plan undo puts them back) and the copy's are written."""
    folder, _meta, start, records, sessions, _ = _generated(paths, folder, today)
    work = tempfile.mkdtemp(prefix='tl-plan-')
    try:
        for f in INPUT_FILES + ('sessions.csv', 'plan_targets.csv'):   # targets: a rebuild keeps the weeks before it
            if os.path.exists(os.path.join(folder, f)):
                files.copy(os.path.join(folder, f), os.path.join(work, f))
        header = list(records[0]) if records else list(build.SESSION_COLUMNS)
        if 'pinned' not in header:
            header.append('pinned')
        past = [dict(r, pinned=1) for r in records if r.get('date', '') < str(today)]
        future_pinned = [r for r in records if r.get('date', '') >= str(today)
                         and (r.get('pinned') or '').strip() in ('1', 'yes', 'true')]
        files.write_csv(os.path.join(work, 'sessions.csv'), header,
                        [[r.get(c, '') for c in header] for r in past + future_pinned])
        change_inputs(work)
        was_run = None if fresh else _built_on(paths, folder, work)
        _, s = build.build(paths, work, dates=dates)
        rows = files.read_csv(os.path.join(work, 'sessions.csv'))
        keep = {(r['date'], r.get('slot') or '1') for r in past}
        rows = [r for r in rows if r['date'] >= str(today) or (r['date'], r.get('slot') or '1') in keep]
        out_header = list(rows[0]) if rows else header
        files.write_csv(os.path.join(work, 'sessions.csv'), out_header, [[r.get(c, '') for c in out_header] for r in rows])
        new_meta = build.read_plan_json(work)
        fitness = _fitness(paths, dict(new_meta, analysis_run=None), sessions,
                           [revise.normalise(r, start, new_meta, _limits(paths)) for r in rows], s, today)
        run_dir, hist, goal, _, gap_days, ctl0, atl0 = build.starting_state(paths, new_meta, start)
        build.schedule(work, new_meta, start, run_dir, hist, gap_days, ctl0, atl0, goal)
        new = [revise.normalise(r, start, new_meta, _limits(paths)) for r in rows]
        diff = _diff([x for x in sessions if x['date'] >= today], [x for x in new if x['date'] >= today])
        weeks = []
        for wk in sorted({x['week'] for x in sessions + new if x['date'] >= today - timedelta(days=today.weekday())}):
            o = [x for x in sessions if x['week'] == wk]
            n = [x for x in new if x['week'] == wk]
            weeks.append(dict(week=wk, start=str(start + timedelta(weeks=wk - 1)),
                              hours_before=round(sum(x['hours'] for x in o), 1), hours=round(sum(x['hours'] for x in n), 1),
                              tss_before=round(sum(x['planned_tss'] or 0 for x in o)), tss=round(sum(x['planned_tss'] or 0 for x in n))))
        if was_run:   # the run was only for this build: plan.json goes on naming none
            pj = files.read_json(os.path.join(work, 'plan.json'))
            pj.pop('analysis_run', None)
            files.write_json(os.path.join(work, 'plan.json'), pj, indent=2)
        warnings = [d['message'] for d in s.get('decisions', []) if d.get('severity') == 'warn']
        summary = (f"{'Rebuilt' if apply else 'Rebuild'} {os.path.basename(folder)} with {what}: {len(diff)} session(s) "
                   f"from {today:%a %d %b} change; what is before today stays as planned.")
        inputs = _inputs_diff(folder, work)
        if inputs and not diff:
            summary = (f"{'Saved' if apply else 'Save'} {what} for {os.path.basename(folder)}: no session changes now, and "
                       'later rebuilds use it.')
        rev = None
        if apply and (diff or inputs):
            rev = revise.keep_version(folder, today, summary)
            try:
                for f in os.listdir(work):
                    files.copy(os.path.join(work, f), os.path.join(folder, f))
                for f in INPUT_FILES:
                    if os.path.exists(os.path.join(folder, f)) and not os.path.exists(os.path.join(work, f)):
                        os.remove(os.path.join(folder, f))
            except BaseException:   # a disk full half-way: the plan as it was, not half of each
                _put_back(folder, rev, os.listdir(work))
                rev = None
                raise
        settings = {k: v for k, v in (files.read_json(os.path.join(work, 'plan.json')) or {}).items() if k in SHOWN_KEYS}
        avail = files.read_csv(os.path.join(work, 'availability.csv')) if os.path.exists(os.path.join(work, 'availability.csv')) else []
    finally:
        shutil.rmtree(work, ignore_errors=True)
    if not diff and not inputs:
        summary = f'Nothing changes: {os.path.basename(folder)} already has {what}.'
    return result(op, summary, changes=diff or inputs, warnings=warnings, applied=bool(apply and (diff or inputs)),
                  written=[folder, rev] if rev else [], follow_up=['dashboard'], folder=folder, revision=rev,
                  weeks=weeks, settings=settings, availability=avail, fitness=fitness)


def _put_back(folder, rev, written):
    """The plan folder's files as revision rev kept them; files written that it didn't have go; then rev goes."""
    revise.put_back(rev, folder)
    for f in written:
        if not os.path.exists(os.path.join(rev, f)) and os.path.exists(os.path.join(folder, f)):
            os.remove(os.path.join(folder, f))
    shutil.rmtree(rev, ignore_errors=True)


def _built_on(paths, folder, work):
    """Name the run the plan was last built on in the scratch copy's plan.json, when the plan names none and the run is
    still there. Returns its name, or None."""
    pj = files.read_json(os.path.join(work, 'plan.json')) or {}
    was = files.read_json(os.path.join(folder, 'plan_meta.json')) or {}
    run = was.get('built_on') or was.get('run')   # built_on: kept through moves, skips and edits
    if pj.get('analysis_run') or not run or not os.path.isdir(os.path.join(paths.runs, run)):
        return None
    pj['analysis_run'] = run
    files.write_json(os.path.join(work, 'plan.json'), pj, indent=2)
    return run


def _fitness(paths, meta, old, new, s, today):
    """The fitness (CTL) today and, carried on from it by each version's sessions from today, on the goal's day:
    {now, day, goal, goal_ctl, before, after}. None without a goal day."""
    day = (s.get('event') or {}).get('start')
    if not day:
        return None
    day = date.fromisoformat(day)
    ctl0, atl0 = build.starting_state(paths, meta, today)[5:]

    def at(sessions):
        by: dict = {}
        for x in sessions:
            if x['date'] >= today:
                by[x['date']] = by.get(x['date'], 0) + (x['planned_tss'] or 0)
        ctl, atl, d = ctl0, atl0, today
        while d <= day:
            ctl, atl, _ = load.step(ctl, atl, by.get(d, 0))
            d += timedelta(days=1)
        return round(ctl, 1)
    return dict(now=round(ctl0, 1), day=str(day), goal=(s.get('event') or {}).get('name'), goal_ctl=s.get('goal'),
                before=at(old), after=at(new))


def _rebuildable(folder):
    pj = files.read_json(os.path.join(folder, 'plan.json')) or {}
    return isinstance(pj, dict) and pj.get('mode') == 'generate' and not pj.get('ended')


@changes
def rebuild(paths, folder=None, apply=False, today=None):
    """Build a generated plan again from this week (ADR 0063): its targets start from the fitness and recent training
    of the latest analysis, for its goal, with its settings, availability and pinned sessions. The weeks before this
    one stay as they were; what is before today stays as planned. A plan that hasn't started is built afresh."""
    today = today or clock.today(paths)
    if not folder:
        folder = next((f for f in plan_folders.ahead(paths, today) if _rebuildable(f)), None)
        if not folder:
            raise DataError('No plan to rebuild: only a plan the builder made (tl plan new) can be rebuilt. A '
                            'hand-written one changes with tl plan edit, add, move, skip or adapt.', code='not_found')
    folder = os.path.abspath(folder)
    if build.read_plan_json(folder)['mode'] != 'generate':
        raise DataError(f'{os.path.basename(folder)} was written by hand: only a plan the builder made (tl plan new) can be '
                        'rebuilt. Change its sessions with tl plan edit, add, move, skip or adapt.')
    start = date.fromisoformat(build.read_plan_json(folder)['start'])
    monday = today - timedelta(days=today.weekday())

    def change(work):
        pj = files.read_json(os.path.join(work, 'plan.json')) or {}
        if monday > start:
            pj['rebuilt_from'] = str(monday)
        else:
            pj.pop('rebuilt_from', None)
        files.write_json(os.path.join(work, 'plan.json'), pj, indent=2)
    r = _regenerate(paths, folder, today, change, 'plan.rebuild', 'your current fitness and goal', apply, fresh=True)
    f = r.get('fitness')
    if f and r['changes']:
        r['summary'] += (f" Fitness (CTL) on {date.fromisoformat(f['day']):%d %b} for {f['goal']}: {f['before']:g} as it "
                         f"was, {f['after']:g} rebuilt, from {f['now']:g} now"
                         + (f" (goal {f['goal_ctl']:g})" if f.get('goal_ctl') else '') + '.')
    meta = build.read_plan_json(folder)
    evs, _ = events_mod.read(paths)
    goal = events_mod.find(evs, (meta.get('goal') or {}).get('event_id') or '')
    check = goal_check(paths, _thresholds(paths, meta), goal, today) if goal and goal['start'] > str(today) else None
    r['goal_check'] = check
    if check and check['level'] != 'likely' and r['changes']:
        r['warnings'].append(check['text'])
    return r


def settings(paths, folder=None, today=None):
    """(the plan folder's name, its settings as plan.json has them, its availability rows) for tl plan settings."""
    today = today or clock.today(paths)
    folder, _, _, _, _, raw = _generated(paths, folder, today)
    path = os.path.join(folder, 'availability.csv')
    return os.path.basename(folder), {k: v for k, v in raw.items() if k in SHOWN_KEYS}, \
        files.read_csv(path) if os.path.exists(path) else []


@changes
def set_settings(paths, values, folder=None, apply=False, today=None):
    """Change a generated plan's settings (values: plan.json keys: weekly_hours {min, max}, approach, long_day, sports,
    run_minimum, max_key_sessions, strength), checked as tl plan checks them, then rebuild from today."""
    today = today or clock.today(paths)
    bad = sorted(set(values) - set(SETTING_KEYS) - {'goal'})
    if bad or not values:
        raise DataError(f"Settings to change: any of {', '.join(SETTING_KEYS[:-1])}" + (f"; not {', '.join(bad)}" if bad else ''))

    def change(work):
        p = os.path.join(work, 'plan.json')
        meta = files.read_json(p)
        for k, v in values.items():
            if v is None:
                meta.pop(k, None)
            elif k == 'weekly_hours':
                if not isinstance(v, dict):
                    raise DataError(f'weekly_hours: {{"min": 6, "max": 10}}, got {v!r}')
                meta[k] = {x: y for x, y in dict(meta.get(k) or {}, **v).items() if y is not None}
            else:
                meta[k] = v
        problems = build.check_generate_keys(dict(meta))
        if problems:
            raise DataError(f'The settings have {len(problems)} problem(s):', problems)
        files.write_json(p, meta, indent=2)

    what = ', '.join(f'{k} {show_value(v)}' for k, v in values.items())
    return _regenerate(paths, folder, today, change, 'plan.settings', what, apply)


def show_value(v):
    if isinstance(v, list) and v and isinstance(v[0], dict):   # the skipped sessions
        return ', '.join(f"{g.get('date')} {g.get('session') or g.get('sport')}" for g in v)
    if isinstance(v, dict):
        return ' '.join(f'{k}={show_value(x)}' for k, x in v.items())
    if isinstance(v, list):
        return ','.join(map(str, v)) or '(none)'
    return 'off' if v is False else str(v)


@changes
def set_week(paths, weeks, folder=None, apply=False, today=None):
    """Set single weeks of a generated plan (ADR 0066), then rebuild from today. weeks: {any day of the week:
    dict(hours, easy)}: the week's hours (None: as the plan has them) and whether it is an easy week (True), a normal
    one (False) or as the plan has it (None); None in place of the dict: the week as the plan has it again, with what
    was skipped in it."""
    today = today or clock.today(paths)
    if not weeks:
        raise DataError('Which week? e.g. tl plan week 2027-01-04=7:easy, or 2027-01-04=clear')
    by = {d - timedelta(days=d.weekday()): v for d, v in weeks.items()}
    if len(by) < len(weeks):
        raise DataError('Two of those days are in the same week: set each week once.')
    folder, _meta, start, _, sessions, _ = _generated(paths, _plan_on(paths, folder, [max(d, today) for d in weeks], today), today)
    last = max((s['date'] for s in sessions), default=start)
    for mon in by:
        if mon + timedelta(days=6) < today:
            raise DataError(f'The week of {mon:%a %d %b} has passed: only this week and later ones can be set.')
        if not start <= mon <= last:
            raise DataError(f'The week of {mon:%a %d %b %Y} is outside the plan ({start:%d %b %Y} to {last:%d %b %Y}).')

    def change(work):
        p = os.path.join(work, 'plan.json')
        pj = files.read_json(p)
        own, skipped = dict(pj.get('weeks') or {}), pj.get('skipped') or []
        for mon, v in by.items():
            v = {k: x for k, x in (v or {}).items() if k in ('hours', 'easy') and x is not None}
            own.pop(str(mon), None)
            if v:
                own[str(mon)] = v
            else:   # as the plan has it, from today: what is before today stays as it was
                skipped = [g for g in skipped if not str(max(mon, today)) <= g['date'] <= str(mon + timedelta(days=6))]
        pj = {k: x for k, x in {**pj, 'weeks': dict(sorted(own.items())) or None, 'skipped': skipped or None}.items()
              if x is not None}
        problems = build.check_generate_keys(dict(pj))
        if problems:
            raise DataError(f'The week has {len(problems)} problem(s):', problems)
        files.write_json(p, pj, indent=2)

    what = ', '.join(f'the week of {mon:%d %b} {show_week(v)}' for mon, v in sorted(by.items()))
    r = _regenerate(paths, folder, today, change, 'plan.week', what, apply)
    for mon, v in sorted(by.items()):   # it can end up under or over: pinned sessions, limits, the ramp cap
        w = next((w for w in r['weeks'] if w['start'] == str(mon)), None)
        if w and v and v.get('hours') is not None and abs(w['hours'] - v['hours']) > 0.5:
            r['warnings'].insert(0, f"The week of {mon:%d %b} comes to {w['hours']:g} h, not {v['hours']:g}: the days free, "
                                    'your own sessions, limits or how fast load may rise decide the rest.')
    return r


def show_week(v):
    v = {k: x for k, x in (v or {}).items() if x is not None}
    if not v:
        return 'as the plan has it'
    return ' '.join(([f"{v['hours']:g} h"] if 'hours' in v else [])
                    + ([] if 'easy' not in v else ['easy' if v['easy'] else 'not easy']))


@changes
def set_availability(paths, days, folder=None, apply=False, today=None):
    """Change availability.csv: days is {Mon..Sun or YYYY-MM-DD: dict(max_h, sport, slots) or None (remove the row)}.
    Then rebuild from today."""
    today = today or clock.today(paths)
    if not days:
        raise DataError('Which days? e.g. tl plan availability mon=0 sat=4 2026-12-24=off')
    norm = {}
    for k, v in days.items():
        key = str(k).strip()
        key = key[:1].upper() + key[1:3].lower() if key[:3].isalpha() else key
        if key not in periodise.DAYS:
            try:
                if date.fromisoformat(key) < today:
                    raise DataError(f'{key} has passed: availability only changes the plan from today.')
            except ValueError:
                raise DataError(f'{k!r}: a weekday (Mon..Sun) or a date YYYY-MM-DD')
        norm[key] = v

    def change(work):
        p = os.path.join(work, 'availability.csv')
        rows = files.read_csv(p) if os.path.exists(p) else []
        head = list(rows[0]) if rows else list(AVAIL_COLUMNS)
        for c in AVAIL_COLUMNS:
            if c not in head:
                head.append(c)

        def keyof(r):
            x = (r.get('day_or_date') or '').strip()
            return x[:1].upper() + x[1:3].lower() if x[:3].isalpha() else x
        was = {keyof(r): r for r in rows}   # its notes and the athlete's own columns stay
        rows = [r for r in rows if keyof(r) not in norm]
        for key, v in norm.items():
            if v is not None:
                rows.append(dict(was.get(key) or {}, day_or_date=key, max_h=f"{v['max_h']:g}", sport=v.get('sport') or '',
                                 slots=str(v.get('slots') or ''), notes=v.get('notes') or (was.get(key) or {}).get('notes') or ''))
        periodise.parse_availability(rows)   # checked as tl plan reads it
        if rows:
            files.write_csv(p, head, [[r.get(c, '') for c in head] for r in rows])
        elif os.path.exists(p):
            os.remove(p)

    what = 'availability ' + ', '.join(
        f"{k} {'as usual' if v is None else 'off' if not v['max_h'] else format(v['max_h'], 'g') + ' h'}"
        + (f" {v['sport']} only" if v and v.get('sport') else '') for k, v in norm.items())
    return _regenerate(paths, folder, today, change, 'plan.availability', what, apply)
