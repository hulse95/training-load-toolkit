"""Pure: sessions + starting CTL/ATL -> dated schedule rows with projected CTL and TSB."""
import math
from datetime import date, timedelta
from typing import Any

from trainingload.domain import load, schema
from trainingload.platform.errors import DataError

DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']
COLUMNS = ['week', 'phase', 'date', 'day', 'session', 'hours', 'planned_tss', 'projected_ctl', 'projected_tsb',
           'sport']   # sport: the session's sport group (sessions.csv sport, else plan.json sport); blank for rest days


def parse_sessions(records, plan_sport=None, lines=None, start=None):
    """sessions.csv rows -> {(week, day, slot): row}. Omitted days are rest. An optional sport column (a sport group,
    e.g. for a multisport plan) overrides plan.json's sport for that session; an optional slot column (1, 2) allows a
    second session on a day. Other columns (key, template, structure, pinned, why...) are kept.
    lines: each row's line in the file, for messages (default: one after the other). start:
    the plan's first day, to check a date column against week and day."""
    sessions: dict[Any, Any] = {}
    line: dict[Any, Any] = {}
    for n, r in zip(lines or range(2, len(records) + 2), records):   # the header is line 1
        r = dict(r, sport=(r.get('sport') or '').strip() or plan_sport or '')
        if r['sport'] and r['sport'] not in schema.GROUPS:
            raise DataError(f"sessions.csv line {n}: sport must be one of {', '.join(schema.GROUPS)}, got {r['sport']!r}")
        if r.get('day') not in DAYS:
            raise DataError(f"sessions.csv line {n}: day must be one of {DAYS}, got {r.get('day')!r}")
        try:
            week = int(r.get('week') or '')
            slot = int(r.get('slot') or 1)
            hours, tss = float(r.get('hours') or 0), float(r.get('planned_tss') or 0)
        except ValueError:
            raise DataError(f'sessions.csv line {n}: week and slot must be whole numbers, hours and planned_tss numbers')
        if week < 1 or slot < 1:
            raise DataError(f'sessions.csv line {n}: week and slot start at 1')
        if not (math.isfinite(hours) and math.isfinite(tss) and hours >= 0 and tss >= 0):
            raise DataError(f"sessions.csv line {n}: hours and planned_tss can't be negative")
        if start and (r.get('date') or '').strip():   # tl plan adapt goes by the date, the projection by week and day
            on = start + timedelta(days=7 * (week - 1) + DAYS.index(r['day']))
            try:
                same = date.fromisoformat(r['date'].strip()) == on
            except ValueError:
                raise DataError(f"sessions.csv line {n}: date is YYYY-MM-DD, got {r['date']!r}")
            if not same:
                raise DataError(f"sessions.csv line {n}: date {r['date']} isn't {r['day']} of week {week} ({on}): change "
                                'one of them.')
        key = (week, r['day'], slot)
        if key in line:   # a second row for the same slot used to replace the first without a word
            raise DataError(f"sessions.csv line {n}: week {week} {r['day']} already has a session (line {line[key]}). "
                            'Put both in one row, adding up hours and planned_tss, or give the second one slot 2.')
        sessions[key], line[key] = dict(r, slot=slot), n
    if not sessions:
        raise DataError('sessions.csv has no sessions.')
    return sessions


def rest(ctl, atl, days):
    """CTL/ATL after `days` days with no training."""
    for _ in range(max(0, days)):
        ctl, atl, _ = load.step(ctl, atl, 0)
    return ctl, atl


def project(sessions, start, ctl, atl):
    """Returns schedule rows (COLUMNS order), one per day from start (a Monday) to the end of the last week. A day
    with two sessions is one row: names joined with ' + ', hours and TSS added, sport kept if both share it."""
    if start.weekday() != 0:
        raise DataError(f'plan.json start {start} is a {DAYS[start.weekday()]}; use a Monday.')
    weeks = max(k[0] for k in sessions)
    phases = {int(r['week']): r.get('phase') or '' for r in sessions.values()}   # phase is optional
    by_day: dict[Any, Any] = {}
    for (wk, day, _slot), r in sorted(sessions.items(), key=lambda kv: kv[0][2]):
        by_day.setdefault((wk, day), []).append(r)
    rows, d = [], start
    for wk in range(1, weeks + 1):
        for day in DAYS:
            ss = by_day.get((wk, day), [])
            name = ' + '.join(s['session'] for s in ss) or 'Rest'
            hours = sum((float(s['hours'] or 0) for s in ss), 0.0)
            tss = sum((float(s['planned_tss'] or 0) for s in ss), 0.0)
            sports = {s['sport'] for s in ss}
            ctl, atl, tsb = load.step(ctl, atl, tss)
            rows.append([wk, phases.get(wk, ''), d, day, name, round(hours, 2), round(tss), round(ctl, 1), round(tsb, 1),
                         sports.pop() if len(sports) == 1 else ''])
            d += timedelta(days=1)
    return rows


def goal_date(rows, goal_ctl):
    return next((r[2] for r in rows if goal_ctl and r[7] >= goal_ctl), None)


def weeks(rows):
    """Schedule rows -> one summary per week: week, phase, start date, hours, planned TSS, CTL at the week's end."""
    out: list[Any] = []
    for r in rows:
        if not out or out[-1]['week'] != r[0]:
            out.append(dict(week=r[0], phase=r[1], start=str(r[2]), hours=0.0, tss=0, ctl_end=None))
        w = out[-1]
        w['hours'] = round(w['hours'] + r[5], 2); w['tss'] += r[6]; w['ctl_end'] = r[7]
    return out
