"""tl events add/edit, tl thresholds, tl plan new/move/skip/add/edit: a change through the operations layer (ADR 0028),
previewed, then written with --apply or after a yes at a terminal, then followed by what it needs."""

import math
from datetime import date, timedelta

from trainingload.analysis.runs import latest_run
from trainingload.cli import term
from trainingload.cli.analyse import finish_with_dashboard, run_with_progress as analyse
from trainingload.cli.term import emit_json
from trainingload.dashboard import build as dashboard
from trainingload.ops import availability as op_availability, dates as op_dates, events as op_events, follow_up as ops_follow_up, pending, plan as op_plan, plans as op_plans, \
    power as op_power, strength as op_strength, thresholds as op_thresholds, undo as op_undo, zones as op_zones
from trainingload.plan import strength as strength_mod
from trainingload.athlete import alcohol, config, config_checks, race_details
from trainingload.platform import clock
from trainingload.platform.errors import DataError


def run_change(p, a, host, op):
    """op(apply) -> an ops result. Show the proposal; write with --apply, or after a yes at a terminal; then run what
    the change needs (a new analysis, or the dashboard)."""
    r = op(bool(a.apply))
    while not r['applied'] and r['changes'] and not a.json and term.interactive():
        show_change(host, r)
        if not term.confirm('Apply?'):
            host.say('Nothing written.')
            return
        seen = pending.fingerprint(r)
        r = pending.write_if(p, op, lambda now, seen=seen: pending.fingerprint(now) == seen)
        if not r['applied']:   # something else changed while the question was on screen
            host.say(r['note'])
    show_change(host, r, brief=r['applied'] and not a.apply)
    if r['applied']:
        r = after_change(p, host, r, not a.no_open)
    elif r['changes']:
        host.say('Nothing written. To apply, run it again with --apply.')
    if a.json:
        emit_json(dict(ok=True, **r))


def after_change(p, host, r, open_it):
    """What an applied change needs next, then today's numbers. If that fails, say the change is saved (ops.follow_up)."""
    def run(r):
        follow_up(p, host)(r)
        finish_with_dashboard(p, latest_run(p), host, open_it)
    r = ops_follow_up(r, run)
    if r.get('follow_up_error'):
        term.reporter_for(host).fail(r['warnings'][0])
    return r


def show_change(host, r, brief=False):
    """A change, as the terminal shows it: what it does, then the details, then anything to know."""
    host.say(r['summary'])
    if not brief:
        for c in r['changes']:
            b, af = c.get('before'), c.get('after')
            if c.get('what'):   # a plan's settings or availability
                host.say('  ' + ', '.join(f"{k}: {op_plan.show_value(b[k] if b[k] is not None else '(none)')} -> "
                                          f"{op_plan.show_value(af[k] if af[k] is not None else '(none)')}" for k in af))
            elif r['op'].startswith(('injuries.', 'lab.')):
                for k in (af or b):
                    x, y = (b or {}).get(k) or '', (af or {}).get(k) or ''
                    if k != 'id' and (x != y or not (b and af)) and (x or y):
                        host.say(f"  {k}: {x} -> {y or '(blank)'}" if b and af else f'  {k}: {x or y}')
            elif r['op'].startswith('alcohol.'):
                host.say(f"  {c['date']}  {alcohol.show(b)} -> {alcohol.show(af)}")
            elif r['op'] == 'strength.set':
                af = af or {}
                host.say('  ' + ', '.join(f'{k} {v}' for k, v in af.items()))
            elif r['op'] in ('plan.settings', 'plan.availability', 'plan.week', 'plan.rebuild', 'plan.end', 'plan.archive', 'plan.restore',
                             'plan.delete'):
                pass
            elif r['op'] == 'availability.set':
                host.say(f"  {c['date']}  {op_availability.show(b)} -> {op_availability.show(af)}")   # the weeks below say it better than every session
            elif r['op'] == 'calendar.choose':
                if c.get('title'):
                    host.say(f"  {c['title']}: {b} -> {af}")
            elif r['op'] == 'calendar.use':
                pass
            elif r['op'] == 'plan.undo':
                def one(x):
                    return f"{x['session']} ({x['sport']}, {x['hours']:g} h, {x['planned_tss']} TSS)" if x else '(none)'
                host.say(f"  {(b or af)['date']} {one(b)}\n{'':>13}-> {one(af)}")
            elif r['op'] == 'changes.undo' and c.get('activity'):
                host.say(f"  {c['activity']}: {b} -> {af}")
            elif r['op'] == 'changes.undo':
                host.say(f"  {c['file']}" + (' comes back' if b is None else ' goes away' if af is None else ''))
                for mark, side in (('-', b), ('+', af)):
                    if b is not None and af is not None:
                        for x in side:
                            host.say(f'    {mark} {x[:110]}')
            elif r['op'].startswith('plan.') and r['op'] != 'plan.new':
                if r['op'] == 'plan.edit':
                    host.say(f"  {b['date']} {b['session']} ({b['sport']}, {b['hours']:g} h, {b['planned_tss']} TSS)"
                             f"\n{'':>13}-> {af['session']} ({af['sport']}, {af['hours']:g} h, {af['planned_tss']} TSS)"
                             + (f"\n{'':>16}{c['structure']}" if c.get('structure') else ''))
                elif b is None:
                    host.say(f"  {af['date']} + {af['session']} ({af['sport']}, {af['hours']:g} h, {af['planned_tss']} TSS)"
                             f"  [{c['reason']}]" + (f"\n{'':>13}{c['structure']}" if c.get('structure') else ''))
                else:
                    host.say(f"  {b['date']} {b['session']} ({b['hours']:g} h, {b['planned_tss']} TSS)"
                             + (f" -> {af['date']}" if af else ' -> skipped') + f"  [{c['reason']}]")
        if r['op'] in ('plan.settings', 'plan.availability', 'plan.week', 'plan.rebuild', 'availability.set', 'calendar.choose'):
            for w in r.get('weeks') or []:
                if (w['hours'], w['tss']) != (w['hours_before'], w['tss_before']):
                    host.say(f"  wk {w['week']:>2} {w['start']}  {w['hours_before']:>5.1f} h {w['tss_before']:>4} TSS"
                             f"  ->  {w['hours']:>5.1f} h {w['tss']:>4} TSS")
        if r['op'] == 'plan.new':
            ph = ', '.join(f"{x['phase']} wk {x['weeks'][0]}-{x['weeks'][1]}" for x in r['phases'])
            host.say(f'  Phases: {ph}' + (f" (CTL ramp at most {r['ramp_cap']:g}/week)" if r.get('ramp_cap') else ''))
            for w in r['weeks']:
                was = w.get('before')
                host.say(f"  wk {w['week']:>2} {w['start']}  {w['phase'] + (' (recovery)' if w['recovery'] else ''):<20} "
                         f"{w['hours']:>5.1f} h {w['tss']:>4} TSS" + (f"   (was {was['hours']:g} h, {was['tss']} TSS)" if was else ''))
        if r['op'] == 'zones.set':
            _say_zones(r, host)
        if op_thresholds.rescored_text(r):
            host.say('  ' + op_thresholds.rescored_text(r))
        if op_thresholds.date_back_text(r):
            host.say('  ' + op_thresholds.date_back_text(r))
        if r.get('effect'):
            e = r['effect']
            host.say(f"  Fitness (CTL) on {e['day']}, where it changes most: {e['before']} -> {e['after']}. "
                     f"Today: {e['now_before']} -> {e['now_after']}.")
    for w in r['warnings']:
        host.say(f'  ! {w}')
    for f in r['written']:
        host.say(f'  wrote {f}')


EVENT_FIELDS = ('name', 'start', 'end', 'type', 'priority', 'sport', 'discipline', 'distance_km', 'elevation_m',
                'duration_h', 'target', 'result', 'status', 'notes', 'limits', 'timezone', 'expected_temp_c', *race_details.COLUMNS)


def cmd_event_change(p, a, host):
    fields = {k: getattr(a, k) for k in EVENT_FIELDS if getattr(a, k) is not None}
    for k in ('start', 'end'):
        if fields.get(k):
            fields[k] = str(op_dates.parse(fields[k], clock.today(p)))
    if a.action == 'add':
        if a.args:
            raise DataError('tl events add takes options only, e.g. --name "Lake ride" --start 2027-05-01 --type race')
        return run_change(p, a, host, lambda apply: op_events.add(p, fields, apply=apply))
    if a.action == 'remove':
        if len(a.args) != 1:
            raise DataError('Which event? tl events remove <id> (tl events lists the ids)')
        return run_change(p, a, host, lambda apply: op_events.remove(p, a.args[0], apply=apply))
    if len(a.args) != 1:
        raise DataError('Which event? tl events edit <id> --start ... (tl events lists the ids)')
    if not fields:
        raise DataError('What to change? e.g. tl events edit <id> --end 2027-01-04 (or --result "4:51:10")')
    return run_change(p, a, host, lambda apply: op_events.edit(p, a.args[0], fields, apply=apply))


THRESHOLD_ARGS = ('ftp_w', 'lthr', 'resting_hr', 'run_ftp_w', 'run_lthr', 'run_threshold_pace', 'swim_css')


def _say_zones(r, host):
    ch, mins = r['zones']['channel'], r.get('time') or {}
    for x in r['zones']['rows']:
        z = x['zone']
        host.say(f"  {z.upper()} {x['name']:<16} {op_zones.shown(ch, x['before']):<24} -> {op_zones.shown(ch, x['after']):<24}"
                 + (f"  {mins['before'][z]:>5} -> {mins['after'][z]:>5} min" if mins else ''))
    if mins:
        host.say(f"  The minutes are the last {mins['days']} days'; {mins['sessions']} sessions in all change. No session's TSS does.")


def cmd_zones(p, a, host):
    """tl zones: the training zones in force; tl zones set run hr --method max_hr --max-hr 190."""
    if a.action == 'list':
        r = op_zones.listing(p)
        if a.json:
            return emit_json(dict(ok=True, **r))
        for z in r['zones']:
            host.say(f"{op_zones.SPORT_WORDS[z['sport']].capitalize()} by {z['by']}: {z['name']}")
            for x in z['rows']:
                host.say(f"  {x['zone'].upper()} {x['name']:<16} {op_zones.shown(z['channel'], x['limits'])}")
        for ch, ms in r['methods'].items():
            host.say(f"Methods by {op_zones.BY_WORDS[ch]}: " + '; '.join(f"{m['id']} ({m['name']})" for m in ms))
        return
    if not (a.sport and a.by and (a.method or a.tops)):
        raise DataError('Which zones, and how? e.g. tl zones set run hr --method max_hr --max-hr 190, or tl zones set bike power --tops 140,190,230,265,305')
    by = 'speed' if a.by == 'pace' else a.by
    tops = op_zones.parse_tops(by, a.tops.split(',')) if a.tops else None
    if tops and a.method not in (None, 'own'):
        raise DataError('Give --method or your own --tops, not both')
    return run_change(p, a, host, lambda apply: op_zones.set_(p, a.sport, by, a.method or 'own', max_hr=_number(a.max_hr, 'max_hr') if a.max_hr else None,
                                                              tops=tops, apply=apply))


def cmd_thresholds(p, a, host):
    if a.action == 'list':
        hist = (config.raw(p).get('thresholds') or {}).get('history') or []
        if a.json:
            return emit_json(dict(ok=True, history=hist))
        if not hist:
            host.say('No dated thresholds recorded yet: tl thresholds set --ftp-w 280 records one from today.')
        for e in hist:
            host.say(f"  from {e.get('from')}: " + ', '.join(f'{k} {v}' + (' (temporary)' if k in (e.get('temporary') or []) else '') for k, v in e.items()
                                                                if k not in ('from', 'temporary')))
        return
    values = {}
    for k in THRESHOLD_ARGS:
        v = getattr(a, k)
        if v is not None:
            values[k] = v if k in config_checks.PACE_FIELDS else _number(v, k)
    for k in a.clear or []:
        values[k] = None
    if not values:
        raise DataError('Which value? e.g. tl thresholds set --ftp-w 280 (or --lthr, --run-threshold-pace 4:20, ...)')
    start = op_dates.parse(a.date or 'today', clock.today(p))
    return run_change(p, a, host, lambda apply: op_thresholds.set_(p, start, values, temporary=a.temporary, apply=apply))


def cmd_power(p, a, host):
    """tl power: two power meters compared (ADR 0054); calibrate one to the other, or take that out."""
    if a.action == 'list':
        r = op_power.listing(p)
        if a.json:
            return emit_json(r)
        if not r['sessions'] and not r['calibration']:
            host.say('No ride recorded on two power meters yet. Record one on both (Zwift and a bike computer, say) and '
                     'run tl refresh: the analysis compares them.')
        for x in r['summary']:
            host.say(f"  {x['text']}" + (f" tl power calibrate \"{x['devices'][1]}\" --against \"{x['devices'][0]}\" "
                                          'puts the second on the first\'s scale.' if x.get('level') in ('info', 'warn') else ''))
        for s in r['sessions'][-10:]:
            host.say(f"  {s['date']}  {' / '.join(s['devices'])}: avg {' / '.join(map(str, s['avg_w']))} W, "
                     f"{s['diff_pct']:+.1f}%{'' if s['comparable'] else ' (not comparable)'}" if s['diff_pct'] is not None
                     else f"  {s['date']}  {' / '.join(s['devices'])}: not compared")
        for dev, es in r['calibration'].items():
            for e in es:
                host.say(f"  Calibrated: {dev} x {e['scale']} from {e['from']}" + (f" (against {e['against']})" if e.get('against') else ''))
        return
    start = op_dates.parse(a.date, clock.today(p)) if a.date else None
    if a.action == 'calibrate':
        return run_change(p, a, host, lambda apply: op_power.calibrate(p, a.device, a.against, start, apply=apply))
    if not a.device:
        raise DataError('Which device? e.g. tl power uncalibrate Zwift')
    return run_change(p, a, host, lambda apply: op_power.uncalibrate(p, a.device, start, apply=apply))


def _number(v, name):
    try:
        x = float(v)
        if not math.isfinite(x):   # nan, inf
            raise ValueError
    except ValueError:
        raise DataError(f'--{name.replace("_", "-")}: expected a number, got {v!r}')
    return int(x) if x == int(x) else x


def _new_plan(p, a, host, today, rest):
    if rest:
        raise DataError('tl plan new takes options only, e.g. tl plan new --hours 6-10')
    if (a.weekday_hours is None) != (a.weekend_hours is None):
        raise DataError('Give both --weekday-hours and --weekend-hours (0 for none), e.g. --weekday-hours 1.5 '
                        '--weekend-hours 4')
    avail = op_plan.week_availability(
        _number(a.weekday_hours, 'weekday_hours') if a.weekday_hours is not None else None,
        _number(a.weekend_hours, 'weekend_hours') if a.weekend_hours is not None else None,
        [x for x in (a.rest_days or '').split(',') if x.strip()])
    if not a.hours and not avail:
        raise DataError('How many hours a week can you train? e.g. tl plan new --hours 6-10 (min-max), --hours 8, or '
                        '--weekday-hours 1.5 --weekend-hours 4 [--rest-days mon]')
    lo, _, hi = (a.hours or '').partition('-')
    h_min, h_max = (_number(lo, 'hours'), _number(hi, 'hours')) if hi else (None, _number(lo, 'hours') if lo else None)
    goal = None
    if a.goal:
        if a.event:
            raise DataError('--goal or --event, not both: --event names a race or test you have, --goal adds one.')
        kind, _, value = a.goal.partition('=')
        goal = op_plan.goal_event(kind.strip().lower(), op_dates.parse(a.end, today) if a.end else None,
                                  value.strip() or None, (a.sports or '').split(',')[0].strip() or None)
    elif a.end:
        raise DataError('--end goes with --goal (a race or test has its own date).')
    working = {}
    for kv in a.working or []:
        k, _, v = kv.partition('=')
        if k not in THRESHOLD_ARGS or not v:
            raise DataError(f'--working {kv!r}: FIELD=VALUE with FIELD one of {", ".join(THRESHOLD_ARGS)}')
        working[k] = v if k in config_checks.PACE_FIELDS else _number(v, k)
    start = op_dates.parse(a.start, today) if a.start else None
    sports = [x.strip() for x in a.sports.split(',')] if a.sports else None
    return run_change(p, a, host, lambda apply: op_plan.new(
        p, h_max, event_id=a.event, start=start, hours_min=h_min, approach=a.approach or 'balanced', sports=sports,
        replace=bool(a.replace), keep_mine=bool(a.keep_mine), long_day=a.long_day or 'Sat', working=working, apply=apply, today=today, run_minimum=not a.no_run_minimum,
        strength=int(a.strength) if a.strength in ('1', '2') else a.strength or 'auto',
        equipment=a.equipment or 'dumbbells', name=a.name, goal=goal, availability=avail, max_key=a.max_key))


def cmd_plan_change(p, a, host):
    today = clock.today(p)
    act, rest = a.args[0], a.args[1:]
    if act == 'new':
        return _new_plan(p, a, host, today, rest)
    if act == 'list':
        if rest:
            raise DataError('Usage: tl plan list')
        return _list_plans(p, a, host, today)
    if act in ('archive', 'restore', 'delete'):
        if len(rest) != 1:
            raise DataError(f'Which plan? tl plan {act} "<name>" (tl plan list shows them)')
        op = {'archive': op_plans.archive, 'restore': op_plans.restore, 'delete': op_plans.delete}[act]
        return run_change(p, a, host, lambda apply: op(p, rest[0], apply=apply, today=today))
    if act == 'settings':
        if rest:
            raise DataError('Usage: tl plan settings [--hours 8-11] [--approach A] [--long-day Sun] [--sports bike,run] '
                            '[--strength auto|off|1|2] [--equipment E] [--max-key N] [--run-minimum|--no-run-minimum]')
        values = _setting_values(p, a, today)
        if not values:
            return _show_settings(p, a, host, today)
        return run_change(p, a, host, lambda apply: op_plan.set_settings(p, values, folder=a.plan, apply=apply, today=today))
    if act == 'availability':
        if not rest:
            return _show_settings(p, a, host, today)
        days = dict(_availability(kv) for kv in rest)
        return run_change(p, a, host, lambda apply: op_plan.set_availability(p, days, folder=a.plan, apply=apply,
                                                                             today=today))
    if act == 'week':
        if not rest:
            return _show_settings(p, a, host, today)
        weeks = dict(_week(kv, today) for kv in rest)
        return run_change(p, a, host, lambda apply: op_plan.set_week(p, weeks, folder=a.plan, apply=apply, today=today))
    if act == 'move':
        if len(rest) != 2:
            raise DataError('Usage: tl plan move <day> <to day> [--slot N], e.g. tl plan move thu sat')
        day, to = op_dates.parse(rest[0], today), op_dates.parse(rest[1], today)
        return run_change(p, a, host, lambda apply: op_plan.move(p, day, to, slot=a.slot, folder=a.plan,
                                                                note=a.note or '', apply=apply, today=today))
    ex = [x for x in (a.exercises or '').split(',') if x.strip()] or None
    if act == 'add':
        if len(rest) != 1 or not (ex or (a.sport and (a.workout or a.session and a.hours))):
            raise DataError('Usage: tl plan add <day> --sport bike|run|swim|other --session "Easy run 40 min" '
                            '--hours 0.7 [--tss 35] [--key], e.g. tl plan add sun --sport run --session "Easy run" --hours 0.7; '
                            'or a workout: tl plan add tue --sport bike --workout "15m z2, 4x(8m 95-100% / 4m z1), 10m z1"; '
                            'or a strength session: tl plan add thu --exercises back_squat,single_leg_rdl [--stage max]')
        day = op_dates.parse(rest[0], today)
        hours = _number(a.hours, 'hours') if a.hours is not None else None
        tss = _number(a.tss, 'tss') if a.tss is not None else None
        return run_change(p, a, host, lambda apply: op_plan.add(p, day, a.sport, a.session, hours, planned_tss=tss,
                                                               key=a.key if a.workout else bool(a.key), folder=a.plan, note=a.note or '',
                                                               apply=apply, today=today, exercises=ex,
                                                               stage=a.stage or 'max', workout=a.workout))
    if act == 'edit':
        if not rest:
            raise DataError('Usage: tl plan edit <day> [<day> ...] [--slot N] [--session "..."] [--sport S] [--hours H] '
                            '[--tss N] [--key|--not-key], e.g. tl plan edit thu --hours 1.25 --tss 55')
        days = [op_dates.parse(d, today) for d in rest]
        hours = _number(a.hours, 'hours') if a.hours is not None else None
        tss = _number(a.tss, 'tss') if a.tss is not None else None
        return run_change(p, a, host, lambda apply: op_plan.edit(
            p, days, session=a.session, sport=a.sport, hours=hours, planned_tss=tss, key=a.key, slot=a.slot,
            folder=a.plan, note=a.note or '', apply=apply, today=today, exercises=ex, stage=a.stage or 'max',
            workout=a.workout))
    if act == 'rebuild':
        if rest:
            raise DataError('Usage: tl plan rebuild [--plan FOLDER] [--apply]')
        return run_change(p, a, host, lambda apply: op_plan.rebuild(p, folder=a.plan, apply=apply, today=today))
    if act == 'end':
        if rest:
            raise DataError('Usage: tl plan end [--on DATE] [--plan FOLDER] [--apply]')
        on = op_dates.parse(a.on, today) if a.on else None
        return run_change(p, a, host, lambda apply: op_plan.end(p, on=on, folder=a.plan, apply=apply, today=today))
    if act == 'tests':
        if rest:
            raise DataError('Usage: tl plan tests [--plan FOLDER] [--apply]')
        return run_change(p, a, host, lambda apply: op_plan.tests(p, folder=a.plan, apply=apply, today=today))
    if act == 'undo':
        if rest:
            raise DataError('Usage: tl plan undo [--to REVISION] [--list] [--plan FOLDER]')
        if a.list:
            return _list_revisions(p, a, host, today)
        return run_change(p, a, host, lambda apply: op_plan.undo(p, to=a.to, folder=a.plan, apply=apply, today=today))
    if len(rest) != 1:
        raise DataError('Usage: tl plan skip <day> [--slot N], e.g. tl plan skip tomorrow')
    day = op_dates.parse(rest[0], today)
    return run_change(p, a, host, lambda apply: op_plan.skip(p, day, slot=a.slot, folder=a.plan, note=a.note or '',
                                                            apply=apply, today=today))


def _list_plans(p, a, host, today):
    rows = op_plans.listing(p, today)
    if a.json:
        return emit_json(dict(ok=True, plans=rows))
    if not rows:
        host.say('No plans yet: tl plan new makes one.')
    for r in rows:
        days = f"{r['start']} to {r['end']}" if r['start'] else 'no schedule'
        host.say(f"  {r['status']:<8} {r['folder']}  ({days}, {r['sessions']} sessions"
                 + (f", ended {r['ended']}" if r['ended'] and r['status'] != 'archived' else '') + ')')


def _setting_values(p, a, today):
    values = {}
    if a.hours:
        lo, _, hi = a.hours.partition('-')
        values['weekly_hours'] = dict(min=_number(lo, 'hours'), max=_number(hi, 'hours')) if hi else dict(max=_number(lo, 'hours'))
    for k, v in (('approach', a.approach), ('long_day', a.long_day)):
        if v:
            values[k] = v
    if a.sports:
        values['sports'] = [] if a.sports.strip().lower() == 'none' else [x.strip() for x in a.sports.split(',')]
    if a.no_run_minimum or a.run_minimum:
        values['run_minimum'] = bool(a.run_minimum)
    if a.max_key is not None:
        values['max_key_sessions'] = a.max_key
    if a.strength or a.equipment:
        cur = op_plan.settings(p, a.plan, today)[1].get('strength')
        cur = cur if isinstance(cur, dict) else {}
        if a.strength == 'off':
            values['strength'] = False
        else:
            values['strength'] = dict(sessions=int(a.strength) if a.strength in ('1', '2') else
                                      'auto' if a.strength == 'auto' else cur.get('sessions', 'auto'),
                                      equipment=a.equipment or cur.get('equipment', 'dumbbells'))
    return values


def _availability(kv):
    """mon=0, sat=4, sat=4:bike, thu=1.5/1 (one session), 2026-12-24=off, thu=clear -> (day, dict or None)."""
    k, sep, v = kv.partition('=')
    if not sep or not k.strip():
        raise DataError(f'{kv!r}: day=hours, e.g. mon=0 (a day off), sat=4, sat=4:bike, thu=1.5/1 (one session), '
                        'thu=clear (back to the usual)')
    v = v.strip().lower()
    if v in ('clear', 'usual', 'none', ''):
        return k, None
    v, _, slots = v.partition('/')
    h, _, sport = v.partition(':')
    if slots not in ('', '1', '2'):
        raise DataError(f'{kv!r}: sessions a day after / is 1 or 2')
    return k, dict(max_h=0.0 if h == 'off' else _number(h, 'hours'), sport=sport or '', slots=slots)


def _week(kv, today):
    """2027-01-04=7, =7:easy, =easy, =normal, =clear -> (the day, dict(hours, easy) or None)."""
    k, sep, v = kv.partition('=')
    parts = [x.strip().lower() for x in v.split(':')]
    if not sep or not k.strip() or not parts[0] or len(parts) > 2:
        raise DataError(f'{kv!r}: a day of the week = its hours, e.g. 2027-01-04=7, 2027-01-04=7:easy (an easy week), '
                        '=easy, =normal (not a recovery week) or =clear (as the plan has it)')
    day = op_dates.parse(k, today)
    if parts == ['clear']:
        return day, None
    kinds = {'easy': True, 'normal': False}
    easy = next((kinds[x] for x in parts if x in kinds), None)
    hours = [x for x in parts if x not in kinds]
    if len(hours) > 1 or len(parts) == 2 and not hours:
        raise DataError(f'{kv!r}: hours, then :easy or :normal')
    return day, dict(hours=_number(hours[0], 'hours') if hours else None, easy=easy)


def _show_settings(p, a, host, today):
    name, st, avail = op_plan.settings(p, a.plan, today)
    if a.json:
        return emit_json(dict(ok=True, folder=name, settings=st, availability=avail))
    host.say(f'{name}:')
    for k, v in st.items():
        host.say(f'  {k:<17} {op_plan.show_value(v)}')
    host.say('  availability      ' + ('; '.join(
        f"{r.get('day_or_date')} {r.get('max_h')} h" + (f" {r['sport']}" if r.get('sport') else '')
        + (f" ({r['slots']} session)" if r.get('slots') == '1' else '') for r in avail) or 'every day as long as needed'))
    host.say('Change them with tl plan settings --hours 8-11 ... or tl plan availability mon=0 sat=4, one week with '
             'tl plan week 2027-01-04=7:easy; each previews a '
             'rebuild from today first.')


def _list_revisions(p, a, host, today):
    folder, revs = op_plan.revisions(p, a.plan, today)
    if a.json:
        return emit_json(dict(ok=True, folder=folder, revisions=revs))
    if not revs:
        return host.say(f'{folder} has no earlier versions.')
    host.say(f'Versions of {folder} kept, newest first (each is the plan before that change):')
    for r in revs:
        what = r['summary'] or '{} change(s)'.format(r['n_changes'])
        host.say(f"  {r['name']:<14} {what}")
    host.say('Put one back with tl plan undo --to <name>; tl plan undo alone undoes the last change.')


def cmd_undo(p, a, host):
    """tl undo: put your files back as they were before the last change, or before the one named (ADR 0071)."""
    if a.list:
        rows = op_undo.recent(p, a.last)
        if a.json:
            return emit_json(dict(ok=True, changes=rows))
        for r in rows:
            host.say(f"{r['id']:<19} {r['via']:<9} {r['summary']}" + ('  (undone)' if r['undone'] else ''))
        return host.say('Undo one with tl undo <id>; tl undo alone undoes the last. An undo is undone by its own id.'
                        if rows else 'No changes kept yet.')
    run_change(p, a, host, lambda apply: op_undo.undo(p, a.id, apply=apply))


def cmd_strength(p, a, host):
    """tl strength: the exercise library and your maxes; tl strength set back_squat=100 single_leg_rdl=8x20."""
    hist = config.strength_history(p)
    if a.action == 'list':
        if a.json:
            return emit_json(dict(ok=True, history=hist, exercises=[
                dict(id=k, name=v['name'], pattern=v['pattern'], equipment=v['equipment'], load=v['load'],
                     max=strength_mod.max_on(hist, k)[0]) for k, v in strength_mod.EXERCISES.items()]))
        host.say('Exercises (id, name, equipment; * has a max you can record):')
        for k, v in strength_mod.EXERCISES.items():
            kg, frm = strength_mod.max_on(hist, k)
            host.say(f"  {'*' if v['load'] in ('max', 'added') else ' '} {k:<22} {v['name']:<28} {v['equipment']:<10}"
                     + (f' max {kg:g} kg (from {frm})' if kg else ''))
        host.say('Record a max: tl strength set back_squat=100, or from a set: tl strength set back_squat=8x80.')
        return
    values = {}
    for kv in a.values or []:
        k, sep, v = kv.partition('=')
        if not sep or not k.strip():
            raise DataError(f'{kv!r}: exercise=kg (back_squat=100) or exercise=reps x kg (back_squat=8x80)')
        values[k.strip().lower()] = None if v.strip().lower() in ('', 'none', 'clear') else v.strip()
    start = op_dates.parse(a.date or 'today', clock.today(p))
    return run_change(p, a, host, lambda apply: op_strength.set_(p, start, values, apply=apply))


def cmd_availability(p, a, host):
    """tl availability: your time (ADR 0064); tl availability set 2027-01-14=off 2027-01-16..2027-01-17=1.5."""
    today = clock.today(p)
    if a.action == 'list':
        got = op_availability.listing(p, today)
        if a.json:
            return emit_json(dict(ok=True, **got))
        host.say('Your time from today:' if got['dates'] else 'No days marked from today: every day as your plan\'s usual week.')
        for d, v in sorted(got['dates'].items()):
            host.say(f"  {date.fromisoformat(d):%a %d %b %Y}  {op_availability.show(v)}")
        for e in got['events']:
            host.say(f"  {e['start']} - {e['end']}  {e['name']} ({e['type']}" + (f", {e['limits']}" if e['limits'] else '') + ')')
        host.say('Mark days: tl availability set 2027-01-14=off 2027-01-16=1.5 --note "work dinner" (a preview first).')
        return
    days = {}
    for kv in a.values or []:
        k, v = _availability(kv)
        first, _, last = k.strip().partition('..')
        d0 = op_dates.parse(first, today)
        d1 = op_dates.parse(last, today) if last else d0
        while last and d1 < d0 and not any(c.isdigit() for c in last):   # fri..mon: to the Monday after that Friday
            d1 += timedelta(days=7)
        if d1 < d0:
            raise DataError(f'{k!r}: the range ends ({d1}) before it starts ({d0})')
        if (d1 - d0).days > 366:
            raise DataError(f'{k!r}: a range of at most a year ({d0} to {d1} is {(d1 - d0).days + 1} days)')
        for i in range((d1 - d0).days + 1):
            days[str(d0 + timedelta(days=i))] = None if v is None else dict(
                max_h=v['max_h'], sport=v['sport'] or 'any', slots=v['slots'] or '2', notes=a.note or '')
    if not days:
        raise DataError('Usage: tl availability set 2027-01-14=off 2027-01-16..2027-01-17=1.5 [--note "why"]')
    return run_change(p, a, host, lambda apply: op_availability.set_days(p, days, apply=apply, today=today))


def follow_up(p, host):
    """What runs after a change is written (ops result -> a new analysis, or the dashboard rebuilt)."""
    def run(r):
        if 'analyse' in r['follow_up']:
            analyse(p, clock.today(p), host)
        else:
            dashboard.build(p, latest_run(p))
    return run
