"""Your time (ADR 0064): mark the days you can't train or have less time for, then rebuild the plans that hold them.

The dates are the athlete's (availability.csv in the data folder), not one plan's: every generated plan reads them, now
and when it is made. A change previews each generated plan holding a changed date rebuilt from today with them, as
tl plan availability does; on apply the plans' current files are kept as revisions, each with the file as it was, so
tl plan undo puts the days back too. A hand-written plan isn't rebuilt: its sessions on those days are warned about.
"""
import os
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
    """A hand-written plan's sessions on the days held that the marks rule out: too long, the wrong sport, or a day off."""
    out = []
    for s in sessions:
        v = after.get(str(s['date']))
        if str(s['date']) not in held or v is None or not s['hours']:
            continue
        why = ("it's a day you can't train" if not v['max_h'] else f"it's {s['hours']:g} h and you have {v['max_h']:g}"
               if s['hours'] > v['max_h'] else f"it's {s['sport']} and the day is {v['sport']} only"
               if v.get('sport') not in (None, '', 'any') and s['sport'] != v['sport'] else None)
        if why:
            out.append(f"{s['session']} on {s['date']:{DAY}}: {why}. Move or skip it (tl plan move / skip).")
    return out


def describe(now, after, changed):
    return ', '.join(f"{date.fromisoformat(d):{DAY}} {show(after.get(d))}" for d in changed)


@changes
def set_days(paths, days, apply=False, today=None):
    """Mark days: {YYYY-MM-DD: dict(max_h, sport, slots, notes), or None for as usual}. Previews, and with apply
    writes, availability.csv in the data folder and the generated plans that hold the days, rebuilt from today."""
    today = today or clock.today(paths)
    now, after, changed = your_time.merged(paths, days, today)
    if not changed:
        return result('availability.set', 'Nothing changes: those days are marked that way already.', dates=after)
    what = describe(now, after, changed)
    warnings, weeks, diff, plans, revs = [], [], [], [], []
    for folder, held in _holders(paths, changed, today):
        name = os.path.basename(folder)
        if not op_plan._rebuildable(folder):
            sessions = op_plan._plan(paths, folder, today)[4]
            warnings += [f'{name} (not rebuilt: ' + ('written by hand' if build.read_plan_json(folder)['mode'] != 'generate'
                                                      else 'it has ended') + f'): {c}' for c in clashes(sessions, after, held)]
            continue
        r = op_plan._regenerate(paths, folder, today, lambda work: None, 'availability.set', what, apply, dates=after)
        warnings += [f'{name}: {w}' for w in r['warnings']]
        weeks += [dict(w, plan=name) for w in r['weeks']]
        diff += [dict(c, plan=name) for c in r['changes']]
        plans.append(dict(folder=name, summary=r['summary'], sessions=len(r['changes']), fitness=r.get('fitness')))
        if r.get('revision'):
            revs.append(r['revision'])
    before = your_time.snapshot(paths)
    if apply:
        for rev in revs:   # the file as it was goes with each plan's revision: tl plan undo puts the days back too
            files.write_text(os.path.join(rev, revise.YOUR_TIME), before)
        your_time.write(paths, after)
    n = sum(p['sessions'] for p in plans)
    summary = (f"{'Saved' if apply else 'Save'} your time: {what}. "
               + (f"{n} session(s) change in {', '.join(p['folder'] for p in plans)}, rebuilt from {today:{DAY}}."
                  if n else 'No session in a generated plan changes.' if plans else 'No generated plan holds those days.'))
    return result('availability.set', summary,
                  changes=[dict(date=d, before=now.get(d), after=after.get(d)) for d in changed],
                  warnings=warnings, applied=apply, written=[your_time.file_path(paths), *revs] if apply else [],
                  follow_up=['dashboard'], dates=after, plans=plans, weeks=weeks, sessions=diff,
                  fitness=next((p['fitness'] for p in plans if p.get('fitness')), None))


def listing(paths, today):
    """Your time from today, and the events that limit days (travel, holidays, camps, illness, injury) from today."""
    days = {d: v for d, v in your_time.read_checked(paths).items() if d >= str(today)}
    evs, _ = events_mod.read(paths)
    limits = [dict(id=e['id'], name=e['name'], type=e['type'], start=e['start'], end=e.get('end') or e['start'],
                   limits=e.get('limits') or '') for e in evs
              if (e.get('end') or e['start']) >= str(today) and e['type'] not in ('race', 'test')]
    return dict(dates=days, events=limits)
