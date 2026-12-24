"""The plan folders themselves (ADR 0067): list them, archive one (out of plans/ into plans/archive/, where nothing reads
it but these commands and a backup), bring it back, and delete an archived one for good.

Only one plan holds each day, so a plan is archived rather than left beside the one that replaces it. Nothing in it
changes: its sessions, revisions and settings move with it. Deleting is a second step on purpose: only what is
archived can be deleted.
"""
import os
import re
import shutil
from datetime import date, timedelta

from trainingload.ops import changes, result
from trainingload.platform import clock, files, plan_folders
from trainingload.platform.errors import DataError, ToolkitError


def span(folder):
    """(first day, last day) of a plan, from its schedule; None without one that can be read."""
    path = os.path.join(folder, 'plan_schedule.csv')
    try:
        days = [date.fromisoformat(r['date']) for r in files.read_csv(path) if r.get('date')] if os.path.exists(path) else []
    except (KeyError, ValueError, ToolkitError):
        return None
    return (min(days), max(days)) if days else None


def listing(paths, today=None):
    """Every plan, newest first, then the archived ones: [dict(folder, status, start, end, sessions, ended)]. status:
    current, next, past or archived."""
    today = today or clock.today(paths)
    now, out = plan_folders.newest(paths, today), []
    for on, f in reversed(plan_folders.dated(paths)):
        out.append(_row(f, 'current' if f == now else 'next' if on > today else 'past'))
    return out + [_row(f, 'archived') for f in reversed(plan_folders.archived(paths))]


def _row(folder, status):
    days = span(folder)
    try:
        meta = files.read_json(os.path.join(folder, 'plan.json')) or {}
    except (OSError, ValueError):
        meta = {}
    meta = meta if isinstance(meta, dict) else {}
    return dict(folder=os.path.basename(folder), status=status, start=str(days[0]) if days else None,
                end=str(days[1]) if days else None, sessions=_count(folder), ended=meta.get('ended'))


def _count(folder):
    path = os.path.join(folder, 'sessions.csv')
    return len(files.read_csv(path)) if os.path.exists(path) else 0


def find(paths, name, archived=False):
    """The plan folder of this name: its folder's, the name without the date, or a part only one of them has."""
    folders = plan_folders.archived(paths) if archived else [f for _, f in plan_folders.dated(paths)]
    base = [(os.path.basename(f), f) for f in folders]
    want = os.path.basename(str(name or '').strip().rstrip('/\\')).casefold()
    where = 'archived plan' if archived else 'plan'
    if not want:
        raise DataError(f'Which {where}? tl plan list shows them.')
    for test in (lambda b: b == want, lambda b: re.sub(r'^\d{4}_\d{2}_\d{2} ', '', b) == want, lambda b: want in b):
        hits = [f for b, f in base if test(b.casefold())]
        if len(hits) == 1:
            return hits[0]
        if hits:
            raise DataError(f'{len(hits)} plans match {name!r}: ' + '; '.join(sorted(map(os.path.basename, hits)))
                            + '. Give the whole name.')
    raise DataError(f'No {where} is called {name!r} (tl plan list shows them'
                    + ('' if archived else '; an archived one is for tl plan restore or delete') + ').', code='not_found')


def move_to_archive(paths, folder):
    """Move a plan folder into the archive; returns where. A name taken there gets a number."""
    root, name = plan_folders.archive_root(paths), os.path.basename(folder)
    os.makedirs(root, exist_ok=True)
    to = next(p for p in (os.path.join(root, name + (f' ({n})' if n > 1 else '')) for n in range(1, 1000))
              if not os.path.exists(p))
    os.rename(folder, to)
    return to


@changes
def archive(paths, name, apply=False, today=None):
    """Take a plan out of use, kept whole in plans/archive/."""
    today = today or clock.today(paths)
    folder = find(paths, name)
    row, base = _row(folder, None), os.path.basename(folder)
    warnings = []
    if row['end'] and row['end'] >= str(today):
        left = [r for r in files.read_csv(os.path.join(folder, 'sessions.csv')) if (r.get('date') or '') >= str(today)] \
            if os.path.exists(os.path.join(folder, 'sessions.csv')) else []
        rest = [f for _, f in plan_folders.dated(paths) if f != folder]
        covers = any((span(f) or (date.max, date.min))[1] >= today for f in rest)
        warnings.append(f"{base} runs to {row['end']}" + (f' ({len(left)} sessions from today)' if left else '')
                        + ': its days ' + ('are then the other plan\'s, where it has them.' if covers else 'have no plan afterwards.'))
    for _, f in plan_folders.dated(paths):
        pj = files.read_json(os.path.join(f, 'plan.json')) or {}
        if isinstance(pj, dict) and pj.get('replaced_by') == base:
            warnings.append(f'{os.path.basename(f)} was ended for it: tl plan undo --plan "{f}" puts back its later sessions.')
    to = move_to_archive(paths, folder) if apply else None
    return result('plan.archive', f"{'Archived' if apply else 'Archive'} {base}: kept whole in plans/archive, out of the "
                  'dashboard and the plan in force. tl plan restore brings it back.', changes=[dict(before=row, after=None)],
                  warnings=warnings, applied=apply, written=[to] if to else [], follow_up=['dashboard'], folder=base)


@changes
def restore(paths, name, apply=False, today=None):
    """Bring an archived plan back, unless another plan holds some of its days."""
    folder = find(paths, name, archived=True)
    base = re.sub(r' \(\d+\)$', '', os.path.basename(folder))
    to, days = os.path.join(paths.plans, base), span(folder)
    if os.path.exists(to):
        raise DataError(f'There is a plan called {base} already: archive that one first.')
    for _, f in plan_folders.dated(paths):
        other = span(f)
        if days and other and other[0] <= days[1] and days[0] <= other[1]:
            raise DataError(f'{os.path.basename(f)} holds {max(days[0], other[0]):%d %b %Y} to {min(days[1], other[1]):%d %b %Y}, '
                            f'days of {base} too: one plan holds each day, so archive or end that one first.')
    if apply:
        os.rename(folder, to)
    return result('plan.restore', f"{'Brought' if apply else 'Bring'} back {base}"
                  + (f' ({days[0]:%d %b %Y} to {days[1]:%d %b %Y})' if days else '') + ' from the archive.',
                  changes=[dict(before=None, after=_row(to if apply else folder, None))], applied=apply,
                  written=[to] if apply else [], follow_up=['dashboard'], folder=base)


@changes
def delete(paths, name, apply=False, today=None):
    """Delete an archived plan and everything in its folder, for good."""
    folder = find(paths, name, archived=True)
    row = _row(folder, None)
    held = [os.path.relpath(os.path.join(d, f), folder) for d, _, fs in os.walk(folder) for f in fs]
    known = {'plan.json', 'sessions.csv', 'plan_schedule.csv', 'plan_meta.json', 'plan_targets.csv', 'plan_decisions.json',
             'projected_ctl.png', 'availability.csv', 'progression.json', 'plan_matches.csv', '.DS_Store'}
    own = sorted(f for f in held if f not in known and not f.startswith('revisions' + os.sep))
    warnings = ['This can\'t be undone: only a backup of the data folder would have it.']
    if own:
        warnings.append(f"The folder also holds {len(own)} file(s) the plan commands didn't write: " + ', '.join(own[:5])
                        + (' ...' if len(own) > 5 else '') + '.')
    if apply:
        shutil.rmtree(folder)
    return result('plan.delete', f"{'Deleted' if apply else 'Delete'} the archived plan {row['folder']}: {row['sessions']} "
                  f'sessions, {len(held)} files.', changes=[dict(before=row, after=None)], warnings=warnings, applied=apply,
                  written=[folder] if apply else [], follow_up=['dashboard'], folder=row['folder'])


def in_the_way(paths, start, end):
    """The plan folders that start on a day of a new plan from start to end, oldest first."""
    return [f for on, f in plan_folders.dated(paths) if start <= on <= end]


def weeks_of(sessions, start):
    """{Monday 'YYYY-MM-DD': dict(hours, tss)} of a plan's sessions from start on; races and tests count for TSS only, as
    in a new plan's weeks."""
    out: dict[str, dict] = {}
    for s in sessions:
        if s['date'] < start:
            continue
        w = out.setdefault(str(s['date'] - timedelta(days=s['date'].weekday())), dict(hours=0.0, tss=0.0))
        w['hours'] += 0 if s['session'].startswith(('RACE', 'TEST')) else s['hours']
        w['tss'] += s['planned_tss'] or 0
    return {k: dict(hours=round(v['hours'], 1), tss=round(v['tss'])) for k, v in out.items()}
