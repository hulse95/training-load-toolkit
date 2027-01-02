"""Every change operation by name, with JSON-style arguments (strings, numbers, lists): the one entry point the web
app and the assistant tools share (ADR 0028). Input is coerced and checked here (dates as words, numbers as text);
the operations decide everything else. call(paths, "plan.move", {"date": "thu", "to_date": "sat", "apply": false})."""
import base64, math
from datetime import timedelta

from trainingload import ops
from trainingload.ops import alcohol as op_alcohol, availability as op_availability, activities as op_activities, checks as op_checks, dates, events as op_events, fit as op_fit, injuries as op_injuries, lab_tests as op_lab, personal_calendar as op_calendar, plan as op_plan, \
    plans as op_plans, power as op_power, scoring as op_scoring, strength as op_strength, thresholds as op_thresholds, undo as op_undo, zones as op_zones
from trainingload.athlete import alcohol as alcohol_mod, config_checks, events as events_mod, injuries as injuries_mod, lab_tests as lab_mod
from trainingload.platform import clock
from trainingload.platform.errors import DataError, ToolkitError

THRESHOLDS = config_checks.THRESHOLD_FIELDS


def _day(v, today, what):
    if v in (None, ''):
        raise DataError(f'{what}: required')
    return dates.parse(v, today)


def _num(v, what):
    if v in (None, ''):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        x = None
    if x is None or isinstance(v, bool) or not math.isfinite(x):   # nan, inf: not a number anyone means
        raise DataError(f'{what}: expected a number, got {v!r}')
    return int(x) if x == int(x) else x


def _slot(v):
    if v in (None, ''):
        return None
    x = _num(v, 'slot')
    if not (isinstance(x, int) and x >= 1):
        raise DataError(f'slot: expected 1, 2, ... (the session\'s place in its day), got {v!r}')
    return x


def _object(v, what):
    if v in (None, ''):
        return {}
    if not isinstance(v, dict):
        raise DataError(f'{what}: expected an object such as {{"ftp_w": 250}}, got {v!r}')
    return v


def events_add(paths, q, apply, today):
    fields = {k: q[k] for k in events_mod.EDITABLE if q.get(k) not in (None, '')}
    for k in ('start', 'end'):
        if fields.get(k):
            fields[k] = str(dates.parse(fields[k], today))
    return op_events.add(paths, fields, apply=apply)


def plan_settings(paths, q, apply, today):
    values = {k: q[k] for k in op_plan.SETTING_KEYS if k != 'goal' and k in q}
    return op_plan.set_settings(paths, values, apply=apply, today=today)


def plan_availability(paths, q, apply, today):
    days = q.get('days') or {}
    if not isinstance(days, dict):
        raise DataError('days: {"Mon": {"max_h": 0}, "2026-12-24": {"max_h": 1.5, "sport": "run"}, "Thu": null}')
    out: dict[str, dict | None] = {}
    for k, v in days.items():
        if v is None:
            out[k] = None
        elif not isinstance(v, dict) or 'max_h' not in v:
            raise DataError(f'days.{k}: {{"max_h": hours, "sport": optional, "slots": 1 or 2}} or null')
        else:
            if _num(v['max_h'], 'max_h') is None:
                raise DataError(f'days.{k}.max_h: hours (0 for a day off), or null in place of the day for no limit')
            out[k] = dict(max_h=_num(v['max_h'], 'max_h'), sport=str(v.get('sport') or ''), slots=str(v.get('slots') or ''))
    return op_plan.set_availability(paths, out, apply=apply, today=today)


def plan_week(paths, q, apply, today):
    """{"weeks": {"2027-01-04": {"hours": 7, "easy": true}, "2027-01-11": null}}: single weeks (ADR 0066)."""
    return op_plan.set_week(paths, _own_weeks(q.get('weeks') or {}, today), apply=apply, today=today)


def plan_undo(paths, q, apply, today):
    return op_plan.undo(paths, to=q.get('revision') or None, apply=apply, today=today)


def plan_rebuild(paths, q, apply, today):
    return op_plan.rebuild(paths, apply=apply, today=today)


def plan_end(paths, q, apply, today):
    on = dates.parse(q['on'], today) if q.get('on') not in (None, '') else None
    return op_plan.end(paths, on=on, apply=apply, today=today)


def availability_set(paths, q, apply, today):
    days = q.get('days') or {}
    if not isinstance(days, dict):
        raise DataError('days: {"2027-01-14": {"max_h": 0, "notes": "work dinner"}, "2027-01-16": {"max_h": 1.5}, '
                        '"2027-01-20": null}')
    return op_availability.set_days(paths, {str(dates.parse(k, today)): v for k, v in days.items()}, apply=apply, today=today)


def plan_tests(paths, q, apply, today):
    return op_plan.tests(paths, apply=apply, today=today)


def injuries_add(paths, q, apply, today):
    return op_injuries.add(paths, {k: q[k] for k in injuries_mod.EDITABLE if k in q}, apply=apply)


def injuries_edit(paths, q, apply, today):
    return op_injuries.edit(paths, q.get('id') or '', {k: q[k] for k in injuries_mod.EDITABLE if k in q}, apply=apply)


def injuries_remove(paths, q, apply, today):
    return op_injuries.remove(paths, q.get('id') or '', apply=apply)


def events_remove(paths, q, apply, today):
    return op_events.remove(paths, q.get('id') or '', apply=apply)


def events_edit(paths, q, apply, today):
    fields = {k: q[k] for k in events_mod.EDITABLE if k in q}
    for k in ('start', 'end'):
        if fields.get(k):
            fields[k] = str(dates.parse(fields[k], today))
    return op_events.edit(paths, q.get('id') or '', fields, apply=apply)


def events_route_add(paths, q, apply, today):
    """{"id": event, "name": file name, "data": the GPX file in base64}."""
    try:
        data = base64.b64decode(q.get('data') or '', validate=True)
    except (ValueError, TypeError):
        raise DataError('data: the GPX file, in base64') from None
    return op_events.route_add(paths, q.get('id') or '', q.get('name') or '', data, apply=apply)


def events_route_remove(paths, q, apply, today):
    return op_events.route_remove(paths, q.get('id') or '', q.get('name') or '', apply=apply)


def events_activities(paths, q, apply, today):
    uids = q.get('uids') or []
    if not isinstance(uids, list) or not all(isinstance(u, str) for u in uids):
        raise DataError('uids: a list of activity ids')
    return op_events.activities(paths, q.get('id') or '', uids, apply=apply)


def lab_add(paths, q, apply, today):
    return op_lab.add(paths, {k: q[k] for k in lab_mod.EDITABLE if k in q}, apply=apply)


def lab_edit(paths, q, apply, today):
    return op_lab.edit(paths, q.get('id') or '', {k: q[k] for k in lab_mod.EDITABLE if k in q}, apply=apply)


def lab_remove(paths, q, apply, today):
    return op_lab.remove(paths, q.get('id') or '', apply=apply)


def thresholds_set(paths, q, apply, today):
    values = {}
    for k in THRESHOLDS:
        if q.get(k) not in (None, ''):
            values[k] = str(q[k]).strip() if k in config_checks.PACE_FIELDS else _num(q[k], k)
    if not values:
        raise DataError('Give at least one value, e.g. FTP.')
    return op_thresholds.set_(paths, _day(q.get('from') or 'today', today, 'from'), values, temporary=q.get('temporary') is True, apply=apply)


def zones_set(paths, q, apply, today):
    """{"sport": bike|run|other, "by": power|speed|hr, "method", "max_hr"?, "tops"? (own limits: watts, paces or bpm)}"""
    by = 'speed' if q.get('by') == 'pace' else str(q.get('by') or '')
    tops = q.get('tops')
    if tops is not None and not isinstance(tops, list):
        raise DataError('tops: a list, the tops of zones 1 to 5')
    return op_zones.set_(paths, str(q.get('sport') or ''), by, str(q.get('method') or ''),
                         max_hr=_num(q['max_hr'], 'max_hr') if q.get('max_hr') not in (None, '') else None,
                         tops=op_zones.parse_tops(by, tops) if tops else None, apply=apply, today=today)


def _own_weeks(v, today):
    """{any day of a week: {"hours", "easy"} or null} -> {its Monday, a date: dict or None}."""
    shape, out = 'weeks: {"2027-01-04": {"hours": 7, "easy": true}, "2027-01-11": null}', {}
    if not isinstance(v, dict):
        raise DataError(shape)
    for k, x in v.items():
        if x is not None and (not isinstance(x, dict) or set(x) - {'hours', 'easy'} or x.get('easy') not in (None, True, False)):
            raise DataError(f'weeks.{k}: hours and easy (true or false), or null; {shape}')
        day = dates.parse(k, today)
        if day in out:
            raise DataError(f'{day} is there twice: set each week once.')
        out[day] = None if x is None else dict(hours=_num(x.get('hours'), f'weeks.{k}.hours'), easy=x.get('easy'))
    return out


def _yes(q, k):
    v = q.get(k)
    if v is not None and not isinstance(v, bool):
        raise DataError(f'{k}: true or false, got {v!r}')
    return bool(v)


def plan_archive(paths, q, apply, today):
    return op_plans.archive(paths, q.get('plan'), apply=apply, today=today)


def plan_restore(paths, q, apply, today):
    return op_plans.restore(paths, q.get('plan'), apply=apply, today=today)


def plan_delete(paths, q, apply, today):
    return op_plans.delete(paths, q.get('plan'), apply=apply, today=today)


def plan_new(paths, q, apply, today):
    """The plan builder's answers (ADR 0061): goal (event: event_id, or race: the fields of one to add; ftp, pace or
    fitness: goal_value and end), weekday_h, weekend_h, rest_days and days (hours per weekday), or hours_max; the
    rest as tl plan new. replace, keep_mine, weeks and full: op_plan.new (ADR 0067)."""
    weeks = {str(d - timedelta(days=d.weekday())): None if v is None else {k: x for k, x in v.items() if x is not None}
             for d, v in _own_weeks(q.get('weeks') or {}, today).items()}
    sports = q.get('sports') or []
    if not isinstance(sports, list):
        sports = [sports]
    sports = [str(s) for s in sports if s] or None
    working = {k: (str(v) if k in config_checks.PACE_FIELDS else _num(v, k))
               for k, v in _object(q.get('working'), 'working').items() if k in THRESHOLDS and v not in (None, '')}
    kind = q.get('goal') or ('event' if q.get('event_id') else None)
    goal = None
    if kind == 'race':
        goal = {k: v for k, v in _object(q.get('race'), 'race').items() if k in events_mod.EDITABLE and v not in (None, '')}
        if goal.get('start'):
            goal['start'] = str(dates.parse(goal['start'], today))
    elif kind in ('ftp', 'pace', 'fitness'):
        goal = op_plan.goal_event(kind, dates.parse(q['end'], today) if q.get('end') else None, q.get('goal_value'),
                                  (sports or [None])[0])
    elif kind not in (None, 'event'):
        raise DataError(f'goal: event, race, ftp, pace or fitness, got {kind!r}')
    rest = q.get('rest_days') or []
    if not isinstance(rest, list):
        rest = [x for x in str(rest).split(',') if x.strip()]
    days = _object(q.get('days'), 'days')
    avail = op_plan.week_availability(_num(q.get('weekday_h'), 'hours on a weekday'),
                                      _num(q.get('weekend_h'), 'hours on a weekend day'), rest,
                                      {k: _num(v, k) for k, v in days.items()})
    max_key = q.get('max_key')
    max_key = None if max_key in (None, '') else _num(max_key, 'hard sessions a week')
    if max_key is not None and max_key != int(max_key):   # 2.5 is not 2
        raise DataError(f'hard sessions a week: a whole number 0 to 4, got {q.get("max_key")!r}')
    max_key = None if max_key is None else int(max_key)
    return op_plan.new(paths, _num(q.get('hours_max'), 'hours a week, most'),
                       event_id=(q.get('event_id') or None) if kind in (None, 'event') else None, goal=goal,
                       start=dates.parse(q['start'], today) if q.get('start') else None,
                       hours_min=_num(q.get('hours_min'), 'hours a week, least'), approach=q.get('approach') or 'balanced',
                       sports=sports, long_day=q.get('long_day') or 'Sat', working=working, apply=apply, today=today,
                       run_minimum=q.get('run_minimum') is not False, strength=_strength_count(q.get('strength')),
                       equipment=q.get('equipment') or 'dumbbells', name=q.get('name') or None, availability=avail,
                       max_key=max_key, dates=_object(q.get('dates'), 'dates') or None,
                       replace=_yes(q, 'replace'), keep_mine=_yes(q, 'keep_mine'), weeks=weeks, full=_yes(q, 'full'))


def _strength_count(v):
    if v in (None, ''):
        return 'auto'
    if v in ('auto', 'off'):
        return v
    x = _num(v, 'strength')
    if x not in (0, 1, 2):
        raise DataError(f'strength: auto, off, 1 or 2 sessions a week, got {v!r}')
    return x


def plan_move(paths, q, apply, today):
    return op_plan.move(paths, _day(q.get('date'), today, 'date'), _day(q.get('to_date'), today, 'to'),
                        slot=_slot(q.get('slot')), note=q.get('note') or '', apply=apply, today=today)


def plan_skip(paths, q, apply, today):
    return op_plan.skip(paths, _day(q.get('date'), today, 'date'), slot=_slot(q.get('slot')), note=q.get('note') or '',
                        apply=apply, today=today)


def _ids(v, what='exercises'):
    if v in (None, '', []):
        return None
    v = v.split(',') if isinstance(v, str) else v
    if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
        raise DataError(f'{what}: a list of exercise ids, e.g. ["back_squat", "single_leg_rdl"]')
    return v


def plan_add(paths, q, apply, today):
    hours = _num(q.get('hours'), 'hours')
    ex = _ids(q.get('exercises'))
    workout = q.get('workout') or None
    if hours is None and not ex and not workout:
        raise DataError('hours: required (or a workout, or exercises for a strength session)')
    return op_plan.add(paths, _day(q.get('date'), today, 'date'), q.get('sport') or ('other' if ex else ''),
                       q.get('session') or '', hours, planned_tss=_num(q.get('planned_tss'), 'planned TSS'),
                       key=None if workout and q.get('key') is None else q.get('key') is True, note=q.get('note') or '',
                       apply=apply, today=today, exercises=ex, stage=q.get('stage') or 'max', workout=workout)


def plan_edit(paths, q, apply, today):
    days = q.get('dates') or q.get('date')
    days = days if isinstance(days, list) else [days]
    key = q.get('key')
    if key is not None and not isinstance(key, bool):
        raise DataError(f'key: true or false, got {key!r}')
    return op_plan.edit(paths, [_day(d, today, 'date') for d in days], session=q.get('session') or None,
                        sport=q.get('sport') or None, hours=_num(q.get('hours'), 'hours'),
                        planned_tss=_num(q.get('planned_tss'), 'planned TSS'), key=key, slot=_slot(q.get('slot')),
                        note=q.get('note') or '', apply=apply, today=today, exercises=_ids(q.get('exercises')),
                        stage=q.get('stage') or 'max', workout=q.get('workout') or None)


def strength_set(paths, q, apply, today):
    maxes = _object(q.get('maxes'), 'maxes')
    return op_strength.set_(paths, _day(q.get('from') or 'today', today, 'from'), maxes, apply=apply)


def activities_correct(paths, q, apply, today):
    """{"activity": uid or date[#n], "sport"?, "tss"? (number or "rpe:7"), "rpe"?, "race"?, "name"?, "timezone"?,
    "note"?}: a field
    given as null or "" goes back to the source's value."""
    fields = {k: q[k] for k in ('sport', 'tss', 'race', 'name', 'timezone') if k in q}
    if q.get('rpe') not in (None, ''):
        if 'tss' in fields and fields['tss'] not in (None, ''):
            raise DataError('give tss or rpe, not both')
        fields['tss'] = f"rpe:{_num(q['rpe'], 'rpe')}"
    elif 'tss' in fields and fields['tss'] not in (None, '') and not str(fields['tss']).lower().startswith(('rpe:', 'ftp')):
        fields['tss'] = _num(fields['tss'], 'tss')
    return op_activities.correct(paths, q.get('activity') or '', fields, note=q.get('note'), apply=apply, today=today)


def activities_uncorrect(paths, q, apply, today):
    fields = q.get('fields') or None
    if fields is not None and not isinstance(fields, list):
        raise DataError('fields: a list such as ["sport"], or leave it out for the whole correction')
    return op_activities.uncorrect(paths, q.get('activity') or '', fields, apply=apply, today=today)


def activities_add(paths, q, apply, today):
    minutes = _num(q.get('minutes'), 'minutes')
    if minutes is None:
        raise DataError('minutes: required')
    return op_activities.add(paths, _day(q.get('date'), today, 'date'), q.get('sport') or '', minutes,
                             rpe=_num(q.get('rpe'), 'rpe'), tss=_num(q.get('tss'), 'tss'), name=q.get('name') or '',
                             time=q.get('time') or '12:00', note=q.get('note') or '', apply=apply, today=today)


def activities_remove(paths, q, apply, today):
    return op_activities.remove(paths, q.get('activity') or '', apply=apply)


def _uids(q):
    uids = q.get('activities')
    if not isinstance(uids, list) or not all(isinstance(u, str) for u in uids):
        raise DataError('activities: a list of activity ids, e.g. ["garmin:123"]')
    return uids


def activities_rescore(paths, q, apply, today):
    return op_scoring.rescore(paths, _uids(q), note=str(q.get('note') or ''), apply=apply)


def activities_leave_out(paths, q, apply, today):
    return op_activities.leave_out(paths, q.get('activity') or '', note=str(q.get('note') or ''), apply=apply, today=today)


def activities_bring_back(paths, q, apply, today):
    return op_activities.bring_back(paths, _uids(q), apply=apply)


def _name(v, what):
    if not isinstance(v, str) or not v.strip():
        raise DataError(f'{what}: the name of a FIT file in fit/, as list_fit_files gives it')
    return v.strip()


def fit_edit(paths, q, apply, today):
    """{"file", "tool", "options"?: {...} (text or numbers, as tl fit's flags without --), "with"?: [files]}"""
    others = q.get('with') or []
    if not isinstance(others, list):
        others = [others]
    return op_fit.edit(paths, _name(q.get('file'), 'file'), str(q.get('tool') or ''), _object(q.get('options'), 'options'),
                       others=[_name(o, 'with') for o in others], apply=apply)


def fit_convert(paths, q, apply, today):
    return op_fit.convert(paths, _name(q.get('file'), 'file'), str(q.get('format') or ''), apply=apply)


def plan_adapt(paths, q, apply, today):
    return op_plan.adapt(paths, apply=apply, today=today)


def checks_reopen(paths, q, apply, today):
    ids = q.get('ids')
    if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
        raise DataError('ids: the findings to raise again')
    return op_checks.reopen(paths, ids, apply=apply)


def checks_review(paths, q, apply, today):
    """{"ids": ["..."], "note"?}: data check findings marked as fine (ADR 0044)."""
    ids = q.get('ids')
    if isinstance(ids, str):
        ids = [ids]
    if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
        raise DataError('ids: the findings to mark as fine, e.g. ["speed-garmin:1"]')
    return op_checks.review(paths, ids, note=str(q.get('note') or ''), apply=apply, today=today)


def power_calibrate(paths, q, apply, today):
    """{"device"?, "against"?, "from"?}: one power meter on the other's scale (ADR 0054)."""
    start = dates.parse(q['from'], today) if q.get('from') not in (None, '') else None
    return op_power.calibrate(paths, q.get('device') or None, q.get('against') or None, start, apply=apply)


def power_uncalibrate(paths, q, apply, today):
    start = dates.parse(q['from'], today) if q.get('from') not in (None, '') else None
    return op_power.uncalibrate(paths, q.get('device') or '', start, apply=apply)


def changes_undo(paths, q, apply, today):
    """{"change"?}: a change to your own files undone (ADR 0071): the last one, or the one with this id."""
    cid = q.get('change')
    if cid not in (None, '') and not isinstance(cid, str):
        raise DataError(f'change: an id such as 2026-12-22_140301, got {cid!r}')
    return op_undo.undo(paths, cid or None, apply=apply)


def calendar_choose(paths, q, apply, today):
    """{"events": {key: {"choice": ...}}, "ignore": [keys]}: what the athlete's own calendar events mean (ADR 0076)."""
    ignore = q.get('ignore') or []
    if not isinstance(ignore, list) or not all(isinstance(k, str) for k in ignore):
        raise DataError('ignore: a list of event keys')
    return op_calendar.choose(paths, _object(q.get('events'), 'events'), ignore, apply=apply, today=today)


def alcohol_set(paths, q, apply, today):
    return op_alcohol.set_days(paths, _day(q.get('date'), today, 'date'), dates.parse(q['end'], today) if q.get('end') else None,
                               {k: q.get(k) for k in alcohol_mod.EDITABLE}, today, apply=apply)


def alcohol_remove(paths, q, apply, today):
    return op_alcohol.remove(paths, _day(q.get('date'), today, 'date'), dates.parse(q['end'], today) if q.get('end') else None, apply=apply)


def calendar_use(paths, q, apply, today):
    names = q.get('names') or []
    if not isinstance(names, list):
        raise DataError('names: a list of calendars')
    return op_calendar.use(paths, names, apply=apply)


OPS = {'calendar.choose': calendar_choose, 'calendar.use': calendar_use, 'changes.undo': changes_undo, 'events.add': events_add, 'events.edit': events_edit, 'events.remove': events_remove, 'events.activities': events_activities, 'events.route_add': events_route_add, 'events.route_remove': events_route_remove, 'thresholds.set': thresholds_set, 'plan.new': plan_new,
       'plan.move': plan_move, 'plan.skip': plan_skip, 'plan.add': plan_add, 'plan.edit': plan_edit, 'strength.set': strength_set, 'plan.adapt': plan_adapt,
       'plan.undo': plan_undo, 'plan.tests': plan_tests, 'plan.settings': plan_settings, 'plan.availability': plan_availability,
       'plan.week': plan_week, 'plan.archive': plan_archive, 'plan.restore': plan_restore, 'plan.delete': plan_delete,
       'plan.rebuild': plan_rebuild, 'plan.end': plan_end, 'availability.set': availability_set,
       'activities.correct': activities_correct, 'activities.uncorrect': activities_uncorrect,
       'activities.add': activities_add, 'activities.remove': activities_remove, 'activities.rescore': activities_rescore,
       'activities.leave_out': activities_leave_out, 'activities.bring_back': activities_bring_back,
       'fit.edit': fit_edit, 'fit.convert': fit_convert, 'checks.review': checks_review, 'checks.reopen': checks_reopen,
       'power.calibrate': power_calibrate, 'power.uncalibrate': power_uncalibrate,
       'injuries.add': injuries_add, 'injuries.edit': injuries_edit, 'injuries.remove': injuries_remove, 'zones.set': zones_set,
       'lab.add': lab_add, 'lab.edit': lab_edit, 'lab.remove': lab_remove,
       'alcohol.set': alcohol_set, 'alcohol.remove': alcohol_remove}


def settled(name, q, today):
    """q with its dates written out ("sat" -> "2026-12-19"), so a change proposed today and approved tomorrow still
    means the same day. What can't be read is left for the operation to report."""
    if not isinstance(q, dict):
        return q

    def day(v):
        try:
            return str(dates.parse(v, today)) if isinstance(v, str) and v.strip() else v
        except DataError:
            return v
    out = {k: day(v) if k in ('date', 'to_date', 'from', 'start', 'end', 'on') else v for k, v in q.items()}
    if isinstance(out.get('dates'), list):
        out['dates'] = [day(v) for v in out['dates']]
    elif 'dates' in out:
        out['dates'] = day(out['dates'])
    if isinstance(out.get('activity'), str):   # a day and its nth session: "yesterday#2"
        on, sep, n = out['activity'].partition('#')
        out['activity'] = f'{day(on)}{sep}{n}'
    if name in ('thresholds.set', 'strength.set') and not out.get('from'):
        out['from'] = str(today)
    if name == 'availability.set' and isinstance(out.get('days'), dict):
        out['days'] = {day(k): v for k, v in out['days'].items()}
    if name == 'plan.week' and isinstance(out.get('weeks'), dict):
        out['weeks'] = {day(k): v for k, v in out['weeks'].items()}
    if name == 'plan.new' and not out.get('start'):
        out['start'] = str(op_plan.next_monday(today))
    return out


def call(paths, name, q, today=None):
    """Run one operation: q is the request's JSON object, with "apply" true to write."""
    if name not in OPS:
        raise DataError(f'No operation {name!r}.', code='not_found')
    if not isinstance(q, dict):
        raise DataError('Expected a JSON object.')
    if not isinstance(q.get('apply', False), bool):   # "false" must not write
        raise DataError(f"apply: true or false, got {q['apply']!r}")
    r = OPS[name](paths, q, q.get('apply', False), today or clock.today(paths))
    bad = ops.problems(r)
    if bad:   # a bug in the operation, not the athlete's request
        raise ToolkitError(f'{name} returned a result that breaks the contract: {"; ".join(bad)}.')
    return r
