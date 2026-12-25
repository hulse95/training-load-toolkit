"""tl injuries: the athlete's past and recurring injuries (ADR 0087)."""
from trainingload.athlete import injuries
from trainingload.cli.change import run_change
from trainingload.cli.term import emit_json
from trainingload.ops import injuries as op_injuries
from trainingload.platform.errors import DataError


def add_command(sp, parents):
    ap = sp.add_parser('injuries', parents=parents, help='past and recurring injuries, to be reminded of; never changes a plan')
    ap.add_argument('action', nargs='?', choices=['list', 'add', 'edit', 'remove'], default='list')
    ap.add_argument('id', nargs='?', help='edit, remove: the entry (tl injuries lists them)')
    ap.add_argument('--area', help='where, e.g. ankle')
    ap.add_argument('--side', choices=['', *injuries.SIDES])
    ap.add_argument('--what', help='what it was, e.g. sprain')
    ap.add_argument('--when', help='roughly when, e.g. 2019')
    ap.add_argument('--status', choices=injuries.STATUSES, help='default resolved')
    ap.add_argument('--sets-off', metavar='A,B', help=f"sessions that can set it off: {', '.join(injuries.SETS_OFF)}")
    ap.add_argument('--helps', help='what helps')
    ap.add_argument('--notes', help='anything else')
    ap.set_defaults(f=cmd_injuries)


def cmd_injuries(p, a, host):
    fields = {k: getattr(a, k) for k in injuries.EDITABLE if getattr(a, k) is not None}
    if a.action == 'list':
        got, problems = injuries.read(p)
        if a.json:
            return emit_json(dict(ok=not problems, injuries=got, problems=problems))
        for e in got:
            host.say(f"  {e['id']}  {e['side'] + ' ' if e['side'] else ''}{e['area']}: " + ' · '.join(
                x for x in (e['what'], e['when'], e['status'], e['sets_off'] and 'can be set off by ' + e['sets_off'], e['helps'] and 'helps: ' + e['helps'], e['notes']) if x))
        for x in problems:
            host.say('  ! ' + x)
        return None if got or problems else host.say('No injuries listed. tl injuries add --area ankle --what sprain --when 2019')
    if a.action == 'add':
        if a.id:
            raise DataError('add takes its fields as options: tl injuries add --area ankle --what sprain')
        return run_change(p, a, host, lambda apply: op_injuries.add(p, fields, apply=apply))
    if not a.id:
        raise DataError(f'Which entry? tl injuries {a.action} <id> (tl injuries lists them)')
    if a.action == 'edit':
        return run_change(p, a, host, lambda apply: op_injuries.edit(p, a.id, fields, apply=apply))
    return run_change(p, a, host, lambda apply: op_injuries.remove(p, a.id, apply=apply))
