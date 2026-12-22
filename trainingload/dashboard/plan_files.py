"""A plan folder's sessions as the dashboard and the actions read them."""
import json
import os
import re
from datetime import date, timedelta

from trainingload.domain import zones
from trainingload.platform import files
from trainingload.platform.numbers import to_float as num

DAYS = ('Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun')


def _work(r, sport):
    """[zone, minutes]: the hard part of a planned session (zones.work), or None: an easy one, or without steps."""
    try:
        w = zones.work(zones.zone_minutes(sport, [zones.step_from(x) for x in json.loads(r.get('steps') or '[]')]))
    except (ValueError, TypeError, KeyError, AttributeError):   # tl plan reports a damaged cell
        return None
    return list(w) if w and sport in zones.ANCHOR else None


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
            work=_work(r, r.get('sport') or pj.get('sport') or ''),
            key=(r.get('key') or '') in ('1', 'yes', 'true'), slot=int(r.get('slot') or 1) if str(r.get('slot') or '1').isdigit() else 1))
    for v in out.values():
        v.sort(key=lambda x: x['slot'])
    return out


def archived(plans_root):
    """The archived plans' folder names, newest first, for the Plan page to bring back or delete (ADR 0067)."""
    root = os.path.join(plans_root, 'archive')
    return sorted((n for n in os.listdir(root) if re.match(r'\d{4}_\d{2}_\d{2} ', n)), reverse=True) if os.path.isdir(root) else []


def plan_json(folder):
    """plan.json as a dict, or {} when it is missing or can't be read (tl plan says what is wrong with it)."""
    try:
        pj = files.read_json(os.path.join(folder, 'plan.json')) or {}
    except (ValueError, OSError):
        return {}
    return pj if isinstance(pj, dict) else {}


def usual_week(folder):
    """A generated plan's usual week from its availability.csv: {Mon..Sun: most hours} for the days it limits."""
    path = os.path.join(folder, 'availability.csv')
    out = {}
    for r in files.read_csv(path) if os.path.exists(path) else []:
        d = (r.get('day_or_date') or '').strip()[:3].title()
        if d in DAYS and num(r.get('max_h')) is not None:
            out[d] = num(r.get('max_h'))
    return out


def overview(plans_root, as_of, current, events=()):
    """Every plan folder with a schedule, newest first, for the Plan page (ADR 0061): its name, dates, weeks, phases
    (from its schedule), goal (a generated plan's event, found in events), hours planned and, for a generated plan,
    its settings; until: the day before a later plan takes over, when that is before its end. status: current (the plan in force: current, the newest dated on or before as_of), next (dated
    later: it takes over on its date) or past."""
    if not os.path.isdir(plans_root):
        return []
    by_id = {e.get('id'): e for e in events if e.get('id')}
    out = []
    for name in sorted(os.listdir(plans_root), reverse=True):
        folder = os.path.join(plans_root, name)
        m = re.match(r'(\d{4})_(\d{2})_(\d{2}) (.*)', name)
        sched = os.path.join(folder, 'plan_schedule.csv')
        if not m or not os.path.exists(sched):
            continue
        try:
            on = date(*map(int, m.groups()[:3]))
        except ValueError:
            continue
        rows = files.read_csv(sched)
        if not rows:
            continue
        pj = plan_json(folder)
        phases = []
        for r in rows:
            ph = r.get('phase') or ''
            if not phases or phases[-1]['phase'] != ph:
                phases.append(dict(phase=ph, start=r['date'], end=r['date']))
            phases[-1]['end'] = r['date']
        goal = by_id.get((pj.get('goal') or {}).get('event_id')) if isinstance(pj.get('goal'), dict) else None
        gen = pj.get('mode') == 'generate'
        out.append(dict(
            folder=name, name=pj.get('name') or (m.group(4) if m.group(4).strip().lower() != 'plan' else None), start=rows[0]['date'], end=rows[-1]['date'],
            weeks=int(num(rows[-1].get('week')) or 0), generated=gen,
            status='current' if folder == current else 'next' if on > as_of else 'past',
            hours=round(sum(num(r.get('hours')) or 0 for r in rows), 1), phases=phases,
            goal=dict(id=goal['id'], name=goal['name'], start=goal['start'], type=goal.get('type'),
                      target=goal.get('target') or '') if goal else None,
            settings={k: pj[k] for k in ('approach', 'weekly_hours', 'long_day', 'sports', 'strength', 'max_key_sessions', 'weeks')
                      if k in pj} if gen else None, until=None, ended=pj.get('ended'), replaced_by=pj.get('replaced_by'),
            rebuilt_from=pj.get('rebuilt_from'), week=usual_week(folder) if gen else None))
    for newer, p in zip(out, out[1:]):   # a plan holds its days until a later one takes over (ADR 0062)
        if newer['status'] != 'past' and p['status'] != 'past':
            day = date.fromisoformat(newer['folder'][:10].replace('_', '-')) - timedelta(days=1)
            if str(day) < p['end']:
                p['until'] = str(day)
    return out
