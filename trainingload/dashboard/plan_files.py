"""A plan folder's sessions as the dashboard and the actions read them."""
import os
import re
from datetime import date, timedelta

from trainingload.platform import files
from trainingload.platform.numbers import to_float as num

DAYS = ('Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun')


def plan_sessions(plan_dir, pj, first_day):
    """{date: [session]} from the plan's sessions.csv, for the fitness chart's day panel: each session's sport, name,
    hours, planned TSS, structure (generated or adapted sessions; a hand-written one has its name only), whether it's a
    key session, and why it's there. A row without a date is dated from plan.json's start, week and day. No file or an
    unreadable row: left out (tl plan reports it). So is a written rest day: there is nothing to do or to tick off."""
    path = os.path.join(plan_dir, 'sessions.csv')
    if not os.path.exists(path):
        return {}
    try:
        start = date.fromisoformat(str(pj.get('start') or first_day))
    except ValueError:
        start = None
    out = {}
    for r in files.read_csv(path):
        try:
            d = r.get('date') or str(start + timedelta(days=(int(r['week']) - 1) * 7 + DAYS.index(r['day'][:3].title())))
        except (KeyError, TypeError, ValueError):
            continue
        if re.match(r'rest\b', (r.get('session') or '').strip(), re.I) and not num(r.get('hours')):
            continue
        out.setdefault(d, []).append(dict(
            sport=r.get('sport') or pj.get('sport') or '', session=r.get('session') or '', hours=num(r.get('hours')),
            planned_tss=num(r.get('planned_tss')), structure=r.get('structure') or '', why=r.get('why') or '',
            key=(r.get('key') or '') in ('1', 'yes', 'true'), slot=int(r.get('slot') or 1) if str(r.get('slot') or '1').isdigit() else 1))
    for v in out.values():
        v.sort(key=lambda x: x['slot'])
    return out
