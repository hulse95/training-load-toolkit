"""tl plan adapt: compare a plan with what was done and how recovered you are, propose changes, and apply them only
when asked (ADR 0026). Reads the plan folder, the latest analysis run and events.csv; adapt.py decides.

On --apply: the previous sessions.csv, plan_schedule.csv and plan_meta.json are copied to
revisions/<as-of date>_<n>/ with changes.json, then sessions.csv is rewritten (changed rows are pinned, with why),
the schedule re-projected, and progression.json written. Without --apply nothing is written.
"""
import os
import re
import shutil
from datetime import date, timedelta

from trainingload.analysis import runs
from trainingload.domain import readiness as readiness_mod, zones
from trainingload.domain.actions import names_test
from trainingload.athlete import availability as your_time, events as events_mod
from trainingload.platform import files
from trainingload.platform.errors import DataError
from trainingload.platform.plan_folders import newest as find_plan
from trainingload.plan import adapt, build, library, matching, periodise, place, workout



def propose(paths, folder=None, apply=False):
    run = runs.latest(paths, check_format=True)
    m, cfg, in_zones = run.metrics, run.config, run.zones()
    today = date.fromisoformat(m['as_of'])
    folder = os.path.abspath(folder) if folder else find_plan(paths, today)
    if not folder:
        raise DataError('No plan to adapt: build one with tl plan <folder> (README → training plan).', code='not_found')
    meta = build.read_plan_json(folder)
    start = date.fromisoformat(meta['start'])
    path = os.path.join(folder, 'sessions.csv')
    if not os.path.exists(path):
        raise DataError(f'No sessions.csv in {folder}: run tl plan on it first.')
    records = files.read_csv(path)
    sessions = [normalise(r, start, meta) for r in records]
    rhr = [[r['date'], _num(r.get('resting_hr'))] for r in run.rows('rhr')]
    _signals, level, verdict, advice, _zone = readiness_mod.assess(m, cfg, rhr)
    tsb = (m.get('now') or {}).get('tsb')
    types = {e['id']: e['type'] for e in run.rows('events') if e.get('type') in ('test', 'race')}
    was = {x['uid']: types[x['event_id']] for x in run.rows('event_links') if x['event_id'] in types}
    acts = [dict(uid=a['uid'], date=date.fromisoformat(a['start'][:10]), sport=a['sport'], hours=_num(a['hours']) or 0.0,
                 tss=_num(a['tss']), name=a.get('name') or '',
                 event=was.get(a['uid']) or ('test' if names_test(a.get('name')) else None))
            for a in run.rows('activities')]
    overrides = read_matches(folder)
    evs, problems = events_mod.read(paths)
    if problems:
        raise DataError(f'events.csv has {len(problems)} problem(s):', problems)
    avail = build.read_availability(folder, your_time.read_checked(paths))   # your time too (ADR 0064)
    th = {**(m.get('thresholds') or {}), **meta['working_values']}
    matched, extras = matching.match(sessions, acts, today, overrides)
    changes = adapt.propose(sessions, matched, extras, acts, today, level, tsb, evs, avail, th)
    start_level = place.START_LEVEL.get(meta.get('approach') or 'balanced', 3)
    levels, steps = adapt.progression(matched, acts, start_level, today, since=start)
    out = dict(folder=folder, run=run.name, today=str(today),
               readiness=dict(level=level, verdict=verdict, advice=advice), tsb=tsb,
               week=adapt.summary(matched, extras, sessions, today),
               matched=[_brief_match(x, in_zones) for x in matched if x['session']['date'] >= today - timedelta(days=13)],
               extras=[_brief_act(a) for a in extras if a['date'] >= today - timedelta(days=13)],
               changes=[_brief_change(c) for c in changes], progression=levels, applied=None)
    if apply and any(c['action'] in ('drop', 'move', 'replace') for c in changes):
        out['applied'] = write(paths, folder, meta, start, records, sessions, changes, today, levels, steps, out)
    return out


def normalise(r, start, meta):
    """A sessions.csv row as adapt.py reads it: dated, typed, with a family. Manual plans have no date or key column:
    the date comes from week and day, and a session of 75 TSS an hour or more counts as a key session."""
    try:
        week, slot = int(r['week']), int(r.get('slot') or 1)
        d = date.fromisoformat(r['date']) if r.get('date') else \
            start + timedelta(days=(week - 1) * 7 + periodise.DAYS.index(r['day']))
        hours, tss = float(r.get('hours') or 0), float(r.get('planned_tss') or 0)
    except (KeyError, ValueError):
        raise DataError('sessions.csv: a row without a valid week, day, hours or planned_tss; tl plan reports which.')
    template = r.get('template') or ''
    key = (r.get('key') or '') in ('1', 'yes', 'true') if 'key' in r else _key_by_load(dict(hours=hours, planned_tss=tss))
    family = ('race' if template == 'race' else library.KEYS[template]['family'] if template in library.KEYS
              else 'long' if place.is_long(template, r.get('session'))
              else 'easy')
    steps = workout.decode(r.get('steps'))
    sport = r.get('sport') or meta.get('sport') or 'bike'
    return dict(date=d, slot=slot, week=week, day=periodise.DAYS[d.weekday()], sport=sport,
                session=r.get('session') or '', name=r.get('session') or '', hours=hours, planned_tss=tss, key=key,
                template=template, family=family, structure=r.get('structure') or '', zones=library.zone_minutes(sport, steps),
                steps=steps,
                pinned=(r.get('pinned') or '') in ('1', 'yes', 'true'), why=r.get('why') or '', row=r,
                adapted=(r.get('why') or '').startswith('Adapted '))


def _key_by_load(s):
    """Whether a session counts as key when its plan doesn't say: 75 TSS an hour or more."""
    return bool(s['hours'] and (s['planned_tss'] or 0) / s['hours'] >= 75)


def read_matches(folder):
    """plan_matches.csv, if any: date, slot, uid (an activity id; blank = the session was missed), note."""
    path = os.path.join(folder, 'plan_matches.csv')
    if not os.path.exists(path):
        return []
    out = []
    _, rows, lines = files.read_user_csv(path)
    for n, r in zip(lines, rows):
        try:
            date.fromisoformat(r.get('date') or '')
            int(r.get('slot') or 1)
        except ValueError:
            raise DataError(f'plan_matches.csv line {n}: date is YYYY-MM-DD and slot 1 or 2.')
        out.append(dict(date=r['date'], slot=int(r.get('slot') or 1), uid=r.get('uid') or ''))
    return out


def write(paths, folder, meta, start, records, sessions, changes, today, levels, steps, proposal, label='Adapted', settings=None):
    """Keep the previous version, then write the changed plan (each changed row pinned, its why starting with `label`
    and the date). settings: plan.json keys to write with it (None removes one). Returns the revision folder."""
    rev_root = os.path.join(folder, 'revisions')
    n = 1
    while os.path.exists(os.path.join(rev_root, f'{today}_{n}')):
        n += 1
    rev = os.path.join(rev_root, f'{today}_{n}')
    os.makedirs(rev)
    for f in REVISION_FILES:
        if os.path.exists(os.path.join(folder, f)):
            shutil.copy2(os.path.join(folder, f), os.path.join(rev, f))
    files.write_json(os.path.join(rev, 'changes.json'), dict(today=str(today), readiness=proposal['readiness'],
                                                             changes=proposal['changes'],
                                                             summary=proposal.get('summary') or ''))
    new = adapt.apply(sessions, changes)
    why = {(c['to_date'] or c['date'], (c['after'] or {}).get('slot', c['slot'])): c['reason']
           for c in changes if c['after'] is not None}
    header = list(records[0])
    swapped = any(c['after'] is not None and (c['before'] is None or c['after']['sport'] != c['before']['sport'])
                  for c in changes)
    restructured = any(c['after'] is not None and c['after'].get('steps') for c in changes)
    for col in ('slot', 'pinned', 'why') + (('sport', 'structure') if swapped else ()) + (('structure', 'steps') if restructured else ()):
        if col not in header:
            header.append(col)
    # no key column: a session is key by its TSS an hour (normalise). One set otherwise needs the column, for every row
    keyed = 'key' not in header and any(c['after'] is not None and bool(c['after']['key']) != _key_by_load(c['after']) for c in changes)
    if keyed:
        header.append('key')
    rows = []
    for s in new:
        r = dict(s['row'], **({'key': int(bool(s['key']))} if keyed else {}))
        reason = why.get((s['date'], s['slot']))
        if reason:
            r.update(week=(s['date'] - start).days // 7 + 1, day=periodise.DAYS[s['date'].weekday()], slot=s['slot'],
                     session=s['session'], hours=s['hours'], planned_tss=s['planned_tss'], pinned=1,
                     why=f'{label} {today}: {reason}')
            if 'date' in header:
                r['date'] = str(s['date'])
            for col in ('sport', 'key', 'template', 'structure', 'steps'):
                if col in header:
                    r[col] = int(bool(s['key'])) if col == 'key' else workout.encode(s.get('steps')) if col == 'steps' \
                        else s.get(col, '') or ''
        rows.append([r.get(c, '') for c in header])
    try:
        files.write_csv(os.path.join(folder, 'sessions.csv'), header, rows)
        if settings:
            pj = files.read_json(os.path.join(folder, 'plan.json')) or {}
            files.write_json(os.path.join(folder, 'plan.json'),
                             {k: v for k, v in {**pj, **settings}.items() if v is not None}, indent=2)
        run_dir, hist, goal, _, gap_days, ctl0, atl0 = build.starting_state(paths, meta, start)
        build.schedule(folder, meta, start, run_dir, hist, gap_days, ctl0, atl0, goal)
    except BaseException:   # Ctrl-C too; the new version doesn't build: put the previous one back, keep nothing of this attempt
        for f in os.listdir(rev):
            if f != 'changes.json':
                shutil.copy2(os.path.join(rev, f), os.path.join(folder, f))
        shutil.rmtree(rev, ignore_errors=True)
        if not os.listdir(rev_root):
            os.rmdir(rev_root)
        raise
    files.write_json(os.path.join(folder, 'progression.json'), dict(as_of=str(today), levels=levels, steps=steps))
    return rev


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _brief_session(s):
    return None if s is None else dict(date=str(s['date']), slot=s['slot'], sport=s['sport'], session=s['session'],
                                       hours=round(s['hours'], 2), planned_tss=round(s['planned_tss'] or 0), key=bool(s['key']))


def _brief_act(a):
    return dict(uid=a['uid'], date=str(a['date']), sport=a['sport'], name=a['name'], hours=round(a['hours'], 2),
                tss=None if a['tss'] is None else round(a['tss']))


def _brief_match(x, in_zones=None):
    return dict(status=x['status'], session=_brief_session(x['session']),
                activity=_brief_act(x['activity']) if x['activity'] else None, work=_work(x, in_zones or {}))


def _work(x, in_zones):
    """The session's hard minutes, planned and done (zones.work, ADR 0072): {zone, planned_min, done_min, basis}, or
    None for an easy session or an activity without samples. basis hr: heart rate lags, so short efforts show less."""
    want, got = zones.work(x['session'].get('zones') or {}), in_zones.get((x['activity'] or {}).get('uid'))
    if not want or not got:
        return None
    return dict(zone=want[0], planned_min=round(want[1]), done_min=round(zones.at_least(got['minutes'], want[0])), basis=got['basis'])


def _brief_change(c):
    return dict(action=c['action'], rule=c['rule'], date=str(c['date']), to_date=str(c['to_date']) if c['to_date'] else None,
                before=_brief_session(c['before']), after=_brief_session(c['after']), reason=c['reason'])


REVISION_FILES = ('sessions.csv', 'plan_schedule.csv', 'plan_meta.json', 'progression.json', 'plan.json',
                  'availability.csv', 'plan_targets.csv', 'plan_decisions.json')
YOUR_TIME = 'your_time.json'   # in a revision: the dates of your time the change touched, as they were (ADR 0064)
YOUR_TIME_COPY = 'your_time.csv'   # the same in a revision kept by 0.19's first Your time: the whole file, as it was
REV_RE = re.compile(r'^(\d{4}-\d{2}-\d{2})_(\d+)$')


def _describe(changes):
    """A line for a revision kept before summaries were: what its changes did, e.g. "drop 2026-12-16 Strength 45 min"."""
    acts = [c for c in changes if isinstance(c, dict) and c.get('action')]
    if not acts:
        return ''
    c = acts[0]
    first = f"{c['action']} {c.get('date', '')} {(c.get('before') or c.get('after') or {}).get('session', '')}".strip()
    return first + (f' and {len(acts) - 1} more' if len(acts) > 1 else '')


def revisions(folder):
    """The plan's kept versions, newest first: [{name, path, today, summary, n_changes, undo_of}]. Each holds the
    plan as it was before the change it is named for."""
    root = os.path.join(folder, 'revisions')
    out = []
    for name in os.listdir(root) if os.path.isdir(root) else []:
        m = REV_RE.match(name)
        if not m or not os.path.exists(os.path.join(root, name, 'sessions.csv')):
            continue
        info = files.read_json(os.path.join(root, name, 'changes.json')) or {}
        out.append(dict(name=name, path=os.path.join(root, name), today=m.group(1),
                        summary=info.get('summary') or _describe(info.get('changes') or []),
                        n_changes=len(info.get('changes') or []), undo_of=info.get('undo_of'),
                        _key=(m.group(1), int(m.group(2)))))
    out.sort(key=lambda r: r['_key'], reverse=True)
    for r in out:
        del r['_key']
    return out


def keep_version(folder, today, summary, undo_of=None):
    """Copy the plan's current files to a new revisions/<today>_<n>/ with changes.json; returns that folder."""
    root = os.path.join(folder, 'revisions')
    n = 1
    while os.path.exists(os.path.join(root, f'{today}_{n}')):
        n += 1
    keep = os.path.join(root, f'{today}_{n}')
    os.makedirs(keep)
    for f in REVISION_FILES:
        if os.path.exists(os.path.join(folder, f)):
            shutil.copy2(os.path.join(folder, f), os.path.join(keep, f))
    files.write_json(os.path.join(keep, 'changes.json'), dict(today=str(today), readiness=None, changes=[],
                                                              summary=summary, undo_of=undo_of))
    return keep


def your_time_before(paths, revs):
    """{date: as it was, or None} for the days of your time that putting back the oldest of revs (newest first: the
    revision restored, after every later one, which are undone with it) changes. Each holds the days its change
    touched as they were, so the oldest one's value of a day wins."""
    if not any(os.path.exists(os.path.join(r, f)) for r in revs for f in (YOUR_TIME, YOUR_TIME_COPY)):
        return {}   # no change of these touched your time: nothing to read, so a problem in it doesn't stop an undo
    now = your_time.read_checked(paths)
    state = dict(now)
    for rev in revs:
        if os.path.exists(os.path.join(rev, YOUR_TIME)):
            for d, v in (files.read_json(os.path.join(rev, YOUR_TIME)) or {}).items():
                if v is None:
                    state.pop(d, None)
                else:
                    state[d] = v
        elif os.path.exists(os.path.join(rev, YOUR_TIME_COPY)):
            state = your_time.from_text(files.read_user_text(os.path.join(rev, YOUR_TIME_COPY)))
    return {d: state.get(d) for d in sorted(set(now) | set(state)) if now.get(d) != state.get(d)}


def restore(paths, folder, meta, start, rev, today, summary, later=()):
    """Put a kept version back: the current one is kept first as a new revision (so this can be undone too), then the
    version's files are copied in and the schedule projected again. later: the revisions after it, newest first,
    undone with it. Returns the new revision folder."""
    keep = keep_version(folder, today, summary, undo_of=os.path.basename(rev))
    days = your_time_before(paths, [*later, rev])   # the changes marked days too (ADR 0064): they go back with them
    try:
        if days:
            files.write_json(os.path.join(keep, YOUR_TIME), your_time.put_dates(paths, days))
        for f in REVISION_FILES:
            if os.path.exists(os.path.join(rev, f)):
                shutil.copy2(os.path.join(rev, f), os.path.join(folder, f))
            elif os.path.exists(os.path.join(folder, f)) and (
                    f == 'progression.json' or f == 'availability.csv' and os.path.exists(os.path.join(rev, 'plan.json'))):
                os.remove(os.path.join(folder, f))   # the version had none (an older revision keeps no availability)
        meta = build.read_plan_json(folder)
        run_dir, hist, goal, _, gap_days, ctl0, atl0 = build.starting_state(paths, meta, start)
        build.schedule(folder, meta, start, run_dir, hist, gap_days, ctl0, atl0, goal)
    except BaseException:   # Ctrl-C too: put the current version back, keep nothing of this attempt
        for f in os.listdir(keep):
            if f == YOUR_TIME:
                your_time.put_dates(paths, files.read_json(os.path.join(keep, f)))
            elif f != 'changes.json':
                shutil.copy2(os.path.join(keep, f), os.path.join(folder, f))
        shutil.rmtree(keep, ignore_errors=True)
        raise
    return keep
