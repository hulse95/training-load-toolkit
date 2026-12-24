"""Pure: checks a placed plan against the evidence-graded rules (ADR 0025), clamping where a rule is hard and
flagging the rest. Returns (sessions, decisions); each decision is dict(week, rule, severity, message).

Hard (clamped): a run of at most 110% of the longest run in the 30 days before it (Frandsen 2025); a clinician's
limits (no sport, nothing above a zone, at most N hours a day).
Flagged: hard sessions on consecutive days (practice), weekly hours over weekly_hours.max, a taper that cuts volume
by less than 41% or more than 60% (Bosquet 2007), over 14 days in a row with a session (practice), CTL rising faster than the approach's cap (practice).
"""
from datetime import timedelta
from typing import Any

from trainingload.domain import realism
from trainingload.plan import demand, library, periodise

RUN_SPIKE = periodise.RUN_LONG_SPIKE
RUN_SPIKE_MIN_H = 10 / 60      # over 110% by less than this isn't worth a word
RUN_WEEK_RISE = 1.5            # a week's running against the average of the four before it, and...
RUN_WEEK_FLOOR_H = periodise.STAND_IN_RUN_FLOOR_H   # ...a week of no more than this raises nothing


def run_jumps(sessions, done, today, until):
    """Where the plan's running from today to `until` rises faster than legs get used to it, whoever wrote it: [dict(date,
    week, message)]. A heads-up, never a refusal. done: [(date, hours)] of the runs behind you; earlier planned runs
    count as done for later ones."""
    ran_today = any(d == today for d, _ in done)
    ahead = sorted((s['date'], s['hours']) for s in sessions if s['sport'] == 'run' and s['template'] != 'race'
                   and s['date'] >= today and not (s['date'] == today and ran_today))
    runs = sorted([x for x in done if x[0] <= today] + ahead)
    out, weeks = [], set()
    for d, h in ahead:
        if d > until:
            break
        longest = max((x for day, x in runs if d - timedelta(days=30) <= day < d), default=0)
        if h > longest * RUN_SPIKE and h - longest >= RUN_SPIKE_MIN_H and h > 0.5:
            out.append(dict(date=d, week=None, message=f'{d:%a %d %b}: a run of {library.fmt_h(h * 60)}, when your longest in the 30 days before it is '
                            + (f'{library.fmt_h(longest * 60)}.' if longest else 'none.')))
        monday = d - timedelta(days=d.weekday())
        if monday in weeks:
            continue
        weeks.add(monday)
        total = sum(x for day, x in runs if monday <= day < monday + timedelta(days=7))
        usual = sum(x for day, x in runs if monday - timedelta(days=28) <= day < monday) / 4
        if total > max(RUN_WEEK_FLOOR_H, RUN_WEEK_RISE * usual):
            out.append(dict(date=d, week=monday, message=f'Week of {monday:%d %b}: {total:.1f} h of running, after about {usual:.1f} h a '
                            'week in the four before it.'))
    return out


def check(sessions, targets, state, weekly_hours, events, th):
    decisions = []
    note = lambda wk, rule, sev, msg: decisions.append(dict(week=wk, rule=rule, severity=sev, message=msg))
    sessions = sorted(sessions, key=lambda s: (s['date'], s['slot']))
    out = []
    for s in sessions:
        lim, names = periodise.limits_in(s['date'] - timedelta(days=s['date'].weekday()), events)
        if s['template'] == 'race' or s.get('pinned'):
            out.append(s)
            continue
        if s['sport'] in lim.get('no', ()):
            note(s['week'], 'limit', 'warn', f"{', '.join(names)}: {s['name']} on {s['date']} removed (no {s['sport']}).")
            continue
        top = periodise.top_zone(lim, s['sport'])
        over = [z for z, m in s['zones'].items() if m and demand.ZONES.index(z) > demand.ZONES.index(top)]
        if over:
            s = library.finish(s['sport'], dict(library.easy(s['sport'], s['hours'], 'z1' if top == 'z1' else 'z2', step=1), why=f"{', '.join(names)}: easy only."), th) | \
                dict(date=s['date'], slot=s['slot'], week=s['week'], phase=s['phase'], pinned=0)
            note(s['week'], 'limit', 'warn', f"{', '.join(names)}: a session above {top.upper()} became easy.")
        out.append(s)
    out = _run_spikes(out, state, th, note)
    _hard_days(out, note)
    _weekly_hours(out, weekly_hours, note, {w['week']: w['set']['hours'] for w in targets['weeks']
                                       if (w.get('set') or {}).get('hours') is not None})
    _taper(out, targets, note)
    streaks = realism.no_rest(s['date'] for s in out)
    if streaks:
        note(None, 'no_rest', 'warn', realism.rest_text(streaks) + ' Rest days in the plan\'s settings, or a day off on your calendar, keep one free.')
    return out, decisions


def _run_spikes(sessions, state, th, note):
    """Clamp any run longer than 110% of the longest run in the 30 days before it (history counts at the start)."""
    out: list[Any] = []
    first = sessions[0]['date'] if sessions else None
    for s in sessions:
        if s['sport'] == 'run' and s['template'] != 'race' and not s.get('pinned'):
            window = [p['hours'] for p in out if p['sport'] == 'run' and p['template'] != 'race'
                      and s['date'] - timedelta(days=30) <= p['date'] < s['date']]
            if first and (s['date'] - first).days < 30:
                window.append(state.get('longest_30d', {}).get('run') or 0)
            limit = RUN_SPIKE * max(window or [0])
            if limit and s['hours'] > limit + 0.01:
                h = int(limit * 60) / 60   # whole minutes, rounded down
                if len(s['steps']) == 1:
                    fresh = library.long_session('run', h, step=1) if s['family'] == 'long' else library.easy('run', h, step=1)
                    s = dict(s, **library.finish('run', fresh, th))
                    note(s['week'], 'run_spike', 'info', f"Run on {s['date']} cut to {library.fmt_h(h * 60)}: 110% of the "
                                                         'longest run in the 30 days before it (Frandsen 2025).')
                else:   # a structured run: shorten its first (warm-up / endurance) step
                    lead = s['steps'][0]
                    cut = (s['hours'] - h) * 60
                    if lead[0] != 'repeat' and lead[0] - cut >= 10:
                        steps = [(lead[0] - cut, *lead[1:])] + list(s['steps'][1:])
                        s = dict(s, steps=steps, **{k: v for k, v in library.finish('run', dict(s, steps=steps), th).items()
                                                    if k in ('hours', 'planned_tss', 'zones', 'structure')})
                        note(s['week'], 'run_spike', 'info', f"{s['name']} on {s['date']} shortened to {library.fmt_h(h * 60)}: "
                                                             '110% of the longest run in the 30 days before it.')
                    else:
                        note(s['week'], 'run_spike', 'warn', f"{s['name']} on {s['date']} is over 110% of the longest run "
                                                             'in the 30 days before it.')
        out.append(s)
    return out


def _hard(s):
    return s.get('key') or s['family'] == 'long'


def _hard_days(sessions, note):
    hard: dict[Any, Any] = {}
    for s in sessions:
        if _hard(s):
            hard.setdefault(s['date'], []).append(s)
    for d, ss in sorted(hard.items()):
        prev = hard.get(d - timedelta(days=1))
        if not prev:
            continue
        pair = prev + ss
        if any(s['template'] == 'race' for s in pair) or any(s['template'].endswith('_b2b') for s in pair):
            continue   # a multi-day race, or back-to-back long days by design
        if all(s.get('pinned') or s['template'] == 'race' for s in pair):
            continue
        note(ss[0]['week'], 'hard_days', 'warn', f"Hard sessions on consecutive days: {prev[0]['name']} ({d - timedelta(days=1)}) "
                                                  f"and {ss[0]['name']} ({d}).")


def _weekly_hours(sessions, weekly_hours, note, own):
    """own: {week: the hours the athlete set for it}, its limit in place of the plan's."""
    weeks: dict[Any, Any] = {}
    for s in sessions:
        if s['template'] != 'race':
            weeks[s['week']] = weeks.get(s['week'], 0) + s['hours']
    for wk, h in sorted(weeks.items()):
        cap = float(own.get(wk, weekly_hours['max']))
        if h > cap + 0.25:
            note(wk, 'weekly_hours', 'warn', f'{h:.1f} h planned, over ' + ('the' if wk in own else 'weekly_hours.max') + f' {cap:g}' + (' h you set.' if wk in own else '.'))


def _taper(sessions, targets, note):
    """The taper cuts volume by 41-60% of the peak load week (Bosquet 2007), counting the days before the race."""
    phase = {w['week']: (w['phase'], w['recovery']) for w in targets['weeks']}
    hours: dict[Any, Any] = {}
    for s in sessions:
        if s['template'] == 'race':
            continue
        hours[s['week']] = hours.get(s['week'], 0) + s['hours']
    load = [h for wk, h in hours.items() if phase[wk][0] != 'Taper' and not phase[wk][1]]
    taper = [wk for wk in hours if phase[wk][0] == 'Taper']
    if not load or not taper:
        return
    peak = max(load)
    tapered = [hours[wk] for wk in taper]   # the race week's target already covers only the days before it
    cut = 1 - sum(tapered) / len(tapered) / peak
    if not 0.41 <= cut <= 0.60:
        note(None, 'taper', 'info', f'The taper cuts volume by {cut * 100:.0f}% of the peak week ({peak:.1f} h); the '
                                    'evidence favours 41-60% (Bosquet 2007).')


def ramp(weeks_summary, cap, start_ctl, note_list, race_weeks=()):
    """Flag weeks whose projected CTL (from the placed sessions) rises by more than the cap + 1. Race weeks are
    left out: a race isn't training load the plan chose."""
    prev = start_ctl
    for w in weeks_summary:
        if w['ctl_end'] is not None and w['ctl_end'] - prev > cap + 1 and w['week'] not in race_weeks:
            note_list.append(dict(week=w['week'], rule='ramp_cap', severity='warn',
                                  message=f"CTL rises {w['ctl_end'] - prev:.1f} this week with the sessions as placed, "
                                          f'over the {cap:g}/week cap.'))
        prev = w['ctl_end'] if w['ctl_end'] is not None else prev
