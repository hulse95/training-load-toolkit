"""tl events add/edit, tl thresholds, tl plan new/move/skip/add/edit: a change through the operations layer (ADR 0028),
previewed, then written with --apply or after a yes at a terminal, then followed by what it needs."""

from trainingload.analysis.runs import latest_run
from trainingload.cli import term
from trainingload.cli.analyse import finish_with_dashboard, run_with_progress as analyse
from trainingload.cli.term import emit_json
from trainingload.dashboard import build as dashboard
from trainingload.ops import dates as op_dates, events as op_events, plan as op_plan, strength as op_strength, \
    thresholds as op_thresholds
from trainingload.plan import strength as strength_mod
from trainingload.platform import clock, config
from trainingload.platform.errors import DataError, ToolkitError


def run_change(p, a, host, op):
    """op(apply) -> an ops result. Show the proposal; write with --apply, or after a yes at a terminal; then run what
    the change needs (a new analysis, or the dashboard)."""
    try:
        r = op(bool(a.apply))
        if not r['applied'] and r['changes'] and not a.json and term.interactive():
            show_change(host, r)
            if not term.confirm('Apply?'):
                host.say('Nothing written.')
                return
            r = op(True)
    except ToolkitError as e:
        if a.json:
            emit_json(dict(ok=False, **e.as_dict()))
        raise
    show_change(host, r, brief=r['applied'] and not a.apply)
    if r['applied']:
        run = analyse(p, clock.today(p), host) if 'analyse' in r['follow_up'] else latest_run(p)
        if 'analyse' not in r['follow_up']:
            dashboard.build(p, run)
        finish_with_dashboard(p, run, host, not a.no_open)
    elif r['changes']:
        host.say('Nothing written. To apply, run it again with --apply.')
    if a.json:
        emit_json(dict(ok=True, **r))


def show_change(host, r, brief=False):
    """A change, as the terminal shows it: what it does, then the details, then anything to know."""
    host.say(r['summary'])
    if not brief:
        for c in r['changes']:
            b, af = c.get('before'), c.get('after')
            if r['op'] == 'strength.set':
                af = af or {}
                host.say('  ' + ', '.join(f'{k} {v}' for k, v in af.items()))
            elif r['op'].startswith('plan.') and r['op'] != 'plan.new':
                if r['op'] == 'plan.edit':
                    host.say(f"  {b['date']} {b['session']} ({b['sport']}, {b['hours']:g} h, {b['planned_tss']} TSS)"
                             f"\n{'':>13}-> {af['session']} ({af['sport']}, {af['hours']:g} h, {af['planned_tss']} TSS)")
                elif b is None:
                    host.say(f"  {af['date']} + {af['session']} ({af['sport']}, {af['hours']:g} h, {af['planned_tss']} TSS)"
                             f"  [{c['reason']}]")
                else:
                    host.say(f"  {b['date']} {b['session']} ({b['hours']:g} h, {b['planned_tss']} TSS)"
                             + (f" -> {af['date']}" if af else ' -> skipped') + f"  [{c['reason']}]")
        if r['op'] == 'plan.new':
            ph = ', '.join(f"{x['phase']} wk {x['weeks'][0]}-{x['weeks'][1]}" for x in r['phases'])
            host.say(f'  Phases: {ph}' + (f" (CTL ramp at most {r['ramp_cap']:g}/week)" if r.get('ramp_cap') else ''))
            for w in r['weeks']:
                host.say(f"  wk {w['week']:>2} {w['start']}  {w['phase'] + (' (recovery)' if w['recovery'] else ''):<20} "
                         f"{w['hours']:>5.1f} h {w['tss']:>4} TSS")
    for w in r['warnings']:
        host.say(f'  ! {w}')
    for f in r['written']:
        host.say(f'  wrote {f}')


EVENT_FIELDS = ('name', 'start', 'end', 'type', 'priority', 'sport', 'discipline', 'distance_km', 'elevation_m',
                'duration_h', 'target', 'result', 'status', 'notes', 'limits')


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


def cmd_thresholds(p, a, host):
    if a.action == 'list':
        hist = (config.raw(p).get('thresholds') or {}).get('history') or []
        if a.json:
            return emit_json(dict(history=hist))
        if not hist:
            host.say('No dated thresholds recorded yet: tl thresholds set --ftp-w 280 records one from today.')
        for e in hist:
            host.say(f"  from {e.get('from')}: " + ', '.join(f'{k} {v}' for k, v in e.items() if k != 'from'))
        return
    values = {}
    for k in THRESHOLD_ARGS:
        v = getattr(a, k)
        if v is not None:
            values[k] = v if k in config.PACE_FIELDS else _number(v, k)
    for k in a.clear or []:
        values[k] = None
    if not values:
        raise DataError('Which value? e.g. tl thresholds set --ftp-w 280 (or --lthr, --run-threshold-pace 4:20, ...)')
    start = op_dates.parse(a.date or 'today', clock.today(p))
    return run_change(p, a, host, lambda apply: op_thresholds.set_(p, start, values, apply=apply))


def _number(v, name):
    try:
        x = float(v)
    except ValueError:
        raise DataError(f'--{name.replace("_", "-")}: expected a number, got {v!r}')
    return int(x) if x == int(x) else x


def cmd_plan_change(p, a, host):
    today = clock.today(p)
    act, rest = a.args[0], a.args[1:]
    if act == 'new':
        if rest:
            raise DataError('tl plan new takes options only, e.g. tl plan new --hours 6-10')
        if not a.hours:
            raise DataError('How many hours a week can you train? e.g. tl plan new --hours 6-10 (min-max) or --hours 8')
        lo, _, hi = a.hours.partition('-')
        h_min, h_max = (_number(lo, 'hours'), _number(hi, 'hours')) if hi else (None, _number(lo, 'hours'))
        working = {}
        for kv in a.working or []:
            k, _, v = kv.partition('=')
            if k not in THRESHOLD_ARGS or not v:
                raise DataError(f'--working {kv!r}: FIELD=VALUE with FIELD one of {", ".join(THRESHOLD_ARGS)}')
            working[k] = v if k in config.PACE_FIELDS else _number(v, k)
        start = op_dates.parse(a.start, today) if a.start else None
        sports = [x.strip() for x in a.sports.split(',')] if a.sports else None
        return run_change(p, a, host, lambda apply: op_plan.new(
            p, h_max, event_id=a.event, start=start, hours_min=h_min, approach=a.approach, sports=sports,
            long_day=a.long_day, working=working, apply=apply, today=today, run_minimum=not a.no_run_minimum,
            strength=a.strength if a.strength in ('auto', 'off') else int(a.strength), equipment=a.equipment))
    if act == 'move':
        if len(rest) != 2:
            raise DataError('Usage: tl plan move <day> <to day> [--slot N], e.g. tl plan move thu sat')
        day, to = op_dates.parse(rest[0], today), op_dates.parse(rest[1], today)
        return run_change(p, a, host, lambda apply: op_plan.move(p, day, to, slot=a.slot, folder=a.plan,
                                                                note=a.note or '', apply=apply, today=today))
    ex = [x for x in (a.exercises or '').split(',') if x.strip()] or None
    if act == 'add':
        if len(rest) != 1 or not (ex or (a.sport and a.session and a.hours)):
            raise DataError('Usage: tl plan add <day> --sport bike|run|swim|other --session "Easy run 40 min" '
                            '--hours 0.7 [--tss 35] [--key], e.g. tl plan add sun --sport run --session "Easy run" --hours 0.7; '
                            'or a strength session: tl plan add thu --exercises back_squat,single_leg_rdl [--stage max]')
        day = op_dates.parse(rest[0], today)
        hours = _number(a.hours, 'hours') if a.hours is not None else None
        tss = _number(a.tss, 'tss') if a.tss is not None else None
        return run_change(p, a, host, lambda apply: op_plan.add(p, day, a.sport, a.session, hours, planned_tss=tss,
                                                               key=bool(a.key), folder=a.plan, note=a.note or '',
                                                               apply=apply, today=today, exercises=ex,
                                                               stage=a.stage or 'max'))
    if act == 'edit':
        if not rest:
            raise DataError('Usage: tl plan edit <day> [<day> ...] [--slot N] [--session "..."] [--sport S] [--hours H] '
                            '[--tss N] [--key|--not-key], e.g. tl plan edit thu --hours 1.25 --tss 55')
        days = [op_dates.parse(d, today) for d in rest]
        hours = _number(a.hours, 'hours') if a.hours is not None else None
        tss = _number(a.tss, 'tss') if a.tss is not None else None
        return run_change(p, a, host, lambda apply: op_plan.edit(
            p, days, session=a.session, sport=a.sport, hours=hours, planned_tss=tss, key=a.key, slot=a.slot,
            folder=a.plan, note=a.note or '', apply=apply, today=today, exercises=ex, stage=a.stage or 'max'))
    if len(rest) != 1:
        raise DataError('Usage: tl plan skip <day> [--slot N], e.g. tl plan skip tomorrow')
    day = op_dates.parse(rest[0], today)
    return run_change(p, a, host, lambda apply: op_plan.skip(p, day, slot=a.slot, folder=a.plan, note=a.note or '',
                                                            apply=apply, today=today))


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


def follow_up(p, host):
    """What runs after a change is written (ops result -> a new analysis, or the dashboard rebuilt)."""
    def run(r):
        if 'analyse' in r['follow_up']:
            analyse(p, clock.today(p), host)
        else:
            dashboard.build(p, latest_run(p))
    return run
