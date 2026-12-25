"""tl lab: tests done in a laboratory (ADR 0096), and reading a report of one (ADR 0097)."""
import os, shlex

from trainingload.athlete import lab_tests
from trainingload.cli.change import run_change
from trainingload.cli.term import emit_json
from trainingload.ops import lab_report, lab_tests as op_lab
from trainingload.platform.errors import DataError

HELP = {'date': 'the day of the test, YYYY-MM-DD', 'sport': 'bike or run', 'lab': 'who did it', 'vo2max': 'ml/kg/min', 'weight_kg': 'on the day', 'max_hr': 'bpm',
        'lt1': 'the first (aerobic) threshold: watts, or min:sec per km', 'lt1_hr': 'heart rate there', 'lt2': 'the second (anaerobic) threshold', 'lt2_hr': 'heart rate there',
        'threshold': 'the FTP or threshold pace the lab gave, if other than lt2', 'zones': "the tops of the lab's zones 1 to 4 or 5: A,B,C,D[,E]",
        'zones_hr': 'the same by heart rate', 'notes': 'anything else'}
SHOWN = {'vo2max': 'VO2max', 'weight_kg': 'kg', 'max_hr': 'max HR', 'lt1': 'LT1', 'lt1_hr': 'LT1 HR', 'lt2': 'LT2', 'lt2_hr': 'LT2 HR', 'threshold': 'threshold',
         'zones': 'zones up to', 'zones_hr': 'zones by HR up to'}


def add_command(sp, parents):
    ap = sp.add_parser('lab', parents=parents, help='tests done in a laboratory: VO2max, thresholds, zones')
    ap.add_argument('action', nargs='?', choices=['list', 'read', 'add', 'edit', 'remove'], default='list')
    ap.add_argument('id', nargs='*', help='edit, remove: the test (tl lab lists them); read: the report, a PDF or photos of its pages')
    for f in lab_tests.EDITABLE:
        ap.add_argument('--' + f.replace('_', '-'), help=HELP[f])
    ap.set_defaults(f=cmd_lab)


def cmd_lab(p, a, host):
    fields = {k: getattr(a, k) for k in lab_tests.EDITABLE if getattr(a, k) is not None}
    if a.action == 'list':
        got, problems = lab_tests.read(p)
        if a.json:
            return emit_json(dict(ok=not problems, tests=[dict(e, use=op_lab.uses(e)) for e in got], problems=problems))
        for e in got:
            host.say(f"  {e['id']}  {e['date']} {e['sport']}{', ' + e['lab'] if e['lab'] else ''}: "
                     + ' · '.join([*(f'{name} {e[k]}' for k, name in SHOWN.items() if e[k]), *([e['notes']] if e['notes'] else [])]))
            for u in op_lab.uses(e):
                host.say(f'      to use it: {u}')
        for x in problems:
            host.say('  ! ' + x)
        return None if got or problems else host.say('No lab tests yet. tl lab add --date 2026-03-14 --sport bike --vo2max 52 --lt2 240 --lt2-hr 168')
    if a.action == 'read':
        return _read(a, host)
    if a.action == 'add':
        if a.id:
            raise DataError('add takes its fields as options: tl lab add --date 2026-03-14 --sport bike --vo2max 52')
        return run_change(p, a, host, lambda apply: op_lab.add(p, fields, apply=apply))
    if len(a.id) != 1:
        raise DataError(f'Which test? tl lab {a.action} <id> (tl lab lists them)')
    if a.action == 'edit':
        return run_change(p, a, host, lambda apply: op_lab.edit(p, a.id[0], fields, apply=apply))
    return run_change(p, a, host, lambda apply: op_lab.remove(p, a.id[0], apply=apply))


def _read(a, host):
    """What a report says, for the athlete to check, with the command that would save it."""
    reports = []
    for path in a.id:
        try:
            with open(os.path.expanduser(path), 'rb') as f:
                reports.append((f.read(lab_report.MAX_BYTES + 1), os.path.basename(path)))
        except OSError as e:
            raise DataError(f'{path}: {e.strerror}.', code='not_found') from None
    r = lab_report.read(reports)
    if a.json:
        return emit_json(dict(ok=True, **r))
    sports = [a.sport] if a.sport in lab_tests.SPORTS else [r['sport']] if r['sport'] else list(lab_tests.SPORTS)
    for sport in sports:
        got = r[sport]
        host.say(f"As a {'cycling' if sport == 'bike' else 'running'} test:" if got['values'] else 'No results were recognised in it.')
        for k, v in got['values'].items():
            host.say(f"  {SHOWN.get(k, k)}: {v}    (read from: {got['lines'][k]})")
        for n in got['notes']:
            host.say('  ! ' + n)
        if got['values']:
            host.say('  Check them against the report, then: ' + shlex.join(['tl', 'lab', 'add', '--sport', sport, *(
                x for k in lab_tests.EDITABLE if k in got['values'] for x in ('--' + k.replace('_', '-'), got['values'][k]))]))
    return None
