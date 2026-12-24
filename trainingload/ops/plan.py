"""Change the plan (ADR 0028): start a generated plan for a race, move a session, skip one, add one, edit some.

Moves, skips, adds and edits go through plan/revise.write, as tl plan adapt does: the previous sessions.csv, schedule and meta
are kept in the plan's revisions/<date>_<n>/ with changes.json, the changed rows are pinned with why ("Changed
<date>: ..."), and the schedule is projected again. A new plan is built by plan/build from a plan.json written here.
"""
import os
import re
import shutil
import tempfile
from datetime import date, timedelta

from trainingload.analysis import runs
from trainingload.ops import changes, plans as folders, result
from trainingload.athlete import availability as your_time, config, events as events_mod
from trainingload.dashboard import actions as gather
from trainingload.domain import actions as rules
from trainingload.platform import clock, files, plan_folders
from trainingload.platform.errors import ConfigError, DataError
from trainingload.domain import load, thresholds as thr
from trainingload.plan import adapt as adapt_mod, build, demand, guard, library, periodise, place, realism, revise, strength as strength_mod, workout as workout_mod

APPROACHES = tuple(periodise.APPROACHES)


# ---------------------------------------------------------------- the plan in force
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
    return folder, meta, start, records, [revise.normalise(r, start, meta) for r in records]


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
    if s['sport'] in lim.get('no', ()):
        out.append(f"{day:%a %d %b} is in {', '.join(names)}, which rules out {s['sport']}: tl plan adapt would swap "
                   'or drop it there.')
    top = periodise.top_zone(lim, s['sport'])
    if adapt_mod.over_cap(s, top):
        out.append(f"{day:%a %d %b} is in {', '.join(names)}, with nothing above {top.upper()}: this session is harder.")
    if lim.get('strength') == 'none' and strength_mod.is_strength(s):
        out.append(f"{day:%a %d %b} is in {', '.join(names)}, which rules out strength.")
    ill = [e['name'] for e in events if e['type'] == 'illness' and e['start'] <= str(day) <= (e['end'] or e['start'])]
    if ill and not out:
        out.append(f"{day:%a %d %b} is in {', '.join(ill)} (illness).")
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


def running_ahead(paths, today, until, folder=None):
    """The jumps in running in the plan in force, from today to `until` (guard.run_jumps)."""
    sessions = _plan(paths, folder, today)[4]
    done = [(a['date'], a['hours']) for a in runs.latest(paths).done() if a['sport'] == 'run']
    return guard.run_jumps(sessions, done, today, until)


# ---------------------------------------------------------------- move and skip
@changes
def move(paths, day, to_day, slot=None, folder=None, note='', apply=False, today=None):
    """Move one session from `day` to `to_day` (today or later)."""
    today = today or clock.today(paths)
    if not folder and _plan_on(paths, None, [day], today) != _plan_on(paths, None, [to_day], today):
        raise DataError(f'{to_day:%a %d %b} is in another plan than {day:%a %d %b}: skip the session here and add it '
                        'there (tl plan skip, then tl plan add).')
    folder = _plan_on(paths, folder, [day], today)
    folder, meta, start, records, sessions = _plan(paths, folder, today)
    if to_day == day:
        raise DataError('The session is already on that day.')
    if to_day < today:
        raise DataError(f'{to_day:%a %d %b} has passed: a session can move to today or later.')
    if to_day < start:
        raise DataError(f'{to_day:%a %d %b} is before the plan starts ({start:%a %d %b}).')
    s = _pick(sessions, day, slot)
    new_slot = 1 + max((x['slot'] for x in sessions if x['date'] == to_day), default=0)
    after = dict(s, date=to_day, slot=new_slot, week=(to_day - start).days // 7 + 1, day=periodise.DAYS[to_day.weekday()])
    reason = f"moved from {day:%a %d %b} by you" + (f': {note}' if note else '')
    change = dict(action='move', rule='you', date=day, slot=s['slot'], to_date=to_day, before=s, after=after,
                  reason=reason)
    evs, _ = events_mod.read(paths)
    warnings = _warnings(sessions, s, to_day, evs, folder, paths)
    warnings += _running_warnings(paths, [after if x is s else x for x in sessions], after, today)
    last = max(x['date'] for x in sessions)
    if to_day > last:
        warnings.append(f'{to_day:%a %d %b} is after the plan ends ({last:%d %b}).')
    summary = f"{'Moved' if apply else 'Move'} {s['session']} from {day:%a %d %b} to {to_day:%a %d %b}."
    # moved to another week: a rebuild must not fill the place it left (within the week, its hours count there)
    kept = _taken_out(meta, (s, None)) if (to_day - start).days // 7 != (day - start).days // 7 else None
    rev = _apply(paths, folder, meta, start, records, sessions, change, today, summary, kept) if apply else None
    return result('plan.move', summary, changes=[dict(before=_brief(s), after=_brief(after), reason=reason)],
                  warnings=warnings, applied=apply, written=[os.path.join(folder, 'sessions.csv'), rev] if rev else [],
                  follow_up=['dashboard'], folder=folder, revision=rev)


@changes
def skip(paths, day, slot=None, folder=None, note='', apply=False, today=None):
    """Take one session out of the plan (today or later; a past one simply counts as missed)."""
    today = today or clock.today(paths)
    folder = _plan_on(paths, folder, [day], today)
    folder, meta, start, records, sessions = _plan(paths, folder, today)
    if day < today:
        raise DataError(f'{day:%a %d %b} has passed: a session not done then already counts as missed, so there is '
                        'nothing to skip.')
    s = _pick(sessions, day, slot)
    reason = 'skipped by you' + (f': {note}' if note else '')
    change = dict(action='drop', rule='you', date=day, slot=s['slot'], to_date=None, before=s, after=None, reason=reason)
    warnings = []
    if s['key']:
        warnings.append('A key session: tl plan adapt can move the next one if you skip several in a row; '
                        'missed load is not made up (ADR 0026).')
    summary = f"{'Skipped' if apply else 'Skip'} {s['session']} on {day:%a %d %b}."
    rev = _apply(paths, folder, meta, start, records, sessions, change, today, summary, _taken_out(meta, (s, None))) if apply else None
    return result('plan.skip', summary, changes=[dict(before=_brief(s), after=None, reason=reason)], warnings=warnings,
                  applied=apply, written=[os.path.join(folder, 'sessions.csv'), rev] if rev else [],
                  follow_up=['dashboard'], folder=folder, revision=rev)


SPORTS = ('bike', 'run', 'swim', 'other')


STAGES = strength_mod.STAGES


def strength_session(paths, day, exercises, stage='max'):
    """A strength session from exercise ids for `day` (ADR 0035): prescribed for the stage, within the day's limits
    (bodyweight only, the equipment there), with kilograms where a max is recorded."""
    if stage not in STAGES:
        raise DataError(f"stage: one of {', '.join(STAGES)}, got {stage!r}")
    ids = [str(x).strip().lower() for x in exercises if str(x).strip()]
    bad = [x for x in ids if x not in strength_mod.EXERCISES]
    if bad or not ids:
        raise DataError(f"exercises: ids from the library (tl strength lists them), got {', '.join(bad) or 'none'}")
    evs, _ = events_mod.read(paths)
    lim, _ = periodise.limits_on(day, evs)
    try:
        return strength_mod.custom(ids, stage, lim.get('equipment') or 'gym', lim.get('strength'),
                                   config.strength_history(paths), day)
    except ValueError as e:
        raise DataError(f'{day:%a %d %b}: {e}.')


def _thresholds(paths, meta):
    """The thresholds a plan's sessions are written for: the latest analysis's, with the plan's own over them."""
    run_dir = runs.latest_run(paths)
    return {**((runs.Run(run_dir).metrics.get('thresholds') or {}) if run_dir else {}), **(meta.get('working_values') or {})}


def written_workout(paths, meta, sport, text):
    """A workout as the athlete wrote it (plan/workout.parse, ADR 0068), as a session's fields: its steps, their time and
    load, the text in the athlete's units, a name, and whether it is hard enough to be a key session."""
    if sport == 'other':
        raise DataError('A written workout is for bike, run or swim; a strength session takes exercises.')
    th = _thresholds(paths, meta)
    pace = th.get('run_threshold_pace')
    steps = workout_mod.parse(text, sport, th.get('ftp_w'), thr.seconds(pace) if pace else None)
    s = library.finish(sport, dict(steps=steps), th)
    z = s['zones']
    hard = z.get('z5', 0) + z.get('z6', 0) >= 5 or sum(z.get(x, 0) for x in ('z4', 'z5', 'z6')) >= 8 or z.get('z3', 0) >= 20
    return dict(steps=steps, structure=s['structure'], zones=z, hours=s['hours'], planned_tss=s['planned_tss'], template='',
                session=_workout_name(sport, steps), key=hard)


def _workout_name(sport, steps):
    """'Threshold 4x8 min': its hardest repeat, else its hardest step, else an endurance session of its time."""
    names, rank = demand.ZONE_NAMES, demand.ZONES.index
    best: tuple = ('z1', 0, 0)
    for s in steps:
        n, inner = (s[1], s[2]) if s[0] == 'repeat' else (1, [s])
        while inner[0][0] == 'repeat':
            n, inner = n * inner[0][1], inner[0][2]
        m, target, _ = max((x for x in inner if x[0] != 'repeat'), key=lambda x: rank(library.zone_of(sport, x[1])))
        z = library.zone_of(sport, target)
        if (rank(z), n * m) > (rank(best[0]), best[1] * best[2]):
            best = (z, n, m)
    z, n, m = best
    if rank(z) < rank('z3'):
        return f"Easy {library.NOUN.get(sport, 'session')} {library.fmt_h(library.minutes(steps))}"
    one = f'{round(m * 60)} s' if m < 1 else f'{m:g} min' if m < 60 else library.fmt_h(m)
    name = names[z].split(' / ')[0]
    return f"{name[:1].upper()}{name[1:]} {f'{n}x' if n > 1 else ''}{one}"


@changes
def add(paths, day, sport, session, hours, planned_tss=None, key=False, structure='', folder=None, note='',
        apply=False, today=None, exercises=None, stage='max', workout=None):
    """Put a session into the plan on `day` (today or later, within the plan), after any the day already has. Its
    load is planned_tss, or an easy (Z2) session's for its sport and hours. Unlike tl plan adapt, which never adds
    load, this is the athlete's own choice, so it warns rather than refuses when it makes a day or week big.
    exercises: a strength session of those exercises (ids), its time, load and structure from them (ADR 0035).
    workout: its steps as text ("15m z2, 4x(8m 95-100% / 4m z1), 10m z1"), its time, load and, unless given, name and
    key from them (ADR 0068)."""
    today = today or clock.today(paths)
    if workout and (exercises or hours is not None):
        raise DataError('A workout has its own steps and time: give it without ' + ('exercises.' if exercises else 'hours.'))
    folder = _plan_on(paths, folder, [day], today)
    folder, meta, start, records, sessions = _plan(paths, folder, today)
    st = strength_session(paths, day, exercises, stage) if exercises else None
    if st:
        sport, session = sport or 'other', session or st['name']
        hours = hours if hours is not None else st['hours']
        planned_tss = planned_tss if planned_tss is not None else st['planned_tss']
        if sport != 'other':
            raise DataError('A strength session is sport other.')
    sport = str(sport or '').strip().lower()
    if sport not in SPORTS:
        raise DataError(f"sport: one of {', '.join(SPORTS)} (strength and the like are other), got {sport!r}")
    if workout:
        st = written_workout(paths, meta, sport, workout)
        session, hours = session or st['session'], st['hours']
        planned_tss = planned_tss if planned_tss is not None else st['planned_tss']
        key = st['key'] if key is None else key
    session = ' '.join(str(session or '').split())
    if not session:
        raise DataError('session: say what it is, e.g. "Easy run 40 min"')
    if not (isinstance(hours, (int, float)) and 0 < hours <= 12):
        raise DataError(f'hours: more than 0 and at most 12, got {hours!r}')
    if planned_tss is not None and not (isinstance(planned_tss, (int, float)) and 0 <= planned_tss <= 1000):
        raise DataError(f'planned TSS: 0 to 1000, got {planned_tss!r}')
    if day < today:
        raise DataError(f'{day:%a %d %b} has passed: a session can be added for today or later.')
    last = max((x['date'] for x in sessions), default=start)
    end = start + timedelta(days=7 * max(x['week'] for x in sessions) - 1) if sessions else start + timedelta(days=6)
    if not start <= day <= max(end, last):
        raise DataError(f'{day:%a %d %b} is outside the plan ({start:%d %b} to {max(end, last):%d %b}).')
    estimated = planned_tss is None
    tss = library.planned_tss(sport, [(hours * 60, 'z2', '')]) if planned_tss is None else planned_tss
    week = (day - start).days // 7 + 1
    phase = next((x['row'].get('phase') for x in sessions if x['week'] == week and x['row'].get('phase')), '')
    slot = 1 + max((x['slot'] for x in sessions if x['date'] == day), default=0)
    after = dict(date=day, slot=slot, week=week, day=periodise.DAYS[day.weekday()], sport=sport, session=session,
                 name=session, hours=float(hours), planned_tss=tss, key=bool(key),
                 template=st['template'] if st else '', family='easy' if not key else 'key',
                 structure=st['structure'] if st else structure or '', zones=(st or {}).get('zones') or {}, steps=st['steps'] if st else [],
                 pinned=True, why='', row=dict(phase=phase) if phase else {}, adapted=False)
    reason = 'added by you' + (f': {note}' if note else '')
    change = dict(action='add', rule='you', date=day, slot=slot, to_date=None, before=None, after=after, reason=reason)
    evs, _ = events_mod.read(paths)
    warnings = _warnings(sessions, after, day, evs, folder, paths) + _running_warnings(paths, [*sessions, after], after, today)
    if estimated:
        warnings.append(f'Planned load estimated as an easy (Z2) {library.NOUN.get(sport, "session")}: {tss} TSS. '
                        'Give the TSS if it is harder.')
    wk = [x for x in sessions if x['week'] == week]
    wk_h, wk_tss = sum(x['hours'] for x in wk) + hours, sum(x['planned_tss'] or 0 for x in wk) + tss
    summary = (f"{'Added' if apply else 'Add'} {session} ({sport}, {hours:g} h, {tss:.0f} TSS) on {day:%a %d %b}; "
               f"week {week} becomes {wk_h:.1f} h / {wk_tss:.0f} TSS.")
    rev = _apply(paths, folder, meta, start, records, sessions, change, today, summary,
                 _taken_out(meta, (None, after))) if apply else None
    return result('plan.add', summary, changes=[dict(before=None, after=_brief(after), reason=reason,
                                                             **({'structure': after['structure']} if workout else {}))],
                  warnings=warnings, applied=apply, written=[os.path.join(folder, 'sessions.csv'), rev] if rev else [],
                  follow_up=['dashboard'], folder=folder, revision=rev)


@changes
def edit(paths, days, session=None, sport=None, hours=None, planned_tss=None, key=None, slot=None, folder=None,
         note='', apply=False, today=None, exercises=None, stage='max', workout=None):
    """Change what one or more sessions are (name, sport, hours, planned TSS, key), each kept on its day and in its
    slot: one revision for all of them. Give only the fields that change; at least one. exercises: each becomes a
    strength session of those exercises, prescribed for its own day (ADR 0035); the other fields still override. A
    session given another name, sport or time loses its written workout, which was for the old one. workout: its new
    steps as text, its time, load and, unless given, name and key from them (ADR 0068). hours alone: the planned TSS
    changes with the time, and so do the time in its name and a workout of one step."""
    today = today or clock.today(paths)
    if workout and (exercises or hours is not None):
        raise DataError('A workout has its own steps and time: give it without ' + ('exercises.' if exercises else 'hours.'))
    folder = _plan_on(paths, folder, days if isinstance(days, (list, tuple)) else [days], today)
    folder, meta, start, records, sessions = _plan(paths, folder, today)
    days = sorted(set(days if isinstance(days, (list, tuple)) else [days]))
    if not days:
        raise DataError('Which day? e.g. tl plan edit thu --session "Z2 ride 75 min"')
    fields: dict[str, object] = {}
    if session is not None:
        fields['session'] = ' '.join(str(session).split())
        if not fields['session']:
            raise DataError('session: say what it is, e.g. "Easy run 40 min"')
    if sport is not None:
        fields['sport'] = str(sport).strip().lower()
        if fields['sport'] not in SPORTS:
            raise DataError(f"sport: one of {', '.join(SPORTS)} (strength and the like are other), got {sport!r}")
    if hours is not None:
        if not (isinstance(hours, (int, float)) and 0 < hours <= 12):
            raise DataError(f'hours: more than 0 and at most 12, got {hours!r}')
        fields['hours'] = float(hours)
    if planned_tss is not None:
        if not (isinstance(planned_tss, (int, float)) and 0 <= planned_tss <= 1000):
            raise DataError(f'planned TSS: 0 to 1000, got {planned_tss!r}')
        fields['planned_tss'] = planned_tss
    if key is not None:
        fields['key'] = bool(key)
    if exercises:
        if fields.get('sport', 'other') != 'other':
            raise DataError('A strength session is sport other.')
        for d in days:   # every exercise checked up front, whatever the day's limits
            strength_session(paths, d, exercises, stage)
    if not fields and not exercises and not workout:
        raise DataError('What changes? Give --session, --sport, --hours, --tss, --key/--not-key, --workout or --exercises.')
    past = [d for d in days if d < today]
    if past:
        raise DataError(f"{past[0]:%a %d %b} has passed: a session can be edited from today on.")
    reason = 'edited by you' + (f': {note}' if note else '')
    evs, _ = events_mod.read(paths)
    batch, out, warnings = [], [], []
    for d in days:
        s = _pick(sessions, d, slot)
        made: dict[str, object] = {}
        if exercises:
            st = strength_session(paths, d, exercises, stage)
            made = dict(sport='other', session=st['name'], hours=st['hours'], planned_tss=st['planned_tss'],
                        steps=st['steps'], structure=st['structure'], template=st['template'], zones={})
        if workout:
            made = written_workout(paths, meta, str(fields.get('sport') or s['sport']), workout)
        if hours is not None and not made and s['hours'] > 0 and (sport is None or fields['sport'] == s['sport']):
            made = _retimed(paths, meta, s, float(hours), keep_steps=session is None)
        after = dict(s, **{**made, **fields})
        after['name'] = after['session']
        if 'steps' not in made and (s['structure'] or s['steps']) and any(after[k] != s[k] for k in ('session', 'sport', 'hours')):
            after.update(structure='', steps=[], zones={}, template=s['template'] if s['template'] == 'race' else '')
            warnings.append(f"{d:%a %d %b}: its written workout ({s['structure'] or 'steps'}) was for {s['session']}, so it is taken out.")
        if all(after.get(k) == s.get(k) for k in list(fields) + list(made if exercises or workout else ())):
            continue
        batch.append(dict(action='replace', rule='you', date=d, slot=s['slot'], to_date=None, before=s, after=after,
                          reason=reason))
        out.append(dict(before=_brief(s), after=_brief(after), reason=reason, **({'structure': after['structure']} if workout else {})))
        found = _warnings([x for x in sessions if x is not s], after, d, evs, folder, paths)
        if s['sport'] != 'run' or after['hours'] > s['hours']:   # less running is never a jump
            changed = {(c['before']['date'], c['before']['slot']): c['after'] for c in batch}
            found += _running_warnings(paths, [changed.get((x['date'], x['slot']), x) for x in sessions], after, today)
        warnings += [w for w in found if w not in warnings]
    if not batch:
        raise DataError('Nothing changes: the session' + ('s already are' if len(days) > 1 else ' already is') + ' that.')
    what = batch[0]['before']['session'] if len(batch) == 1 else f'{len(batch)} sessions'
    shown = ', '.join(format(c['date'], '%a %d %b') for c in batch[:4])
    more = f' and {len(batch) - 4} more' if len(batch) > 4 else ''
    summary = f"{'Edited' if apply else 'Edit'} {what} ({shown}{more})."
    rev = _apply(paths, folder, meta, start, records, sessions, batch, today, summary,
                 _taken_out(meta, *((c['before'], c['after']) for c in batch))) if apply else None
    return result('plan.edit', summary, changes=out, warnings=warnings, applied=apply,
                  written=[os.path.join(folder, 'sessions.csv'), rev] if rev else [], follow_up=['dashboard'],
                  folder=folder, revision=rev)


def _retimed(paths, meta, s, hours, keep_steps):
    """The fields that follow a session's time: its TSS in proportion, the time its name states, and a workout that is
    one steady step. Intervals can't be stretched, so edit takes those out."""
    out = dict(session=library.retimed(s['session'], s['hours'], hours), planned_tss=round((s['planned_tss'] or 0) * hours / s['hours']))
    if keep_steps and len(s['steps']) == 1 and s['steps'][0][0] not in ('repeat', 'exercise'):
        one = library.finish(s['sport'], dict(steps=[(round(hours * 60), *s['steps'][0][1:])]), _thresholds(paths, meta))
        out.update({k: one[k] for k in ('steps', 'structure', 'zones', 'planned_tss')})
    return out


# ---------------------------------------------------------------- a new plan
def next_monday(today):
    """When a new plan starts unless told otherwise: the next Monday, today if it is one."""
    return today + timedelta(days=(7 - today.weekday()) % 7)


GOALS = ('event', 'ftp', 'pace', 'fitness')   # a race or test in events.csv; or one tl plan new adds: an FTP or
                                              # threshold pace by a date, or general fitness (a check on a date)
FITNESS_DISCIPLINE = {'bike': 'road_race', 'run': 'half'}   # general fitness: a few hours' steady work, not a test


def goal_event(kind, end, value=None, sport=None):
    """The events.csv fields of the goal tl plan new adds for a goal that isn't a race: an FTP or threshold pace to reach
    by end (a test that day), or general fitness (a check that day, planned as a few hours' steady event)."""
    if kind not in GOALS[1:]:
        raise DataError(f"goal: one of {', '.join(GOALS[1:])} (or name an event with --event), got {kind!r}")
    if not end:
        raise DataError('By when? Give the goal a date (--end YYYY-MM-DD).')
    if kind == 'ftp':
        try:
            w = float(value)
        except (TypeError, ValueError):
            raise DataError(f'goal ftp: the watts to reach, e.g. ftp=320, got {value!r}')
        if not 50 <= w <= 600:
            raise DataError(f'goal ftp: {w:g} W is not an FTP')
        return dict(name=f'FTP test: {w:g} W goal', start=str(end), type='test', priority='A', sport='bike',
                    target=f'{w:g} W', notes='The goal of a plan made by tl plan new.')
    if kind == 'pace':
        if not re.fullmatch(r'\d{1,2}:[0-5]\d', str(value or '').strip()):
            raise DataError(f'goal pace: a threshold pace per km to reach, m:ss (e.g. pace=4:05), got {value!r}')
        return dict(name=f'Threshold pace test: {value}/km goal', start=str(end), type='test', priority='A', sport='run',
                    target=f'{value}/km', notes='The goal of a plan made by tl plan new.')
    sport = sport if sport in FITNESS_DISCIPLINE else 'bike'
    return dict(name='Fitness check', start=str(end), type='test', priority='A', sport=sport,
                discipline=FITNESS_DISCIPLINE[sport], notes='The goal of a plan made by tl plan new: general fitness.')


def week_availability(weekday_h=None, weekend_h=None, rest_days=(), days=None):
    """{Mon..Sun: hours} from hours on a weekday and a weekend day, rest days (0 h), then days' own hours on top. {}
    when nothing is given (no availability.csv: every day open)."""
    out = {}
    for i, d in enumerate(periodise.DAYS):
        h = weekend_h if i >= 5 else weekday_h
        if h is not None:
            out[d] = float(h)
    for r in rest_days or ():
        rd = next((x for x in periodise.DAYS if str(r).strip().lower()[:3] == x.lower()), None)
        if rd is None:
            raise DataError(f"rest days: Mon..Sun, got {r!r}")
        out[rd] = 0.0
    for k, v in (days or {}).items():
        kd = next((x for x in periodise.DAYS if str(k).strip().lower()[:3] == x.lower()), None)
        if kd is None:
            raise DataError(f"days: Mon..Sun, got {k!r}")
        if v is not None:
            out[kd] = float(v)
    for d, h in out.items():
        if h < 0 or h > 16:
            raise DataError(f'{d}: {h:g} h is not hours in a day')
    if out and len(out) < 7:
        missing = [d for d in periodise.DAYS if d not in out]
        raise DataError(f"Hours for every day, or none: {', '.join(missing)} missing (give weekday and weekend hours).")
    if out and not any(out.values()):
        raise DataError('Every day is a rest day: give some hours.')
    return out


def folder_name(start, name):
    """plans/<YYYY_MM_DD> <name>: the plan's name, made safe for a folder ("plan" without one)."""
    safe = re.sub(r'\s+', ' ', re.sub(r'[^\w\s().,+-]', ' ', name or '')).strip()[:60].strip(' .')
    return f'{start:%Y_%m_%d} {safe or "plan"}'


def _new_dates(paths, dates, today):
    """Your time with the builder's marked days over it (ADR 0064), or None when it marked none."""
    if not dates:
        return None
    ahead = {d: v for d, v in dates.items() if str(d) >= str(today)}   # a day kept in the builder that has passed
    return your_time.merged(paths, ahead, today)[1] if ahead else None


def _new_goal(paths, event_id, goal, start):
    """(the plan's goal event, the same if tl plan new adds it to events.csv else None): event_id, else goal (the
    fields of one to add), else the next A race from start."""
    evs, problems = events_mod.read(paths)
    if problems:
        raise DataError(f'events.csv has {len(problems)} problem(s); fix them first:', problems)
    if event_id:
        target = events_mod.find(evs, event_id)
        if not target:
            raise DataError(f'No event has the id {event_id!r}: tl events lists them.', code='not_found')
        if target['type'] not in ('race', 'test'):
            raise DataError(f"{target['name']} is a {target['type']}: a plan is for a race or a test.")
        return target, None
    if goal:
        added, bad = events_mod.prepare_add(paths, dict(dict(type='race', priority='A'), **goal))
        if bad:
            raise DataError(f'The goal has {len(bad)} problem(s):', bad)
        if added['type'] not in ('race', 'test'):
            raise DataError(f"The goal is a {added['type']}: a plan is for a race or a test.")
        return added, added
    target = next((e for e in sorted(evs, key=lambda e: e['start'])
                   if e['type'] == 'race' and e['priority'] == 'A' and e['status'] != 'dns' and e['start'] >= str(start)), None)
    if not target:
        raise DataError('What is the plan for? Name a race with --event <id> (tl events add adds one), or give a '
                        'goal: --goal ftp=320, --goal pace=4:05 or --goal fitness, with --end.')
    return target, None


def _new_warnings(paths, today, start, target, added, replace=False):
    """(what to know before a new plan is made: a goal it adds, a very short or long plan, the plans it takes over from;
    the plan it cuts short, if any; the plans it replaces, to archive)."""
    weeks_n = ((date.fromisoformat(target['start']) - start).days // 7) + 1
    warnings = []
    if added:
        warnings.append(f"Adds {added['type']} {added['name']!r} on {added['start']} to your events: the day the plan "
                        'builds to.')
    if weeks_n < 6:
        warnings.append(f'{weeks_n} weeks is short for a plan: it is mostly the taper. Six or more give room to build.')
    elif weeks_n > 36:
        warnings.append(f'{weeks_n} weeks is long: Base fills the extra weeks. A shorter plan, then another, adapts '
                        'better to what changes on the way.')
    gone, ends = _overlapping(paths, start, date.fromisoformat(target.get('end') or target['start']), today, replace)
    for f in gone:
        warnings.append(f'Replaces {os.path.basename(f)}, which goes to plans/archive (tl plan restore brings it back).')
    if ends:
        warnings.append(f'{os.path.basename(ends[0])} ends on {start - timedelta(days=1):%a %d %b}, the day before this '
                        f'plan starts: its {ends[1]} session(s) from then are taken out (one plan at a time; they are kept '
                        'in its revisions).')
    return warnings, ends and ends[0], gone


def _overlapping(paths, start, end, today, replace):
    """A new plan from start to end: (the plans that start in it, refused unless replace, which archives them; (the plan
    it cuts short, how many of its sessions it takes over) when one runs past start, else None)."""
    gone = folders.in_the_way(paths, start, end)
    if gone and not replace:
        f, on = gone[0], (folders.span(gone[0]) or (start,))[0]
        raise DataError(f'{os.path.basename(f)} starts on {on:%a %d %b %Y}, on a day this plan would hold: plans run '
                        f'one after another. Replace it (--replace archives it), or start this one after it ends '
                        f'({_last_day(paths, f, today):%d %b %Y}).')
    current = revise.find_plan(paths, start - timedelta(days=1))
    if not current:
        return gone, None
    n = sum(1 for s in _plan(paths, current, today)[4] if s['date'] >= start)
    return gone, (current, n) if n else None


def _own_sessions(paths, sources, start, end, today):
    """The sessions of these plans that are the athlete's own from start (or today) up to the goal's day, as sessions.csv
    rows for a new plan to build around, and the weeks they set. Their own: added, moved or edited (pinned), or any
    session of a plan written by hand; not a race, which events.csv has."""
    rows, weeks = [], {}
    for f in sources:
        _, meta, _, _, sessions = _plan(paths, f, today)
        for s in sessions:
            if not max(start, today) <= s['date'] < end or s['template'] == 'race' or not s['hours'] \
                    or not (s['pinned'] or meta['mode'] != 'generate'):
                continue
            rows.append(dict.fromkeys(build.SESSION_COLUMNS, '') | dict(
                day=s['day'], slot=s['slot'], date=str(s['date']), sport=s['sport'], session=s['session'], hours=s['hours'],
                planned_tss=round(s['planned_tss'] or 0), key=int(bool(s['key'])), template=s['template'],
                structure=s['structure'], steps=workout_mod.encode(s['steps']), pinned=1,
                why=s['why'] or f'Yours, kept from {os.path.basename(f)}.'))
        weeks.update({k: v for k, v in (meta.get('weeks') or {}).items() if str(start) <= k < str(end)})
    return rows, weeks


def goal_check(paths, th, event, today):
    """How likely a test's target is by its day (plan/realism.py, ADR 0069), or None: only an FTP ("320 W") or a threshold
    pace ("4:05/km") can be judged so, not a race. Without a target, the one in its name: "FTP test (320 W)"."""
    target, day = str(event.get('target') or ''), date.fromisoformat(event['start'])
    if event.get('type') != 'test':
        return None
    if not target.strip():
        named = re.findall(r'(?<![\w.:])(?:\d{2,3}\s*W|\d{1,2}:[0-5]\d\s*/\s*km)\b', str(event.get('name') or ''))
        target = named[0] if len(named) == 1 else ''
    watts, pace = re.fullmatch(r'\s*(\d+(?:\.\d+)?)\s*W\s*', target, re.I), re.fullmatch(r'\s*(\d{1,2}:[0-5]\d)\s*/\s*km\s*', target)
    if watts and event.get('sport') == 'bike':
        kind, field, goal, pick = 'ftp', 'ftp_w', float(watts[1]), max
    elif pace and event.get('sport') == 'run':
        kind, field, goal, pick = 'pace', 'run_threshold_pace', thr.seconds(pace[1]), min
    else:
        return None
    since, held = str(today - timedelta(days=3 * 365)), []
    try:
        hist = (config.raw(paths).get('thresholds') or {}).get('history') or []
        held = [thr.value(field, e[field]) for e in hist
                if isinstance(e, dict) and e.get(field) and since <= str(e.get('from')) <= str(today)]
    except (DataError, ConfigError, AttributeError, ValueError):   # no readable history: judged without it
        held = []
    now = th.get(field)
    return realism.check(kind, thr.value(field, now) if now else None, goal, (day - today).days // 7, pick(held) if held else None)


def _last_day(paths, folder, today):
    sessions = _plan(paths, folder, today)[4]
    return max((s['date'] for s in sessions), default=today)


def _new_settings(approach, long_day, availability, hours_min, hours_max, max_key, strength, equipment):
    """A new plan's settings checked: (its long day as Mon..Sun, the hours each day, the most hours a week)."""
    if approach not in APPROACHES:
        raise DataError(f"approach: one of {', '.join(APPROACHES)}")
    day = next((d for d in periodise.DAYS if str(long_day).strip().lower()[:3] == d.lower()), None)
    if day is None:
        raise DataError(f"long day: one of {', '.join(periodise.DAYS)}, got {long_day!r}")
    long_day = day
    availability = {d: float(h) for d, h in (availability or {}).items()}
    if hours_max is None and availability:
        hours_max = round(sum(availability.values()), 1)
    if not hours_max or hours_max <= 0:
        raise DataError('Hours a week: give the most (--hours 8), or the hours you have each day.')
    if hours_min is not None and hours_min > hours_max:
        raise DataError(f'Hours a week: the least ({hours_min:g}) is more than the most ({hours_max:g}).')
    if availability and availability.get(long_day, 1) == 0:
        raise DataError(f'The long session is on {long_day}, a rest day: choose another day for it.')
    if max_key is not None and (not isinstance(max_key, int) or isinstance(max_key, bool) or not 0 <= max_key <= 4):
        raise DataError(f'hard sessions a week: 0 to 4, got {max_key!r}')
    if strength not in ('auto', 'off', 0, 1, 2) or isinstance(strength, bool):
        raise DataError(f'strength: auto, off, 1 or 2 sessions a week, got {strength!r}')
    if equipment not in strength_mod.EQUIPMENT:
        raise DataError(f"equipment: one of {', '.join(strength_mod.EQUIPMENT)}, got {equipment!r}")
    return long_day, availability, hours_max


def _new_weeks(s, before):
    """Each week of a built plan: its phase, hours (without races and tests), TSS, fitness at its end, hard sessions,
    what the athlete set, and what the plan it takes over from had."""
    projected = {w['week']: round(w['ctl_end'], 1) for w in s.get('plan_weeks') or [] if w.get('ctl_end') is not None}
    return [dict(week=w['week'], start=w['start'], phase=w['phase'], recovery=w.get('recovery', False),
                  hours=round(sum(x['hours'] for x in s.get('sessions', []) if x['week'] == w['week']
                                  and not x['name'].startswith(('RACE', 'TEST'))), 1),
                  tss=round(sum(x['planned_tss'] for x in s.get('sessions', []) if x['week'] == w['week'])),
                  ctl_end=projected.get(w['week']), set=w.get('set'),
                  keys=[x['name'] for x in s.get('sessions', []) if x['week'] == w['week'] and x['key']
                        and not x['name'].startswith(('RACE', 'TEST'))],
                  before=before['weeks'].get(w['start']) if before else None)
             for w in s.get('weeks', [])]


@changes
def new(paths, hours_max=None, event_id=None, start=None, hours_min=None, approach='balanced', sports=None, long_day='Sat',
        working=None, apply=False, today=None, run_minimum=True, strength='auto', equipment='dumbbells', name=None,
        goal=None, availability=None, max_key=None, dates=None, replace=False, keep_mine=False, weeks=None, full=False):
    """A generated plan (ADR 0024, 0025, 0061): plan.json, and availability.csv when given, in a new folder
    "<start> <name>", then built. The goal: event_id (a race or test in events.csv), else goal (events.csv fields of
    one to add: goal_event()), else the next A race. availability: {Mon..Sun: hours} (week_availability());
    hours_max defaults to its sum. Without apply it is built in a temporary folder to show what it would be, and
    nothing is kept; with apply a goal to add is written to events.csv too, and dates (days to mark in your time,
    ADR 0064: {YYYY-MM-DD: dict(max_h, ...) or None}) to availability.csv.
    ADR 0067: replace: a plan that starts on a day of this one is archived instead of in the way. keep_mine: the
    athlete's own sessions and set weeks in the plans it takes over from stay, and it is built around them. weeks: set
    weeks, as plan.json has them (ADR 0066). full: every session in the result, not the first two weeks."""
    today = today or clock.today(paths)
    start = start or next_monday(today)
    if start.weekday() != 0:
        raise DataError(f'A plan starts on a Monday; {start:%a %d %b} is a {start:%A}.')
    long_day, availability, hours_max = _new_settings(approach, long_day, availability, hours_min, hours_max, max_key,
                                                      strength, equipment)
    target, added = _new_goal(paths, event_id, goal, start)
    if target['start'] <= str(start):
        raise DataError(f"{target['name']} is on {target['start']}, before the plan would start ({start}).")
    folder = os.path.join(paths.plans, folder_name(start, name))
    warnings, cut, gone = _new_warnings(paths, today, start, target, added, replace)
    end = date.fromisoformat(target['start'])
    mine, set_weeks = _own_sessions(paths, gone + ([cut] if cut else []), start, end, today)
    if apply and os.path.exists(folder) and folder not in gone:
        raise DataError(f'{folder} already exists: give the plan another name or start, or move that folder away first.')
    st = False if strength in ('off', 0) else dict(sessions=strength, equipment=equipment)
    meta = dict(mode='generate', name=(name or '').strip() or None, start=str(start), analysis_run=None,
                sport=(sports or [None])[0], goal=dict(event_id=target['id']), weekly_hours=dict(min=hours_min, max=hours_max),
                approach=approach, sports=sports or [], long_day=long_day, run_minimum=bool(run_minimum),
                max_key_sessions=max_key, working=working or {}, strength=st,
                weeks={k: v for k, v in {**(set_weeks if keep_mine else {}), **(weeks or {})}.items() if v},
                notes=f"Made by tl plan new for {target['name']}.")
    meta = {k: v for k, v in meta.items() if v not in (None, [], {})}
    meta['weekly_hours'] = {k: v for k, v in meta['weekly_hours'].items() if v is not None}
    problems = build.check_generate_keys(dict(meta))
    if problems:
        raise DataError(f'The plan has {len(problems)} problem(s):', problems)
    before = _weeks_before(paths, gone + ([cut] if cut else []), start, end, today)
    if mine and keep_mine:
        warnings.append(f"Built around {len(mine)} session{'s' if len(mine) > 1 else ''} of your own from the plan it takes over from.")
    elif mine:
        warnings.append(f"{len(mine)} session{'s' if len(mine) > 1 else ''} you added, moved or edited in the plan it takes over "
                        "from won't be in this one (--keep-mine keeps them).")
    avail_rows = [dict(day_or_date=d, max_h=f'{h:g}', sport='', slots='', notes='rest day' if not h else '')
                  for d, h in availability.items()]
    work = folder if apply else tempfile.mkdtemp(prefix='tl-plan-')
    wrote_event, marks, time_was = False, _new_dates(paths, dates, today), None
    moved: list[tuple[str, str]] = []
    made = False
    try:
        if apply:
            for f in gone:
                moved.append((f, folders.move_to_archive(paths, f)))
        if added and apply:
            events_mod.add(paths, added)
            wrote_event = True
        os.makedirs(work, exist_ok=True)
        made = True
        files.write_json(os.path.join(work, 'plan.json'), meta, indent=2)
        if avail_rows:
            files.write_csv(os.path.join(work, 'availability.csv'), AVAIL_COLUMNS,
                            [[r[c] for c in AVAIL_COLUMNS] for r in avail_rows])
        if mine and keep_mine:
            files.write_csv(os.path.join(work, 'sessions.csv'), build.SESSION_COLUMNS, [list(r.values()) for r in mine])
        _, s = build.build(paths, work, extra_events=[added] if added and not apply else [], dates=marks)
        if apply and marks is not None:
            time_was = your_time.snapshot(paths)
            your_time.write(paths, marks)
        if apply and cut:
            _end_plan(paths, cut, start - timedelta(days=1), today, os.path.basename(folder))
    except BaseException:   # Ctrl-C too
        if apply:
            if made:
                shutil.rmtree(folder, ignore_errors=True)   # a failed build leaves no half-made plan behind
            for f, to in moved:
                os.rename(to, f)
            if wrote_event:
                events_mod.remove(paths, added['id'])
            if time_was is not None:
                your_time.put_back(paths, time_was)
        raise
    finally:
        if not apply:
            shutil.rmtree(work, ignore_errors=True)
    sm = s.get('summary') or {}
    warnings += [d['message'] for d in s.get('decisions', []) if d.get('severity') == 'warn']
    check = goal_check(paths, {**_thresholds(paths, {}), **(working or {})}, target, today)
    if check and check['level'] != 'likely':
        warnings.insert(0, check['text'])
    own_days = {(r['date'], r['session']) for r in mine} if keep_mine else set()
    weeks_out = _new_weeks(s, before)
    title = meta.get('name') or f"the plan for {target['name']}"
    summary = (f"{'Made' if apply else 'Make'} {title}: {len(weeks_out)} weeks, {approach}, for {target['name']} "
               f"({target['start']}) from {start:%a %d %b}, up to {hours_max:g} h a week.")
    changes = [dict(before=None, after=dict(folder=folder, plan=meta, availability=availability or None))]
    if added:
        changes.append(dict(before=None, after=dict(event={k: v for k, v in added.items() if not k.startswith('_')})))
    return result('plan.new', summary, changes=changes,
                  warnings=warnings, applied=apply, written=([folder] + ([events_mod.file_path(paths)] if added else []) + ([cut] if cut else [])
                           + [to for _, to in moved]) if apply else [],
                  ends=os.path.basename(cut) if cut else None, archives=[os.path.basename(f) for f in gone], follow_up=['analyse' if added else 'dashboard'],
                  folder=folder, name=meta.get('name'), event=dict(id=target['id'], name=target['name'],
                                                                 start=target['start'], type=target['type'], added=bool(added)),
                  phases=s.get('phases', []), weeks=weeks_out, ramp_cap=sm.get('ramp_cap'), availability=availability,
                  start_ctl=round(s.get('start_ctl') or 0, 1), ctl_at_event=sm.get('ctl_at_event'), goal_ctl=s.get('goal'),
                  goal_ctl_date=s.get('goal_date'), goal_check=check, before=before and {k: v for k, v in before.items() if k != 'weeks'},
                  own=dict(sessions=len(mine), kept=bool(mine and keep_mine)),
                  sessions=[dict(date=str(x['date']), sport=x['sport'], session=x['name'], hours=x['hours'],
                                 planned_tss=x['planned_tss'], key=bool(x['key']),
                                 **({'structure': x['structure'], 'yours': (str(x['date']), x['name']) in own_days} if full else {}))
                            for x in s.get('sessions', [])[:None if full else 14]])


def _weeks_before(paths, sources, start, end, today):
    """What the plans a new one takes over from had planned for its days, to compare: dict(plans, hours, tss, ctl_at_event
    (None when they don't reach the goal's day), weeks); None without any."""
    weeks: dict[str, dict] = {}
    ctl = None
    for f in sources:
        for k, v in folders.weeks_of(_plan(paths, f, today)[4], start).items():
            w = weeks.setdefault(k, dict(hours=0, tss=0))
            weeks[k] = dict(hours=round(w['hours'] + v['hours'], 1), tss=w['tss'] + v['tss'])
        for r in files.read_csv(os.path.join(f, 'plan_schedule.csv')):
            if r.get('date') == str(end) and r.get('projected_ctl'):
                ctl = round(float(r['projected_ctl']), 1)
    if not weeks:
        return None
    return dict(plans=[os.path.basename(f) for f in sources], hours=round(sum(w['hours'] for w in weeks.values()), 1),
                tss=round(sum(w['tss'] for w in weeks.values())), ctl_at_event=ctl, weeks=weeks)


# ---------------------------------------------------------------- adapt (ADR 0026), in the operations' shape
ACTIONS = ('drop', 'move', 'replace')


@changes
def adapt(paths, folder=None, apply=False, today=None):
    """tl plan adapt as an operation: what was done against the plan and the changes it proposes (written with
    apply, the previous version kept). The full proposal is under "detail". It needs today's analysis: what was
    done since an older one isn't in it, and its "today" has passed."""
    today = today or clock.today(paths)
    as_of = runs.latest(paths).as_of
    if as_of and as_of < str(today):
        raise DataError(f'The latest analysis is from {as_of}: run tl refresh (or tl analyse) first, so the plan is '
                        'adapted to today.', code='needs_analysis')
    r = revise.propose(paths, folder, apply=apply)
    acts = [c for c in r['changes'] if c['action'] in ACTIONS]
    n = len(acts)
    summary = (f"{'Applied' if r['applied'] else 'Propose'} {n} change{'s' if n != 1 else ''} to the plan."
               if n else 'No changes: the plan stands.')
    return result('plan.adapt', summary, changes=acts, warnings=r['more_running'], applied=bool(r['applied']),
                  written=[r['applied']] if r['applied'] else [], follow_up=['dashboard'], folder=r['folder'],
                  revision=r['applied'], detail=r)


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


def revisions(paths, folder=None, today=None):
    """(the plan folder's name, its kept versions newest first) for tl plan undo --list."""
    folder = _plan(paths, folder, today or clock.today(paths))[0]
    return os.path.basename(folder), revise.revisions(folder)


@changes
def undo(paths, to=None, folder=None, apply=False, today=None):
    """Put back the plan as it was before its last change (or before revision `to`, from tl plan undo --list).
    The current version is kept as a revision, so an undo can be undone the same way."""
    today = today or clock.today(paths)
    folder, meta, start, _records, sessions = _plan(paths, folder, today)
    revs = revise.revisions(folder)
    if not revs:
        raise DataError(f'{os.path.basename(folder)} has no earlier version: nothing has changed it yet.', code='not_found')
    rev = next((r for r in revs if r['name'] == to), None) if to else revs[0]
    if rev is None:
        raise DataError(f"No revision {to!r} in {os.path.basename(folder)}; it has: "
                        + ', '.join(r['name'] for r in revs[:10]), code='not_found')
    old = [revise.normalise(r, start, meta) for r in files.read_csv(os.path.join(rev['path'], 'sessions.csv'))]
    later = next(((on, f) for on, f in plan_folders.dated(paths) if on > start), None)
    if later and any(x['date'] >= later[0] for x in old):
        raise DataError(f"That version of {os.path.basename(folder)} runs into {os.path.basename(later[1])}, which starts on "
                        f"{later[0]:%a %d %b}: plans run one after another, so it can't come back while that one is there.")
    diff = _diff(sessions, old, workouts=True)
    inputs = _inputs_diff(folder, rev['path']) if os.path.exists(os.path.join(rev['path'], 'plan.json')) else []
    what = (f"undoing {rev['summary'].rstrip('.')!r}" if rev['summary'] and not rev['undo_of']
            else f"redoing what {rev['undo_of']} undid" if rev['undo_of'] else f"the version kept as {rev['name']}")
    later = revs[:revs.index(rev)]
    warnings = []
    if later:
        warnings.append(f'{len(later)} later change(s) are undone with it: '
                        + '; '.join(r['summary'] or r['name'] for r in later[:5]) + '.')
    past = [d for d in diff if (d['before'] or d['after'])['date'] < str(today)]
    if past:
        warnings.append(f'{len(past)} of these sessions are before today: the plan for those days changes too.')
    days = revise.your_time_before(paths, [r['path'] for r in later] + [rev['path']])
    if not diff and not inputs and not days:
        return result('plan.undo', f"Nothing to undo: {os.path.basename(folder)} is the same as {rev['name']}.",
                      folder=folder, revision=rev['name'], revisions=revs[:10])
    summary = f"{'Restored' if apply else 'Restore'} the plan from {rev['name']}, {what}: {len(diff)} session(s) change." + (' Its settings change too.' if inputs else '')
    if days:   # the days marked in your time that go back with it (ADR 0064)
        summary += f" {len(days)} day(s) of your time go back as they were: {', '.join(sorted(days)[:5])}" \
                   + (' and more.' if len(days) > 5 else '.')
    kept = revise.restore(paths, folder, meta, start, rev['path'], today, summary,
                          later=[r['path'] for r in later]) if apply else None
    written = [os.path.join(folder, 'sessions.csv'), kept] + ([paths.availability_file] if days else [])
    return result('plan.undo', summary, changes=diff + inputs, warnings=warnings, applied=apply,
                  written=written if kept else [], follow_up=['dashboard'], your_time=days,
                  folder=folder, revision=rev['name'], revisions=revs[:10])



# ---------------------------------------------------------------- a generated plan's settings and availability
SETTING_KEYS = ('weekly_hours', 'approach', 'long_day', 'sports', 'run_minimum', 'max_key_sessions', 'strength', 'goal')
SHOWN_KEYS = SETTING_KEYS + ('weeks', 'skipped')   # what tl plan settings lists: these two have commands of their own
INPUT_FILES = ('plan.json', 'availability.csv')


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
                shutil.copy2(os.path.join(folder, f), os.path.join(work, f))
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
                           [revise.normalise(r, start, new_meta) for r in rows], s, today)
        run_dir, hist, goal, _, gap_days, ctl0, atl0 = build.starting_state(paths, new_meta, start)
        build.schedule(work, new_meta, start, run_dir, hist, gap_days, ctl0, atl0, goal)
        new = [revise.normalise(r, start, new_meta) for r in rows]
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
                    shutil.copy2(os.path.join(work, f), os.path.join(folder, f))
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
    for f in os.listdir(rev):
        if f != 'changes.json':
            shutil.copy2(os.path.join(rev, f), os.path.join(folder, f))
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


# ---------------------------------------------------------------- one plan at a time; rebuild (ADR 0063)
def _end_plan(paths, folder, on, today, replaced_by=None):
    """End a plan on `on`: its sessions after it are taken out, plan.json says when (and which plan took over), and
    the schedule is projected again. The current version is kept as a revision first. Returns that revision."""
    folder, meta, start, records, sessions = _plan(paths, folder, today)
    summary = f'Ended on {on}' + (f' as {replaced_by} took over' if replaced_by else '') + '.'
    rev = revise.keep_version(folder, today, summary)
    try:
        header = list(records[0]) if records else list(build.SESSION_COLUMNS)
        files.write_csv(os.path.join(folder, 'sessions.csv'), header,
                        [[s['row'].get(c, '') for c in header] for s in sessions if s['date'] <= on])
        pj = files.read_json(os.path.join(folder, 'plan.json')) or {}
        pj.update(ended=str(on), **({'replaced_by': replaced_by} if replaced_by else {}))
        files.write_json(os.path.join(folder, 'plan.json'), pj, indent=2)
        tpath = os.path.join(folder, 'plan_targets.csv')
        if os.path.exists(tpath):
            rows = files.read_csv(tpath)
            cols = list(rows[0]) if rows else build.TARGET_COLUMNS
            files.write_csv(tpath, cols, [[r.get(c, '') for c in cols] for r in rows if r.get('start', '') <= str(on)])
        meta = build.read_plan_json(folder)
        run_dir, hist, goal, _, gap_days, ctl0, atl0 = build.starting_state(paths, meta, start)
        build.schedule(folder, meta, start, run_dir, hist, gap_days, ctl0, atl0, goal)
    except BaseException:   # Ctrl-C too: put the plan back as it was, keep nothing of this attempt
        for f in os.listdir(rev):
            if f != 'changes.json':
                shutil.copy2(os.path.join(rev, f), os.path.join(folder, f))
        shutil.rmtree(rev, ignore_errors=True)
        raise
    return rev


@changes
def end(paths, on=None, folder=None, apply=False, today=None):
    """End a plan on a day (ADR 0063): by default the first plan that runs into a later one, the day before that one
    starts. Its sessions after that day are taken out (kept in its revisions)."""
    today = today or clock.today(paths)
    plans = plan_folders.dated(paths)
    if folder:
        folder = os.path.abspath(folder)
    else:   # the plan in force (or the next) when it runs into the plan after it; plans in the past stay as they are
        chain = [(d, f) for d, f in plans if f in plan_folders.ahead(paths, today)]
        folder = next((f for (_, f), (on2, _) in zip(chain, chain[1:]) if _last_day(paths, f, today) >= on2),
                      _in_force_or_next(paths, today))
    if not folder:
        raise DataError('No plan to end.', code='not_found')
    folder, _meta, start, _records, sessions = _plan(paths, folder, today)
    later = next(((d, f) for d, f in plans if d > start), None)   # by date: paths may be spelled differently
    if on is None:
        if not later:
            raise DataError(f'Say the day {os.path.basename(folder)} ends: --on YYYY-MM-DD.')
        on = later[0] - timedelta(days=1)
    if on < start:
        raise DataError(f"{os.path.basename(folder)} starts on {start:%a %d %b %Y}: it can't end before that.")
    gone = [s for s in sessions if s['date'] > on]
    if not gone:
        return result('plan.end', f'Nothing to end: {os.path.basename(folder)} has no sessions after {on:%a %d %b %Y}.',
                      folder=folder, on=str(on))
    by = os.path.basename(later[1]) if later and later[0] == on + timedelta(days=1) else None
    warnings = []
    if on < today:
        warnings.append(f'It ends before today: {sum(1 for s in gone if s["date"] < today)} of these sessions are in '
                        'the past, and the plan for those days changes too.')
    if later and on >= later[0]:
        warnings.append(f'{os.path.basename(later[1])} starts on {later[0]:%a %d %b}: the two plans still share days.')
    summary = (f"{'Ended' if apply else 'End'} {os.path.basename(folder)} on {on:%a %d %b %Y}"
               + (f', the day before {by} starts' if by else '') + f': its {len(gone)} session(s) after that are taken '
               'out, kept in its revisions.')
    rev = _end_plan(paths, folder, on, today, by) if apply else None
    return result('plan.end', summary, changes=[dict(before=_brief(s), after=None, date=str(s['date'])) for s in gone],
                  warnings=warnings, applied=apply, written=[folder, rev] if rev else [], follow_up=['dashboard'],
                  folder=folder, on=str(on), replaced_by=by, revision=rev)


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


AVAIL_COLUMNS = ['day_or_date', 'max_h', 'sport', 'slots', 'notes']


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


# ---------------------------------------------------------------- threshold tests (ADR 0053)
TESTABLE = {'bike': 'ftp_w', 'run': None, 'swim': 'swim_css'}   # run: the threshold the athlete uses (actions.fields_for)


def _test_after(s, sport, protocol, th):
    t = library.finish(sport, library.test_session(sport, protocol), th)
    return dict(s, sport=sport, session=t['name'], name=t['name'], hours=t['hours'], planned_tss=t['planned_tss'],
                key=True, template=t['template'], family='test', structure=t['structure'], zones=t['zones'],
                steps=t['steps'], pinned=True)


def _instead_of_test(s, th):
    """A threshold session in a test's place, of about its time (an endurance one if none fits)."""
    tid = {'bike': 'bike_threshold', 'run': 'run_threshold'}.get(s['sport'])
    k = None
    for work in (20, 16):
        k = library.key_session(tid, work, 3, pad_to_h=s['hours']) if tid else None
        if k and library.minutes(k['steps']) <= s['hours'] * 60 + 0.3:
            break
        k = None
    k = k or library.easy(s['sport'], max(0.5, s['hours']))
    t = library.finish(s['sport'], k, th)
    return dict(s, session=t['name'], name=t['name'], hours=t['hours'], planned_tss=t['planned_tss'],
                key=bool(k.get('key')), template=t['template'], family=k['family'], structure=t['structure'],
                zones=t['zones'], steps=t['steps'], pinned=True)


@changes
def tests(paths, folder=None, apply=False, today=None):
    """Put the threshold tests the actions call for (ADR 0053) into a plan: on each test day from today to its end,
    the sport's easy session there (else its key one) becomes the test, in the protocol of test_protocol in
    config.json; a day without one gets the test added. A test already planned near a due day stays; one closer to
    another than that is a hard session that measures nothing new, so it becomes threshold work of about its time.
    By default the newest plan from today (one that starts later counts)."""
    today = today or clock.today(paths)
    if not folder:
        ahead = plan_folders.ahead(paths, today)
        folder = ahead[-1] if ahead else None
    folder, meta, start, records, sessions = _plan(paths, folder, today)
    run_dir = runs.latest_run(paths)
    if not run_dir:
        raise DataError('No analysis yet: run tl analyse first.', code='not_found')
    m = runs.Run(run_dir).metrics
    if 'measured' not in m:
        raise DataError('The last analysis is older than this: run tl analyse first.', code='needs_analysis')
    cfg = config.load_optional(paths)
    evs, problems = events_mod.read(paths)
    if problems:
        raise DataError(f'events.csv has {len(problems)} problem(s):', problems)
    cal, goal_test, _ = gather.calendar(paths, evs, today)
    goal_day = date.fromisoformat(goal_test[0]) if goal_test else None
    end = max(s['date'] for s in sessions)
    th = {**(m.get('thresholds') or {}), **(meta.get('working_values') or {})}
    values = {f: (m.get('thresholds') or {}).get(f) for f in rules.SPORT}
    protocol = (cfg.get('test_protocol') or {})
    plan_sports = {s['sport'] for s in sessions if s['date'] >= today} & set(TESTABLE)
    fields = [f for f in rules.fields_for(plan_sports, values, cfg.get('goal')) if f not in rules.HR_FIELDS]
    batch, out, warnings, days = [], [], [], []
    for f in fields:
        sport = rules.SPORT[f]
        m_f = (m.get('measured') or {}).get(f)
        last = date.fromisoformat(m_f['date']) if m_f else None
        gaps = [tuple(x) for x in (m.get('sport_gaps') or {}).get(sport, ())]
        chain = rules.chain(f, last, cal, today, end, gaps, goal_day, first=start)
        first = last
        days += [(sport, d) for _, d, _ in chain]
        prev, last = last, None
        for due, day, planned in chain:
            last, prev = prev, day
            if planned or not start <= day <= end:
                continue
            on = sorted((s for s in sessions if s['date'] == day and s['sport'] == sport), key=lambda s: (s['key'], s['slot']))
            reason = f"{rules.LABEL[f]} due {due:%d %b}" + (f" ({'last measured' if last == first else 'after the test on'} "
                                                              f"{last:%d %b})" if last else ' (never measured)')
            if on:
                s = on[0]
                after = _test_after(s, sport, protocol.get(sport, '20min'), th)
                batch.append(dict(action='replace', rule='tests', date=day, slot=s['slot'], to_date=None, before=s,
                                  after=after, reason=reason))
                out.append(dict(before=_brief(s), after=_brief(after), reason=reason))
            else:
                week = (day - start).days // 7 + 1
                slot = 1 + max((x['slot'] for x in sessions if x['date'] == day), default=0)
                base = dict(date=day, slot=slot, week=week, day=periodise.DAYS[day.weekday()], sport=sport, why='',
                            row={}, adapted=False)
                after = _test_after(base, sport, protocol.get(sport, '20min'), th)
                batch.append(dict(action='add', rule='tests', date=day, slot=slot, to_date=None, before=None,
                                  after=after, reason=reason))
                out.append(dict(before=None, after=_brief(after), reason=reason))
            warnings += [w for w in _warnings([x for x in sessions if x['date'] != day or x['slot'] != batch[-1]['slot']],
                                              batch[-1]['after'], day, evs, folder, paths) if w not in warnings]
        kept = [d for _, d, _ in chain]
        for x, _ in rules.surplus(sport, kept, cal, today, goal_day):
            for s in (s for s in sessions if s['date'] == x and s['sport'] == sport and rules.names_test(s['session'])
                      and s['template'] != 'race'):
                near = min(kept, key=lambda k: abs((k - x).days), default=None)
                reason = (f"another {sport} test on {near:%d %b}, {abs((near - x).days)} days away: this one measures "
                          'nothing new' if near else 'no test is due then')
                after = _instead_of_test(s, th)
                batch.append(dict(action='replace', rule='tests', date=x, slot=s['slot'], to_date=None, before=s,
                                  after=after, reason=reason))
                out.append(dict(before=_brief(s), after=_brief(after), reason=reason))
    tests_in = sorted({str(d) for _, d in days})
    if not batch:
        return result('plan.tests', 'The plan already has the tests that are due' + (f": {', '.join(tests_in)}." if tests_in else '.'),
                      changes=[], warnings=warnings, applied=False, written=[], follow_up=[], folder=folder,
                      revision=None, tests=tests_in)
    summary = (f"{'Put' if apply else 'Would put'} {sum(1 for c in batch if c['after'] and c['after']['family'] == 'test')} "
               f"test(s) into {os.path.basename(folder)}" + (f", and change {n} extra one(s) to other work"
                                                              if (n := sum(1 for c in batch if c['after']['family'] != 'test')) else '')
               + f"; tests on {', '.join(tests_in)}.")
    rev = _apply(paths, folder, meta, start, records, sessions, batch, today, summary,
                 _taken_out(meta, *((c['before'], c['after']) for c in batch))) if apply else None
    return result('plan.tests', summary, changes=out, warnings=warnings, applied=apply,
                  written=[os.path.join(folder, 'sessions.csv'), rev] if rev else [], follow_up=['dashboard'],
                  folder=folder, revision=rev, tests=tests_in)
