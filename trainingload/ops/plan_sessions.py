"""Change sessions of a plan (ADR 0028): move one, skip one, add one, edit some, or put the threshold tests due into it (ADR 0053).

They go through plan/revise.write, as tl plan adapt does: the previous sessions.csv, schedule and meta are kept in the plan's
revisions/<date>_<n>/ with changes.json, the changed rows are pinned with why ("Changed <date>: ..."), and the schedule is
projected again.
"""
import os
from datetime import date, timedelta

from trainingload.analysis import runs
from trainingload.athlete import config, events as events_mod
from trainingload.dashboard import actions as gather
from trainingload.domain import actions as rules, thresholds as thr
from trainingload.ops import changes, result
from trainingload.ops.plan_base import _apply, _brief, _pick, _plan, _plan_on, _running_warnings, _taken_out, _thresholds, _warnings
from trainingload.plan import demand, guard, library, periodise, strength as strength_mod, workout as workout_mod
from trainingload.platform import clock, plan_folders
from trainingload.platform.errors import DataError


def running_ahead(paths, today, until, folder=None):
    """The jumps in running in the plan in force, from today to `until` (guard.run_jumps)."""
    sessions = _plan(paths, folder, today)[4]
    done = [(a['date'], a['hours']) for a in runs.latest(paths).done() if a['sport'] == 'run']
    return guard.run_jumps(sessions, done, today, until)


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
                session=_workout_name(sport, steps, th.get('zone_limits')), key=hard)


def _workout_name(sport, steps, limits=None):
    """'Threshold 4x8 min': its hardest repeat, else its hardest step, else an endurance session of its time."""
    names, rank = demand.ZONE_NAMES, demand.ZONES.index
    best: tuple = ('z1', 0, 0)
    for s in steps:
        n, inner = (s[1], s[2]) if s[0] == 'repeat' else (1, [s])
        while inner[0][0] == 'repeat':
            n, inner = n * inner[0][1], inner[0][2]
        m, target, _ = max((x for x in inner if x[0] != 'repeat'), key=lambda x: rank(library.zone_of(sport, x[1], limits)))
        z = library.zone_of(sport, target, limits)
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
