"""tl alcohol: the days the athlete logged alcohol, or none (ADR 0116)."""
from trainingload.athlete import alcohol
from trainingload.cli.change import run_change
from trainingload.cli.term import emit_json
from trainingload.ops import commands
from trainingload.platform.errors import DataError


def add_command(sp, parents):
    ap = sp.add_parser('alcohol', parents=parents, help='days with alcohol, or none: said beside recovery numbers that are off, never scored')
    ap.add_argument('action', nargs='?', choices=['list', 'set', 'remove'], default='list')
    ap.add_argument('day', nargs='?', help='set, remove: the day of the drinking, e.g. yesterday or 2027-02-14')
    ap.add_argument('--to', metavar='DAY', help='the last day, for several alike')
    ap.add_argument('--drinks', metavar='N', help='how many, if you want to keep it')
    ap.add_argument('--none', action='store_true', help='no alcohol that day (a day left out is not logged, which is not the same)')
    ap.set_defaults(f=cmd_alcohol)


def cmd_alcohol(p, a, host):
    if a.action == 'list':
        if a.day:
            raise DataError(f'To log a day: tl alcohol set {a.day}')
        got, problems = alcohol.read(p)
        if a.json:
            return emit_json(dict(ok=not problems, alcohol=got, problems=problems))
        for e in got:
            host.say(f"  {e['date']}  {alcohol.show(e)}")
        for x in problems:
            host.say('  ! ' + x)
        return None if got or problems else host.say('Nothing logged. tl alcohol set yesterday --drinks 2, or --none')
    if not a.day:
        raise DataError(f'Which day? tl alcohol {a.action} yesterday')
    q = {'date': a.day, 'end': a.to}
    if a.action == 'set':
        if a.none and a.drinks:
            raise DataError('--none or --drinks, not both.')
        q.update(alcohol='no' if a.none else '' if a.drinks else 'yes', drinks=a.drinks)
    return run_change(p, a, host, lambda apply: commands.call(p, f'alcohol.{a.action}', dict(q, apply=apply)))
