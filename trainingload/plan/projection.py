"""Pure: sessions + starting CTL/ATL -> dated schedule rows with projected CTL and TSB."""
from datetime import timedelta

from trainingload.domain import load, schema
from trainingload.platform.errors import DataError

DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']
COLUMNS = ['week', 'phase', 'date', 'day', 'session', 'hours', 'planned_tss', 'projected_ctl', 'projected_tsb',
           'sport']   # sport: the session's sport group (sessions.csv sport, else plan.json sport); blank for rest days


def parse_sessions(records, plan_sport=None):
    """sessions.csv rows -> {(week, day): row}. Omitted days are rest. An optional sport column (a sport group, e.g.
    for a multisport plan) overrides plan.json's sport for that session."""
    sessions, line = {}, {}
    for n, r in enumerate(records, start=2):   # line numbers as a spreadsheet shows them (header is line 1)
        r = dict(r, sport=(r.get('sport') or '').strip() or plan_sport or '')
        if r['sport'] and r['sport'] not in schema.GROUPS:
            raise DataError(f"sessions.csv line {n}: sport must be one of {', '.join(schema.GROUPS)}, got {r['sport']!r}")
        if r.get('day') not in DAYS:
            raise DataError(f"sessions.csv line {n}: day must be one of {DAYS}, got {r.get('day')!r}")
        try:
            week = int(r.get('week') or '')
            float(r.get('hours') or 0); float(r.get('planned_tss') or 0)
        except ValueError:
            raise DataError(f'sessions.csv line {n}: week must be a whole number, hours and planned_tss numbers')
        if week < 1:
            raise DataError(f'sessions.csv line {n}: week starts at 1')
        if (week, r['day']) in line:   # one row per day: a second one used to replace the first without a word
            raise DataError(f"sessions.csv line {n}: week {week} {r['day']} already has a session (line {line[(week, r['day'])]}). "
                            'One row per day: put both sessions in one row, adding up hours and planned_tss.')
        sessions[(week, r['day'])], line[(week, r['day'])] = r, n
    if not sessions:
        raise DataError('sessions.csv has no sessions.')
    return sessions


def rest(ctl, atl, days):
    """CTL/ATL after `days` days with no training."""
    for _ in range(max(0, days)):
        ctl, atl, _ = load.step(ctl, atl, 0)
    return ctl, atl


def project(sessions, start, ctl, atl):
    """Returns schedule rows (COLUMNS order), one per day from start (a Monday) to the end of the last week."""
    if start.weekday() != 0:
        raise DataError(f'plan.json start {start} is a {DAYS[start.weekday()]}; use a Monday.')
    weeks = max(w for w, _ in sessions)
    phases = {int(r['week']): r.get('phase') or '' for r in sessions.values()}   # phase is optional
    rows, d = [], start
    for wk in range(1, weeks + 1):
        for day in DAYS:
            s = sessions.get((wk, day))
            name, hours, tss = (s['session'], float(s['hours'] or 0), float(s['planned_tss'] or 0)) if s else ('Rest', 0.0, 0.0)
            ctl, atl, tsb = load.step(ctl, atl, tss)
            rows.append([wk, phases.get(wk, ''), d, day, name, hours, round(tss), round(ctl, 1), round(tsb, 1),
                         s['sport'] if s else ''])
            d += timedelta(days=1)
    return rows


def goal_date(rows, goal_ctl):
    return next((r[2] for r in rows if goal_ctl and r[7] >= goal_ctl), None)


def weeks(rows):
    """Schedule rows -> one summary per week: week, phase, start date, hours, planned TSS, CTL at the week's end."""
    out = []
    for r in rows:
        if not out or out[-1]['week'] != r[0]:
            out.append(dict(week=r[0], phase=r[1], start=str(r[2]), hours=0.0, tss=0, ctl_end=None))
        w = out[-1]
        w['hours'] = round(w['hours'] + r[5], 2); w['tss'] += r[6]; w['ctl_end'] = r[7]
    return out
