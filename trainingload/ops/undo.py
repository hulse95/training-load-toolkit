"""Undo any change to the athlete's own files (ADR 0071): tl undo, the dashboard's Tools and an assistant's proposal.

The files a change wrote go back to exactly what they were. Only if they are still as that change left them: something
written since (by a later change, or by hand) would be lost with it, so that is refused, naming what to undo first.
An undo is a change like any other: it is kept too, and undoing it by its id redoes what it undid.
"""
import contextlib, difflib, os

from trainingload.ops import changes, history, result
from trainingload.platform import changelog, files
from trainingload.platform.errors import DataError

SHOWN = 12          # lines of a file shown on each side
DERIVED = ('plan_schedule.csv', 'plan_targets.csv', 'plan_decisions.json', 'plan_meta.json', 'progression.json')


def recent(paths, last=20):
    """The changes that can be undone, newest first: [{id, at, op, via, summary, undone, undo_of, files}]."""
    return [dict({k: e.get(k) for k in ('id', 'at', 'op', 'via', 'summary', 'undone', 'undo_of')}, files=sorted(e['files']))
            for e in reversed(history.entries(paths))][:last or None]


def _pick(kept, cid):
    if cid:
        e = next((x for x in kept if x['id'] == cid), None)
        if e is None:
            raise DataError(f'No kept change {cid!r}: tl undo --list shows them.', code='not_found')
        if e['undone']:
            raise DataError(f"{e['summary']!r} is undone already.")
        return e
    e = next((x for x in reversed(kept) if not x['undone'] and not x['undo_of']), None)
    if e is None:
        raise DataError('Nothing to undo. Changes are kept from v0.21 on; for an older plan change, tl plan undo.',
                        code='not_found')
    return e


def _in_plans(paths, name):
    return name.startswith(os.path.basename(paths.plans) + '/')


def _check(paths, kept, e, now):
    """Refuse an undo that would take something written since with it."""
    moved = [n for n, h in e['files'].items() if history.sha(now.get(n)) != h['after']]
    plans = any(_in_plans(paths, n) for n in e['files'])
    later = [x for x in kept[kept.index(e) + 1:] if not x['undone'] and not x['undo_of'] and
             (set(x['files']) & set(moved) or (plans and any(_in_plans(paths, n) for n in x['files'])))]
    if later:   # plans share the days between them, so their changes come undone in order
        raise DataError(f"{len(later)} later change(s) build on {e['summary']!r}. Undo them first, newest first:",
                        [f"{x['id']}  {x['summary']}" for x in reversed(later)])
    if moved:
        raise DataError(f"{', '.join(moved[:3])}{' and more' if len(moved) > 3 else ''} changed since {e['summary']!r}, by hand or "
                        'by another command, and undoing it would lose that. Nothing changed.')


def _lines(data):
    try:
        return (data or b'').decode('utf-8-sig').splitlines()
    except UnicodeDecodeError:
        return []


def _diff(name, now, old):
    """What putting `old` back does to a file: {file, before, after}, the lines that differ."""
    gone: list[str] = []
    back: list[str] = []
    for x in difflib.unified_diff(_lines(now), _lines(old), n=0, lineterm=''):
        if x.startswith(('---', '+++', '@@')):
            continue
        (gone if x[0] == '-' else back).append(x[1:].strip()[:200])
    cut = lambda v: v[:SHOWN] + ([f'... {len(v) - SHOWN} more'] if len(v) > SHOWN else [])
    return dict(file=name, before=None if now is None else cut(gone), after=None if old is None else cut(back))


def _write(paths, put):
    """Every file in put ({name: bytes, or None to take it away}), or, if one can't be written, none of them."""
    done = {}
    try:
        for name, data in put.items():
            p = files.inside(paths.root, name)
            if p is None:
                raise DataError(f'{name} is not a file in the data folder that can be put back.')
            done[name] = files.read_bytes(p) if os.path.isfile(p) else None
            _place(paths, p, data)
    except BaseException:
        for name, data in done.items():
            with contextlib.suppress(OSError):
                _place(paths, files.inside(paths.root, name), data)
        raise


def _place(paths, p, data):
    if data is not None:
        os.makedirs(os.path.dirname(p), mode=0o700, exist_ok=True)
        with files.atomic_write(p, 'wb') as f:
            f.write(data)
        return
    if os.path.exists(p):
        os.remove(p)
    folder = os.path.dirname(p)
    while _in_plans(paths, os.path.relpath(folder, paths.root).replace(os.sep, '/')) and not os.listdir(folder):
        os.rmdir(folder)   # a plan folder, or a revision, that the change had made
        folder = os.path.dirname(folder)


@changes
def undo(paths, change=None, apply=False):
    """Put back the athlete's files as they were before a change: the last one, or the one with this id."""
    kept = history.entries(paths)
    e, now = _pick(kept, change), history.snapshot(paths)
    _check(paths, kept, e, now)
    try:
        put = {n: history.before(paths, e, n) for n in e['files']}
    except (OSError, ValueError) as err:
        raise DataError(f"The copy kept from before {e['summary']!r} is damaged ({err}); nothing changed.") from None
    warnings = []
    if not change:   # what came after it but leaves these files alone: an activity added, an extract retired
        for x in reversed(changelog.read(paths)):
            if x.get('history') == e['id']:
                break
            if not x.get('history') and x.get('op') != 'data.backup':
                warnings.append(f"Not undone by this, though newer: {x.get('summary')}")
    if apply:
        _write(paths, put)
    redo = bool(e['undo_of'])
    what = ('Redone' if redo else 'Undone') if apply else ('Redo' if redo else 'Undo')
    shown = [n for n in e['files'] if os.path.basename(n) not in DERIVED and '/revisions/' not in n]
    return result('changes.undo', f"{what} ({e['at'][:16].replace('T', ' ')}): {e['summary']}",
                  changes=[_diff(n, now.get(n), put[n]) for n in shown or list(e['files'])], warnings=warnings[:5],
                  applied=apply, written=[os.path.join(paths.root, *n.split('/')) for n in shown] if apply else [],
                  follow_up=e.get('follow_up') or ['analyse'], undo_of=e['id'], change=e['id'])
