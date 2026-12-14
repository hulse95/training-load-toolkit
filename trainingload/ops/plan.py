"""Change the plan (ADR 0028): start a generated plan for a race, move a session, skip one, add one, edit some.

Moves, skips, adds and edits go through plan/revise.write, as tl plan adapt does: the previous sessions.csv, schedule and meta
are kept in the plan's revisions/<date>_<n>/ with changes.json, the changed rows are pinned with why ("Changed
<date>: ..."), and the schedule is projected again. A new plan is built by plan/build from a plan.json written here.
"""
import os
import shutil
import tempfile
from datetime import date, timedelta

from trainingload.ops import changes, result
from trainingload.platform import clock, config, events as events_mod, files
from trainingload.platform.errors import DataError
from trainingload.plan import build, library, periodise, revise, strength as strength_mod

APPROACHES = tuple(periodise.APPROACHES)


# ---------------------------------------------------------------- the plan in force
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


def _apply(paths, folder, meta, start, records, sessions, change, today, summary):
    """Write one change, or a list of them as one revision."""
    batch = change if isinstance(change, list) else [change]
    prog = files.read_json(os.path.join(folder, 'progression.json')) or {}
    proposal = dict(readiness=None, changes=[dict(action=c['action'], date=str(c['date']),
                                                  to_date=str(c['to_date']) if c['to_date'] else None,
                                                  before=_brief(c['before']) if c['before'] else None,
                                                  after=_brief(c['after']) if c['after'] else None,
                                                  reason=c['reason']) for c in batch], summary=summary)
    return revise.write(paths, folder, meta, start, records, sessions, batch, today, prog.get('levels') or {},
                        prog.get('steps') or [], proposal, label='Changed')


def _warnings(sessions, s, day, events):
    """What to know before a session lands on `day`: the day's limits, two hard days together, a long day."""
    out = []
    lim, names = periodise.limits_on(day, events)
    if s['sport'] in lim.get('no', ()):
        out.append(f"{day:%a %d %b} is in {', '.join(names)}, which rules out {s['sport']}: tl plan adapt would swap "
                   'or drop it there.')
    others = [x for x in sessions if x is not s]
    if s['key']:
        near = [x for x in others if x['key'] and abs((x['date'] - day).days) <= 1]
        for x in near:
            out.append(f"{x['date']:%a %d %b} already has a key session ({x['session']}): two hard days together.")
    total = s['hours'] + sum(x['hours'] for x in others if x['date'] == day)
    if lim.get('max_h') and total > lim['max_h']:
        out.append(f"{day:%a %d %b} would have {total:.1f} h; {', '.join(names)} allows {lim['max_h']:g} h a day.")
    return out


# ---------------------------------------------------------------- move and skip
@changes
def move(paths, day, to_day, slot=None, folder=None, note='', apply=False, today=None):
    """Move one session from `day` to `to_day` (today or later)."""
    today = today or clock.today(paths)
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
    warnings = _warnings(sessions, s, to_day, evs)
    last = max(x['date'] for x in sessions)
    if to_day > last:
        warnings.append(f'{to_day:%a %d %b} is after the plan ends ({last:%d %b}).')
    summary = f"{'Moved' if apply else 'Move'} {s['session']} from {day:%a %d %b} to {to_day:%a %d %b}."
    rev = _apply(paths, folder, meta, start, records, sessions, change, today, summary) if apply else None
    return result('plan.move', summary, changes=[dict(before=_brief(s), after=_brief(after), reason=reason)],
                  warnings=warnings, applied=apply, written=[os.path.join(folder, 'sessions.csv'), rev] if rev else [],
                  follow_up=['dashboard'], folder=folder, revision=rev)


@changes
def skip(paths, day, slot=None, folder=None, note='', apply=False, today=None):
    """Take one session out of the plan (today or later; a past one simply counts as missed)."""
    today = today or clock.today(paths)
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
    rev = _apply(paths, folder, meta, start, records, sessions, change, today, summary) if apply else None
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


@changes
def add(paths, day, sport, session, hours, planned_tss=None, key=False, structure='', folder=None, note='',
        apply=False, today=None, exercises=None, stage='max'):
    """Put a session into the plan on `day` (today or later, within the plan), after any the day already has. Its
    load is planned_tss, or an easy (Z2) session's for its sport and hours. Unlike tl plan adapt, which never adds
    load, this is the athlete's own choice, so it warns rather than refuses when it makes a day or week big.
    exercises: a strength session of those exercises (ids), its time, load and structure from them (ADR 0035)."""
    today = today or clock.today(paths)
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
                 structure=st['structure'] if st else structure or '', zones={}, steps=st['steps'] if st else [],
                 pinned=True, why='', row=dict(phase=phase) if phase else {}, adapted=False)
    reason = 'added by you' + (f': {note}' if note else '')
    change = dict(action='add', rule='you', date=day, slot=slot, to_date=None, before=None, after=after, reason=reason)
    evs, _ = events_mod.read(paths)
    warnings = _warnings(sessions, after, day, evs)
    if estimated:
        warnings.append(f'Planned load estimated as an easy (Z2) {library.NOUN.get(sport, "session")}: {tss} TSS. '
                        'Give the TSS if it is harder.')
    wk = [x for x in sessions if x['week'] == week]
    wk_h, wk_tss = sum(x['hours'] for x in wk) + hours, sum(x['planned_tss'] or 0 for x in wk) + tss
    summary = (f"{'Added' if apply else 'Add'} {session} ({sport}, {hours:g} h, {tss:.0f} TSS) on {day:%a %d %b}; "
               f"week {week} becomes {wk_h:.1f} h / {wk_tss:.0f} TSS.")
    rev = _apply(paths, folder, meta, start, records, sessions, change, today, summary) if apply else None
    return result('plan.add', summary, changes=[dict(before=None, after=_brief(after), reason=reason)],
                  warnings=warnings, applied=apply, written=[os.path.join(folder, 'sessions.csv'), rev] if rev else [],
                  follow_up=['dashboard'], folder=folder, revision=rev)


@changes
def edit(paths, days, session=None, sport=None, hours=None, planned_tss=None, key=None, slot=None, folder=None,
         note='', apply=False, today=None, exercises=None, stage='max'):
    """Change what one or more sessions are (name, sport, hours, planned TSS, key), each kept on its day and in its
    slot: one revision for all of them. Give only the fields that change; at least one. exercises: each becomes a
    strength session of those exercises, prescribed for its own day (ADR 0035); the other fields still override."""
    today = today or clock.today(paths)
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
    if not fields and not exercises:
        raise DataError('What changes? Give --session, --sport, --hours, --tss, --key/--not-key or --exercises.')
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
        after = dict(s, **made, **fields)
        after['name'] = after['session']
        if all(after.get(k) == s.get(k) for k in list(fields) + list(made)):
            continue
        batch.append(dict(action='replace', rule='you', date=d, slot=s['slot'], to_date=None, before=s, after=after,
                          reason=reason))
        out.append(dict(before=_brief(s), after=_brief(after), reason=reason))
        warnings += [w for w in _warnings([x for x in sessions if x is not s], after, d, evs) if w not in warnings]
    if not batch:
        raise DataError('Nothing changes: the session' + ('s already are' if len(days) > 1 else ' already is') + ' that.')
    what = batch[0]['before']['session'] if len(batch) == 1 else f'{len(batch)} sessions'
    shown = ', '.join(format(c['date'], '%a %d %b') for c in batch[:4])
    more = f' and {len(batch) - 4} more' if len(batch) > 4 else ''
    summary = f"{'Edited' if apply else 'Edit'} {what} ({shown}{more})."
    rev = _apply(paths, folder, meta, start, records, sessions, batch, today, summary) if apply else None
    return result('plan.edit', summary, changes=out, warnings=warnings, applied=apply,
                  written=[os.path.join(folder, 'sessions.csv'), rev] if rev else [], follow_up=['dashboard'],
                  folder=folder, revision=rev)


# ---------------------------------------------------------------- a new plan
@changes
def new(paths, hours_max, event_id=None, start=None, hours_min=None, approach='balanced', sports=None, long_day='Sat',
        working=None, apply=False, today=None, run_minimum=True, strength='auto', equipment='dumbbells'):
    """A generated plan for a race (ADR 0024, 0025): plan.json in a new folder "<start> plan", then built. Without
    apply it is built in a temporary folder to show what it would be, and nothing is kept."""
    today = today or clock.today(paths)
    start = start or today + timedelta(days=(7 - today.weekday()) % 7)   # the next Monday, today if it is one
    if start.weekday() != 0:
        raise DataError(f'A plan starts on a Monday; {start:%a %d %b} is a {start:%A}.')
    if approach not in APPROACHES:
        raise DataError(f"approach: one of {', '.join(APPROACHES)}")
    day = next((d for d in periodise.DAYS if str(long_day).strip().lower()[:3] == d.lower()), None)
    if day is None:
        raise DataError(f"long day: one of {', '.join(periodise.DAYS)}, got {long_day!r}")
    long_day = day
    evs, problems = events_mod.read(paths)
    if problems:
        raise DataError(f'events.csv has {len(problems)} problem(s); fix them first:', problems)
    if event_id:
        goal = events_mod.find(evs, event_id)
        if not goal:
            raise DataError(f'No event has the id {event_id!r}: tl events lists them.', code='not_found')
    else:
        goal = next((e for e in sorted(evs, key=lambda e: e['start'])
                     if e['type'] == 'race' and e['priority'] == 'A' and e['start'] >= str(start)), None)
        if not goal:
            raise DataError('Which race is the plan for? Add it with tl events add --type race --priority A, or name '
                            'it with --event <id>.')
    if goal['start'] <= str(start):
        raise DataError(f"{goal['name']} is on {goal['start']}, before the plan would start ({start}).")
    folder = os.path.join(paths.plans, f'{start:%Y_%m_%d} plan')
    if apply and os.path.exists(folder):
        raise DataError(f'{folder} already exists: start on another Monday, or move that folder away first.')
    if strength not in ('auto', 'off', 0, 1, 2) or isinstance(strength, bool):
        raise DataError(f'strength: auto, off, 1 or 2 sessions a week, got {strength!r}')
    if equipment not in strength_mod.EQUIPMENT:
        raise DataError(f"equipment: one of {', '.join(strength_mod.EQUIPMENT)}, got {equipment!r}")
    st = False if strength in ('off', 0) else dict(sessions=strength, equipment=equipment)
    meta = dict(mode='generate', start=str(start), analysis_run=None, sport=(sports or [None])[0],
                goal=dict(event_id=goal['id']), weekly_hours=dict(min=hours_min, max=hours_max), approach=approach,
                sports=sports or [], long_day=long_day, run_minimum=bool(run_minimum), working=working or {},
                strength=st, notes=f"Made by tl plan new on {today} for {goal['name']}.")
    meta = {k: v for k, v in meta.items() if v not in (None, [], {})}
    meta['weekly_hours'] = {k: v for k, v in meta['weekly_hours'].items() if v is not None}
    warnings = []
    current = revise.find_plan(paths, max(today, start - timedelta(days=1)))
    if current:
        warnings.append(f'From {start:%a %d %b} this plan takes over from {os.path.basename(current)} (the newest plan '
                        'that has started is the one in force); the old folder is kept.')
    work = folder if apply else tempfile.mkdtemp(prefix='tl-plan-')
    try:
        os.makedirs(work, exist_ok=True)
        files.write_json(os.path.join(work, 'plan.json'), meta, indent=2)
        _, s = build.build(paths, work)
    except Exception:
        if apply:
            shutil.rmtree(folder, ignore_errors=True)   # a failed build leaves no half-made plan behind
        raise
    finally:
        if not apply:
            shutil.rmtree(work, ignore_errors=True)
    sm = s.get('summary') or {}
    warnings += [d['message'] for d in s.get('decisions', []) if d.get('severity') == 'warn']
    weeks = [dict(week=w['week'], start=w['start'], phase=w['phase'], recovery=w.get('recovery', False),
                  hours=round(sum(x['hours'] for x in s.get('sessions', []) if x['week'] == w['week']
                                  and not x['name'].startswith(('RACE', 'TEST'))), 1),
                  tss=round(sum(x['planned_tss'] for x in s.get('sessions', []) if x['week'] == w['week'])))
             for w in s.get('weeks', [])]
    summary = (f"{'Made' if apply else 'Make'} a {len(weeks)}-week {approach} plan for {goal['name']} ({goal['start']}) "
               f"from {start:%a %d %b}, up to {hours_max:g} h a week.")
    return result('plan.new', summary, changes=[dict(before=None, after=dict(folder=folder, plan=meta))],
                  warnings=warnings, applied=apply, written=[folder] if apply else [], follow_up=['dashboard'],
                  folder=folder, event=dict(id=goal['id'], name=goal['name'], start=goal['start']),
                  phases=s.get('phases', []), weeks=weeks, ramp_cap=sm.get('ramp_cap'),
                  sessions=[dict(date=str(x['date']), sport=x['sport'], session=x['name'], hours=x['hours'],
                                 planned_tss=x['planned_tss'], key=bool(x['key'])) for x in s.get('sessions', [])[:14]])


# ---------------------------------------------------------------- adapt (ADR 0026), in the operations' shape
ACTIONS = ('drop', 'move', 'replace')


@changes
def adapt(paths, folder=None, apply=False):
    """tl plan adapt as an operation: what was done against the plan and the changes it proposes (written with
    apply, the previous version kept). The full proposal is under "detail"."""
    r = revise.propose(paths, folder, apply=apply)
    acts = [c for c in r['changes'] if c['action'] in ACTIONS]
    n = len(acts)
    summary = (f"{'Applied' if r['applied'] else 'Propose'} {n} change{'s' if n != 1 else ''} to the plan."
               if n else 'No changes: the plan stands.')
    return result('plan.adapt', summary, changes=acts, applied=bool(r['applied']),
                  written=[r['applied']] if r['applied'] else [], follow_up=['dashboard'], folder=r['folder'],
                  revision=r['applied'], detail=r)
