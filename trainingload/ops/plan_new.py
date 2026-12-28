"""Start a generated plan for a race or another goal (ADR 0024, 0061, 0067): plan/build makes it from a plan.json written here."""
import os
import re
import shutil
import tempfile
from datetime import date, timedelta

from trainingload.athlete import availability as your_time, events as events_mod
from trainingload.ops import changes, plans as folders, result
from trainingload.ops.plan_base import _last_day, _plan, _thresholds, AVAIL_COLUMNS, goal_check
from trainingload.ops.plan_revisions import _end_plan
from trainingload.plan import build, periodise, revise, strength as strength_mod, workout as workout_mod
from trainingload.platform import clock, files
from trainingload.platform.errors import DataError


APPROACHES = tuple(periodise.APPROACHES)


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
    if (s.get('assumes') or {}).get('days', 0) > 6:
        warnings.append(f"Starts from a CTL of {s['start_ctl']:.0f}: where your plan before it leads if you do its "
                        f"{s['assumes']['hours']:g} h until then. Rebuild it nearer the time (tl plan rebuild).")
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
