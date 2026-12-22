"""Your time (ADR 0064): mark the days you can't train or have less time for, then rebuild the plans that hold them.

The dates are the athlete's (availability.csv in the data folder), not one plan's: every generated plan reads them, now
and when it is made. A change previews each generated plan holding a changed date rebuilt from today with them, as
tl plan availability does; on apply the plans' current files are kept as revisions, each with the file as it was, so
tl plan undo puts the days back too. A hand-written plan isn't rebuilt: its sessions on those days are warned about.
"""
import os
import shutil
from datetime import date

from trainingload.athlete import availability as your_time, events as events_mod
from trainingload.ops import changes, plan as op_plan, result
from trainingload.platform import clock, files, plan_folders
from trainingload.plan import build, revise

DAY = '%a %d %b'


def show(v):
    """A day's mark in words: off, 1.5 h, run only, one session, and its note."""
    if v is None:
        return 'as usual'
    out = "can't train" if not v['max_h'] else f"up to {v['max_h']:g} h"
    if v.get('sport') not in (None, '', 'any'):
        out += f" {v['sport']} only"
    if int(v.get('slots') or 2) == 1 and v['max_h']:
        out += ', one session'
    return out + (f" ({v['notes']})" if v.get('notes') else '')


def _holders(paths, changed, today):
    """[(plan folder, the changed dates it holds)]: each date goes to the plan that holds it (ADR 0062, 0063)."""
    chain = [(on, f) for on, f in plan_folders.dated(paths) if f in plan_folders.ahead(paths, today)]
    out = []
    for i, (on, f) in enumerate(chain):
        until = chain[i + 1][0] if i + 1 < len(chain) else None
        held = [d for d in changed if date.fromisoformat(d) >= on and (until is None or date.fromisoformat(d) < until)]
        if held:
            out.append((f, held))
    return out


def clashes(sessions, after, held):
    """A hand-written plan's sessions on the days held that the marks rule out: a day off, more hours than the day has,
    a sport the day isn't for, or two sessions on a day for one."""
    out: list = []
    by: dict = {}
    for s in sessions:
        if str(s['date']) in held and after.get(str(s['date'])) and s['hours']:
            by.setdefault(s['date'], []).append(s)
    for day, ss in sorted(by.items()):
        v, names, hours = after[str(day)], ' and '.join(s['session'] for s in ss), sum(s['hours'] for s in ss)
        wrong = [s for s in ss if v.get('sport') not in (None, '', 'any') and s['sport'] != v['sport']]
        why = ("it's a day you can't train" if not v['max_h'] else f"it's {hours:g} h and you have {v['max_h']:g}"
               if hours > v['max_h'] + 1e-9 else f"it's {wrong[0]['sport']} and the day is {v['sport']} only" if wrong
               else 'the day is for one session' if int(v.get('slots') or 2) == 1 and len(ss) > 1 else None)
        if why:
            out.append(f"{names} on {day:{DAY}}: {why}. Move or skip it (tl plan move / skip).")
    return out


def describe(now, after, changed):
    return ', '.join(f"{date.fromisoformat(d):{DAY}} {show(after.get(d))}" for d in changed)


@changes
def set_days(paths, days, apply=False, today=None):
    """Mark days: {YYYY-MM-DD: dict(max_h, sport, slots, notes), or None for as usual}. Previews, and with apply
    writes, availability.csv in the data folder and the generated plans that hold the days, rebuilt from today. Every
    plan is previewed before any is written, and one that fails on apply puts back those already written."""
    today = today or clock.today(paths)
    now, after, changed = your_time.merged(paths, days, today)
    if not changed:
        return result('availability.set', 'Nothing changes: those days are marked that way already.', dates=after,
                      changes=[], plans=[], weeks=[], sessions=[])
    what = describe(now, after, changed)
    warnings, weeks, diff, plans, todo = [], [], [], [], []
    for folder, held in _holders(paths, changed, today):
        name = os.path.basename(folder)
        if not op_plan._rebuildable(folder):
            sessions = op_plan._plan(paths, folder, today)[4]
            warnings += [f'{name} (not rebuilt: ' + ('written by hand' if build.read_plan_json(folder)['mode'] != 'generate'
                                                      else 'it has ended') + f'): {c}' for c in clashes(sessions, after, held)]
            continue
        r = op_plan._regenerate(paths, folder, today, lambda work: None, 'availability.set', what, False, dates=after)
        warnings += [f'{name}: {w}' for w in r['warnings']]
        weeks += [dict(w, plan=name) for w in r['weeks']]
        diff += [dict(c, plan=name) for c in r['changes']]
        plans.append(dict(folder=name, summary=r['summary'], sessions=len(r['changes']), fitness=r.get('fitness')))
        if r['changes']:
            todo.append((folder, held))
    revs = _apply(paths, todo, now, after, what, today) if apply else []
    n = sum(p['sessions'] for p in plans)
    summary = (f"{'Saved' if apply else 'Save'} your time: {what}. "
               + (f"{n} session(s) change in {', '.join(p['folder'] for p in plans if p['sessions'])}, rebuilt from "
                  f"{today:{DAY}}." if n else 'No session in a generated plan changes.' if plans
                  else 'No generated plan holds those days.'))
    return result('availability.set', summary,
                  changes=[dict(date=d, before=now.get(d), after=after.get(d)) for d in changed],
                  warnings=warnings, applied=apply, written=[your_time.file_path(paths), *revs] if apply else [],
                  follow_up=['dashboard'], dates=after, plans=plans, weeks=weeks, sessions=diff,
                  fitness=next((p['fitness'] for p in plans if p.get('fitness')), None))


def _apply(paths, todo, now, after, what, today):
    """Rebuild each plan (each keeps a revision with the dates it holds as they were, so tl plan undo puts back those
    days only), then write your time. On a failure the plans already rebuilt are put back and nothing is kept."""
    done = []
    try:
        for folder, held in todo:
            r = op_plan._regenerate(paths, folder, today, lambda work: None, 'availability.set', what, True, dates=after)
            if r.get('revision'):
                done.append((folder, r['revision']))
                files.write_json(os.path.join(r['revision'], revise.YOUR_TIME), {d: now.get(d) for d in held})
        your_time.write(paths, after)
    except BaseException:   # Ctrl-C too
        for folder, rev in done:
            for f in os.listdir(rev):
                if f not in ('changes.json', revise.YOUR_TIME):
                    shutil.copy2(os.path.join(rev, f), os.path.join(folder, f))
            shutil.rmtree(rev, ignore_errors=True)
        raise
    return [rev for _, rev in done]


def listing(paths, today):
    """Your time from today, and the events that limit days (travel, holidays, camps, illness, injury) from today."""
    days = {d: v for d, v in your_time.read_checked(paths).items() if d >= str(today)}
    evs, _ = events_mod.read(paths)
    limits = [dict(id=e['id'], name=e['name'], type=e['type'], start=e['start'], end=e.get('end') or e['start'],
                   limits=e.get('limits') or '') for e in evs
              if (e.get('end') or e['start']) >= str(today) and e['type'] not in ('race', 'test')]
    return dict(dates=days, events=limits)
