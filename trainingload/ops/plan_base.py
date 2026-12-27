"""What the plan operations share: the plan in force and its sessions, writing a change with the version before it kept, the warnings a
change gives, and comparing two versions. Front-ends use ops/plan.py."""
import os
from datetime import date, timedelta

from trainingload.analysis import runs
from trainingload.athlete import availability as your_time, config
from trainingload.domain import realism
from trainingload.plan import adapt as adapt_mod, build, guard, periodise, place, revise, strength as strength_mod
from trainingload.platform import files, plan_folders
from trainingload.platform.errors import DataError


def _plan_on(paths, folder, days, today):
    """The folder a change to sessions on days goes to: the one named, else the plan that holds those days (from
    today on, a plan that starts later holds its own days: ADR 0062). Days in two plans are refused."""
    if folder:
        return folder
    held = {revise.find_plan(paths, max(d, today)) for d in days}
    if len(held) > 1:
        raise DataError('Those days are in different plans (' + ', '.join(sorted(os.path.basename(f) for f in held if f))
                        + '): change each plan\'s days on their own.')
    return held.pop() if held else None


def _in_force_or_next(paths, today):
    """The plan in force, else the next one to start (a plan made but not begun has settings to change too)."""
    return revise.find_plan(paths, today) or next(iter(plan_folders.ahead(paths, today)), None)


def _plan(paths, folder, today):
    folder = os.path.abspath(folder) if folder else revise.find_plan(paths, today)
    if not folder:
        raise DataError('No plan in force: start one with tl plan new (or build a folder with tl plan <folder>).', code='not_found')
    meta = build.read_plan_json(folder)
    start = date.fromisoformat(meta['start'])
    path = os.path.join(folder, 'sessions.csv')
    if not os.path.exists(path):
        raise DataError(f'No sessions.csv in {folder}: run tl plan on it first.')
    records = files.read_csv(path)
    return folder, meta, start, records, [revise.normalise(r, start, meta, _limits(paths)) for r in records]


def _pick(sessions, day, slot):
    on = [s for s in sessions if s['date'] == day and (slot is None or s['slot'] == slot)]
    if not on:
        any_day = [s for s in sessions if s['date'] == day]
        raise DataError(f'No session on {day:%a %d %b %Y}' + (f' in slot {slot}' if slot and any_day else '') + '.'
                        + (' That day has: ' + '; '.join(f"slot {s['slot']} {s['session']}" for s in any_day) if any_day else ''))
    if len(on) > 1:
        raise DataError(f'{day:%a %d %b} has {len(on)} sessions; say which with --slot: '
                        + '; '.join(f"{s['slot']} = {s['session']}" for s in on))
    return on[0]


def _brief(s):
    return dict(date=str(s['date']), slot=s['slot'], sport=s['sport'], session=s['session'], hours=round(s['hours'], 2),
                planned_tss=round(s['planned_tss'] or 0), key=bool(s['key']))


def _apply(paths, folder, meta, start, records, sessions, change, today, summary, settings=None):
    """Write one change, or a list of them as one revision; settings: plan.json keys written with it."""
    batch = change if isinstance(change, list) else [change]
    prog = files.read_json(os.path.join(folder, 'progression.json')) or {}
    proposal = dict(readiness=None, changes=[dict(action=c['action'], date=str(c['date']),
                                                  to_date=str(c['to_date']) if c['to_date'] else None,
                                                  before=_brief(c['before']) if c['before'] else None,
                                                  after=_brief(c['after']) if c['after'] else None,
                                                  reason=c['reason']) for c in batch], summary=summary)
    return revise.write(paths, folder, meta, start, records, sessions, batch, today, prog.get('levels') or {},
                        prog.get('steps') or [], proposal, label='Changed', settings=settings)


def _taken_out(meta, *changes):
    """plan.json's skipped sessions (ADR 0066) after these changes [(before, after)], as the settings to write; None
    when nothing changes. A session gone from its week leaves its whole place; one made shorter, easier or another
    kind leaves what it lost, so that a rebuild doesn't put it back elsewhere; one added on a day lets that day's back
    in. Only a generated plan keeps them: nothing rebuilds the others."""
    if meta.get('mode') != 'generate':
        return None
    was = now = list(meta.get('skipped') or [])
    long = lambda x: place.is_long(x['template'], x['session'])
    strong = lambda x: strength_mod.is_strength(x) or x['template'].startswith('strength')
    for x, y in changes:
        s = x or y
        here = [g for g in now if (g['date'], g['sport']) == (str(s['date']), s['sport'])]
        if x and y and y['sport'] == x['sport'] and y['date'] == x['date']:   # edited: over again, so putting it back works
            hours = round(x['hours'] + sum(g['hours'] for g in here) - y['hours'], 2)
            had = {k for k in ('key', 'long', 'strength') if any(g.get(k) for g in here)}
            left = dict(key=bool((x['key'] or 'key' in had) and not y['key']), long=bool((long(x) or 'long' in had) and not long(y)),
                        strength=bool((strong(x) or 'strength' in had) and not strong(y)))
            now = [g for g in now if g not in here]
            if hours <= 0.1 and not any(left.values()):
                continue
            hours, zones = max(0.0, hours), {'z2': round(max(0.0, hours) * 60)}
        elif x:
            hours, zones = round(x['hours'], 2), {z: round(m) for z, m in (x['zones'] or {}).items()}
            left = dict(key=bool(x['key']), long=long(x), strength=strong(x))
        else:
            now = [g for g in now if g not in here]
            continue
        now = [*now, dict(date=str(s['date']), sport=s['sport'], session=s['session'], hours=hours, **left, zones=zones)]
    return dict(skipped=now or None) if now != was else None


def _warnings(sessions, s, day, events, folder, paths):
    """What to know before a session lands on `day`: the day's limits and availability, two hard days together, a
    long day."""
    out = []
    lim, names = periodise.limits_on(day, events)
    ill = [e['name'] for e in events if e['type'] == 'illness' and e['start'] <= str(day) <= (e['end'] or e['start'])]
    if ill:
        out.append(f"{day:%a %d %b} is in {', '.join(ill)} (illness): tl plan adapt would drop it there.")
    elif s['sport'] in lim.get('no', ()):
        out.append(f"{day:%a %d %b} is in {', '.join(names)}, which rules out {s['sport']}: tl plan adapt would swap "
                   'or drop it there.')
    top = periodise.top_zone(lim, s['sport'])
    if adapt_mod.over_cap(s, top):
        out.append(f"{day:%a %d %b} is in {', '.join(names)}, with nothing above {top.upper()}: this session is harder.")
    if not ill and lim.get('strength') == 'none' and strength_mod.is_strength(s):
        out.append(f"{day:%a %d %b} is in {', '.join(names)}, which rules out strength.")
    others = [x for x in sessions if x is not s]
    if s['key']:
        near = [x for x in others if x['key'] and abs((x['date'] - day).days) <= 1]
        for x in near:
            out.append(f"{x['date']:%a %d %b} already has a key session ({x['session']}): two hard days together.")
    total = s['hours'] + sum(x['hours'] for x in others if x['date'] == day)
    if lim.get('max_h') and total > lim['max_h']:
        out.append(f"{day:%a %d %b} would have {total:.1f} h; {', '.join(names)} allows {lim['max_h']:g} h a day.")
    return out + _availability_warnings(s, day, total, folder, paths)


def _availability_warnings(s, day, total, folder, paths):
    """The plan's usual week and dates, with your time's dates over them (ADR 0064), as a generated plan reads them."""
    try:
        avail = build.read_availability(folder, your_time.read_checked(paths))
    except DataError as e:
        return [str(e)]
    a = avail.get(str(day)) or avail.get(periodise.DAYS[day.weekday()])
    if not a:
        return []
    if not a['max_h']:
        return [f'{day:%a %d %b} is a day off in your availability.']
    out = []
    if a['sport'] not in ('any', s['sport']):
        out.append(f"{day:%a %d %b} is for {a['sport']} only in your availability.")
    if total > a['max_h']:
        out.append(f"{day:%a %d %b} would have {total:.1f} h; your availability has {a['max_h']:g} h.")
    return out


def _running_warnings(paths, sessions, after, today):
    """What a run put on its day does to the running around it: a jump over what the legs are used to (guard.run_jumps).
    A heads-up: the change can be applied all the same."""
    if after['sport'] != 'run' or after['template'] == 'race':
        return []
    try:
        run = runs.latest(paths)
    except DataError:   # nothing analysed yet: nothing to compare with
        return []
    monday = after['date'] - timedelta(days=after['date'].weekday())
    done = [(a['date'], a['hours']) for a in run.done() if a['sport'] == 'run']
    return [j['message'] + ' Legs take longer than fitness to get used to running: build up, or carry on if it feels fine.'
            for j in guard.run_jumps(sessions, done, today, monday + timedelta(days=6))
            if j['date'] == after['date'] and j['week'] is None or j['week'] == monday]


def _limits(paths):
    """The athlete's own zone limits (ADR 0095), as the latest analysis has them; None: the standard ones."""
    return _thresholds(paths, {}).get('zone_limits')


def _thresholds(paths, meta):
    """The thresholds a plan's sessions are written for: the latest analysis's, with the plan's own over them."""
    run_dir = runs.latest_run(paths)
    return {**((runs.Run(run_dir).metrics.get('thresholds') or {}) if run_dir else {}), **(meta.get('working_values') or {})}


def goal_check(paths, th, event, today):
    """How likely a test's target is by its day (domain/realism.py, ADR 0069), or None."""
    return realism.of_test(event, th, config.threshold_history(paths), today)


def _last_day(paths, folder, today):
    sessions = _plan(paths, folder, today)[4]
    return max((s['date'] for s in sessions), default=today)


def _diff(old, new, workouts=False):
    """Sessions that differ between two versions of a plan, keyed by day and slot: [{before, after}] (None where a
    session is only in one), in date order. workouts: a session whose written workout alone differs counts too."""
    a = {(s['date'], s['slot']): s for s in old}
    b = {(s['date'], s['slot']): s for s in new}
    out = []
    for k in sorted(set(a) | set(b)):
        x, y = a.get(k), b.get(k)
        if x and y and _brief(x) == _brief(y) and not (workouts and x['structure'] != y['structure']):
            continue
        out.append(dict(before=_brief(x) if x else None, after=_brief(y) if y else None))
    return out


def _inputs(folder):
    """(plan.json, {day: its availability row}) of a plan folder, for comparing two versions."""
    path = os.path.join(folder, 'availability.csv')
    rows = files.read_csv(path) if os.path.exists(path) else []
    pj = files.read_json(os.path.join(folder, 'plan.json')) or {}
    return {k: v for k, v in pj.items() if k != 'skipped'}, {   # a skipped session shows as a session
        r.get('day_or_date') or '': ' '.join(f'{k}={v}' for k, v in r.items() if k != 'day_or_date' and v) for r in rows}


def _inputs_diff(old, new):
    """What differs between two versions' settings and availability: [{what, before, after}], the changed parts only."""
    out = []
    for what, a, b in zip(('settings', 'availability'), _inputs(old), _inputs(new)):
        keys = [k for k in {**a, **b} if a.get(k) != b.get(k)]
        if keys:
            out.append(dict(what=what, before={k: a.get(k) for k in keys}, after={k: b.get(k) for k in keys}))
    return out


AVAIL_COLUMNS = ['day_or_date', 'max_h', 'sport', 'slots', 'notes']
