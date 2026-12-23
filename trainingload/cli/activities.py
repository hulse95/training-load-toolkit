"""tl activities: recent sessions; correct one (sport, load, race, name), take a correction back, or add a session no
device recorded (ADR 0036). Changes go through ops.activities, previewed first like every change."""
from trainingload.cli.change import run_change
from trainingload.cli.term import emit_json
from trainingload.ops import activities as op_act, scoring
from trainingload.platform import clock
from trainingload.platform.errors import DataError


def _load(a):
    """--tss N / --rpe N -> the correction's tss value ('45' or 'rpe:7'); --tss clear -> None (back to the source)."""
    if a.tss is not None and a.rpe is not None:
        raise DataError('Give --tss or --rpe, not both.')
    if a.rpe is not None:
        return f'rpe:{a.rpe}'
    return a.tss


def cmd_activities(p, a, host):
    today = clock.today(p)
    if a.action == 'list':
        r = op_act.list_(p, days=a.days, today=today)
        if a.json:
            return emit_json(dict(ok=True, **r))
        if not r['activities']:
            host.say(f"No analysed sessions since {r['since']} (tl analyse runs the analysis).")
            return
        host.say(f"Sessions since {r['since']} (newest first; * corrected):")
        for x in r['activities']:
            fix = ', '.join(f'{k} {v}' for k, v in (x['correction'] or {}).items() if k != 'note')
            host.say(f"  {'*' if x['corrected'] else ' '} {x['start']}  {x['uid']:<24} {x['sport']:<14} "
                     f"{x['hours']:>4.1f} h {x['tss']:>5.0f} TSS ({x['method']})  {x['name']}"
                     + (f"   [{', '.join(x['recorded'])}]" if x['recorded'] else '') + (f"   {x['device']}" if x['device'] else '')
                     + (f'   [corrected: {fix}]' if fix else ''))
        host.say('Correct one: tl activities correct <id or date[#n]> --sport strength --rpe 7. '
                 'Add an unrecorded one: tl activities add <date> --sport strength --minutes 45 --rpe 7.')
        return
    if a.action == 'correct':
        if len(a.args) != 1:
            raise DataError('Which activity? tl activities correct <id or date[#n]> --sport ... (tl activities lists them)')
        fields = {k: v for k, v in (('sport', a.sport), ('tss', _load(a)), ('race', a.race), ('name', a.name),
                                 ('timezone', a.timezone))
                  if v is not None}
        return run_change(p, a, host, lambda apply: op_act.correct(p, a.args[0], fields, note=a.note, apply=apply,
                                                                    today=today))
    if a.action == 'uncorrect':
        if len(a.args) != 1:
            raise DataError('Which activity? tl activities uncorrect <id or date[#n]> [--field sport]')
        return run_change(p, a, host, lambda apply: op_act.uncorrect(p, a.args[0], a.field or None, apply=apply,
                                                                      today=today))
    if a.action == 'rescore':
        if not a.args:
            raise DataError('Which rides? tl activities rescore <id> ... (tl check lists those the source scored on a wrong FTP)')
        return run_change(p, a, host, lambda apply: scoring.rescore(p, a.args, note=a.note or '', apply=apply))
    if a.action == 'add':
        if len(a.args) != 1 or not a.sport or a.minutes is None:
            raise DataError('tl activities add <date> --sport strength --minutes 45 [--rpe 7 | --tss 40] [--time 18:30]')
        tss = None
        if a.tss is not None:
            try:
                tss = float(a.tss)
            except ValueError:
                raise DataError(f'--tss {a.tss!r}: a number')
        return run_change(p, a, host, lambda apply: op_act.add(
            p, a.args[0], a.sport, a.minutes, rpe=a.rpe, tss=tss, name=a.name or '', time=a.time or '12:00',
            note=a.note or '', apply=apply, today=today))
    if a.action == 'remove':
        if len(a.args) != 1:
            raise DataError('Which session? tl activities remove manual:<id> (only sessions added by hand)')
        return run_change(p, a, host, lambda apply: op_act.remove(p, a.args[0], apply=apply))
