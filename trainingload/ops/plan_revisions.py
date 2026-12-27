"""A plan over time: adapt it to what was done (ADR 0026), put an earlier version back, and end it (one plan at a time, ADR 0063)."""
import contextlib
import os
import shutil
from datetime import date, timedelta

from trainingload.analysis import runs
from trainingload.ops import changes, result
from trainingload.ops.plan_base import _brief, _diff, _in_force_or_next, _inputs_diff, _last_day, _limits, _plan
from trainingload.plan import build, revise
from trainingload.platform import clock, files, plan_folders
from trainingload.platform.errors import DataError, ToolkitError


ACTIONS = ('drop', 'move', 'replace')


@changes
def adapt(paths, folder=None, apply=False, today=None):
    """tl plan adapt as an operation: what was done against the plan and the changes it proposes (written with
    apply, the previous version kept). The full proposal is under "detail". It needs today's analysis: what was
    done since an older one isn't in it, and its "today" has passed."""
    today = today or clock.today(paths)
    as_of = runs.latest(paths).as_of
    if as_of and as_of < str(today):
        raise DataError(f'The latest analysis is from {as_of}: run tl refresh (or tl analyse) first, so the plan is '
                        'adapted to today.', code='needs_analysis')
    r = revise.propose(paths, folder, apply=apply)
    acts = [c for c in r['changes'] if c['action'] in ACTIONS]
    n = len(acts)
    summary = (f"{'Applied' if r['applied'] else 'Propose'} {n} change{'s' if n != 1 else ''} to the plan."
               if n else 'No changes: the plan stands.')
    return result('plan.adapt', summary, changes=acts, warnings=r['more_running'], applied=bool(r['applied']),
                  written=[r['applied']] if r['applied'] else [], follow_up=['dashboard'], folder=r['folder'],
                  revision=r['applied'], detail=r)


def check_files(paths, folder):
    """Raises if the plan's own files can't be read (cut short, saved in another encoding, emptied)."""
    if not _plan(paths, folder, None)[4]:
        raise DataError('sessions.csv has no sessions.')


def _plan_or_damaged(paths, folder, today):
    """_plan(), and None; or, if its files can't be read but a kept version can, what that version says of the plan,
    no sessions, and why they can't: tl plan undo is the way back, so it can't need the files it puts back."""
    folder = os.path.abspath(folder) if folder else revise.find_plan(paths, today)
    try:
        return *_plan(paths, folder, today), None
    except ToolkitError as e:
        revs = revise.revisions(folder) if folder else []
        for rev in revs:
            with contextlib.suppress(ToolkitError):
                meta = build.read_plan_json(rev['path'])
                return folder, meta, date.fromisoformat(meta['start']), [], [], str(e)
        raise


def revisions(paths, folder=None, today=None):
    """(the plan folder's name, its kept versions newest first) for tl plan undo --list."""
    folder = _plan_or_damaged(paths, folder, today or clock.today(paths))[0]
    return os.path.basename(folder), revise.revisions(folder)


@changes
def undo(paths, to=None, folder=None, apply=False, today=None):
    """Put back the plan as it was before its last change (or before revision `to`, from tl plan undo --list).
    The current version is kept as a revision, so an undo can be undone the same way."""
    today = today or clock.today(paths)
    folder, meta, start, _records, sessions, damaged = _plan_or_damaged(paths, folder, today)
    revs = revise.revisions(folder)
    if not revs:
        raise DataError(f'{os.path.basename(folder)} has no earlier version: nothing has changed it yet.', code='not_found')
    rev = next((r for r in revs if r['name'] == to), None) if to else revs[0]
    if rev is None:
        raise DataError(f"No revision {to!r} in {os.path.basename(folder)}; it has: "
                        + ', '.join(r['name'] for r in revs[:10]), code='not_found')
    old = [revise.normalise(r, start, meta, _limits(paths)) for r in files.read_csv(os.path.join(rev['path'], 'sessions.csv'))]
    later = next(((on, f) for on, f in plan_folders.dated(paths) if on > start), None)
    if later and any(x['date'] >= later[0] for x in old):
        raise DataError(f"That version of {os.path.basename(folder)} runs into {os.path.basename(later[1])}, which starts on "
                        f"{later[0]:%a %d %b}: plans run one after another, so it can't come back while that one is there.")
    diff = _diff(sessions, old, workouts=True)
    inputs = _inputs_diff(folder, rev['path']) if not damaged and os.path.exists(os.path.join(rev['path'], 'plan.json')) else []
    what = (f"undoing {rev['summary'].rstrip('.')!r}" if rev['summary'] and not rev['undo_of']
            else f"redoing what {rev['undo_of']} undid" if rev['undo_of'] else f"the version kept as {rev['name']}")
    later = revs[:revs.index(rev)]
    warnings = [f"The plan's files can't be read ({damaged}), so what changes can't be compared."] if damaged else []
    if later:
        warnings.append(f'{len(later)} later change(s) are undone with it: '
                        + '; '.join(r['summary'] or r['name'] for r in later[:5]) + '.')
    past = [d for d in diff if (d['before'] or d['after'])['date'] < str(today)]
    if past:
        warnings.append(f'{len(past)} of these sessions are before today: the plan for those days changes too.')
    days = revise.your_time_before(paths, [r['path'] for r in later] + [rev['path']])
    if not diff and not inputs and not days:
        return result('plan.undo', f"Nothing to undo: {os.path.basename(folder)} is the same as {rev['name']}.",
                      folder=folder, revision=rev['name'], revisions=revs[:10])
    summary = f"{'Restored' if apply else 'Restore'} the plan from {rev['name']}, {what}: {len(diff)} session(s) change." + (' Its settings change too.' if inputs else '')
    if days:   # the days marked in your time that go back with it (ADR 0064)
        summary += f" {len(days)} day(s) of your time go back as they were: {', '.join(sorted(days)[:5])}" \
                   + (' and more.' if len(days) > 5 else '.')
    kept = revise.restore(paths, folder, meta, start, rev['path'], today, summary,
                          later=[r['path'] for r in later]) if apply else None
    written = [os.path.join(folder, 'sessions.csv'), kept] + ([paths.availability_file] if days else [])
    return result('plan.undo', summary, changes=diff + inputs, warnings=warnings, applied=apply,
                  written=written if kept else [], follow_up=['dashboard'], your_time=days,
                  folder=folder, revision=rev['name'], revisions=revs[:10])


def _end_plan(paths, folder, on, today, replaced_by=None):
    """End a plan on `on`: its sessions after it are taken out, plan.json says when (and which plan took over), and
    the schedule is projected again. The current version is kept as a revision first. Returns that revision."""
    folder, meta, start, records, sessions = _plan(paths, folder, today)
    summary = f'Ended on {on}' + (f' as {replaced_by} took over' if replaced_by else '') + '.'
    rev = revise.keep_version(folder, today, summary)
    try:
        header = list(records[0]) if records else list(build.SESSION_COLUMNS)
        files.write_csv(os.path.join(folder, 'sessions.csv'), header,
                        [[s['row'].get(c, '') for c in header] for s in sessions if s['date'] <= on])
        pj = files.read_json(os.path.join(folder, 'plan.json')) or {}
        pj.update(ended=str(on), **({'replaced_by': replaced_by} if replaced_by else {}))
        files.write_json(os.path.join(folder, 'plan.json'), pj, indent=2)
        tpath = os.path.join(folder, 'plan_targets.csv')
        if os.path.exists(tpath):
            rows = files.read_csv(tpath)
            cols = list(rows[0]) if rows else build.TARGET_COLUMNS
            files.write_csv(tpath, cols, [[r.get(c, '') for c in cols] for r in rows if r.get('start', '') <= str(on)])
        meta = build.read_plan_json(folder)
        run_dir, hist, goal, _, gap_days, ctl0, atl0 = build.starting_state(paths, meta, start)
        build.schedule(folder, meta, start, run_dir, hist, gap_days, ctl0, atl0, goal)
    except BaseException:   # Ctrl-C too: put the plan back as it was, keep nothing of this attempt
        revise.put_back(rev, folder)
        shutil.rmtree(rev, ignore_errors=True)
        raise
    return rev


@changes
def end(paths, on=None, folder=None, apply=False, today=None):
    """End a plan on a day (ADR 0063): by default the first plan that runs into a later one, the day before that one
    starts. Its sessions after that day are taken out (kept in its revisions)."""
    today = today or clock.today(paths)
    plans = plan_folders.dated(paths)
    if folder:
        folder = os.path.abspath(folder)
    else:   # the plan in force (or the next) when it runs into the plan after it; plans in the past stay as they are
        chain = [(d, f) for d, f in plans if f in plan_folders.ahead(paths, today)]
        folder = next((f for (_, f), (on2, _) in zip(chain, chain[1:]) if _last_day(paths, f, today) >= on2),
                      _in_force_or_next(paths, today))
    if not folder:
        raise DataError('No plan to end.', code='not_found')
    folder, _meta, start, _records, sessions = _plan(paths, folder, today)
    later = next(((d, f) for d, f in plans if d > start), None)   # by date: paths may be spelled differently
    if on is None:
        if not later:
            raise DataError(f'Say the day {os.path.basename(folder)} ends: --on YYYY-MM-DD.')
        on = later[0] - timedelta(days=1)
    if on < start:
        raise DataError(f"{os.path.basename(folder)} starts on {start:%a %d %b %Y}: it can't end before that.")
    gone = [s for s in sessions if s['date'] > on]
    if not gone:
        return result('plan.end', f'Nothing to end: {os.path.basename(folder)} has no sessions after {on:%a %d %b %Y}.',
                      folder=folder, on=str(on))
    by = os.path.basename(later[1]) if later and later[0] == on + timedelta(days=1) else None
    warnings = []
    if on < today:
        warnings.append(f'It ends before today: {sum(1 for s in gone if s["date"] < today)} of these sessions are in '
                        'the past, and the plan for those days changes too.')
    if later and on >= later[0]:
        warnings.append(f'{os.path.basename(later[1])} starts on {later[0]:%a %d %b}: the two plans still share days.')
    summary = (f"{'Ended' if apply else 'End'} {os.path.basename(folder)} on {on:%a %d %b %Y}"
               + (f', the day before {by} starts' if by else '') + f': its {len(gone)} session(s) after that are taken '
               'out, kept in its revisions.')
    rev = _end_plan(paths, folder, on, today, by) if apply else None
    return result('plan.end', summary, changes=[dict(before=_brief(s), after=None, date=str(s['date'])) for s in gone],
                  warnings=warnings, applied=apply, written=[folder, rev] if rev else [], follow_up=['dashboard'],
                  folder=folder, on=str(on), replaced_by=by, revision=rev)
