"""Turn a week-by-week session list into a dated plan with a projected fitness curve.

Usage
  tl plan "plans/<YYYY_MM_DD> plan"

The plan folder holds two files you write (start from examples/plan/):
  plan.json      {"start": "YYYY-MM-DD" (a Monday), "analysis_run": "<run folder>" or null for the latest,
                  "sport": "bike" (or run, swim, ...), "working": {"ftp_w": 250} (any threshold field, e.g.
                  {"run_threshold_pace": "4:15"}; the older "working_ftp": 250 still works), "notes": "..."}
  sessions.csv   week,phase,day,session,hours,planned_tss[,sport]   (day = Mon..Sun; omitted days are rest;
                 sport, a sport group, only for multisport plans)

It writes, next to them:
  plan_schedule.csv   week, phase, date, day, session, hours, planned_tss, projected_ctl, projected_tsb, sport
                      (the dashboard reads this: plan projection, planned TSS, this week's sessions, goal date)
  projected_ctl.png   actual CTL from the analysis run, then the projection, with the goal line
  plan_meta.json      what it was built from: plan_version, run, start/end, gap_days, start CTL/ATL, goal and the
                      date the projection reaches it, and a summary per week (tl plan --json prints the same)

The projection starts from the CTL/ATL on the run's as-of date (days between it and start count as rest) and uses the same 42/7-day model as the analysis
(trainingload/domain/load.py),
so it reproduces exactly as long as plan.json pins analysis_run. Sessions whose name contains "test" are
listed as test days on the dashboard.
"""
import argparse

from trainingload.domain.zones import ZONE_NAMES
from trainingload.plan import build
from trainingload.platform import paths as paths_mod


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('folder', help='plan folder holding plan.json and sessions.csv')
    _rows, s = build.build(paths_mod.default(), ap.parse_args(argv).folder)
    if s['mode'] == 'generate' and not s.get('ended'):   # an ended plan is only projected (ADR 0063)
        return print_targets(s)
    for w in s['weeks']:
        print(f"Wk{w['week']:>2} {w['start']} {w['phase']:<24} {w['hours']:>5.1f} h {w['tss']:>5} TSS  CTL -> {w['ctl_end']}")
    gap = f", after {s['gap_days']} rest day{'s' if s['gap_days'] != 1 else ''} since the run" if s['gap_days'] else ''
    print(f"Start CTL {s['start_ctl']:.1f} (run {s['run']}{gap}); goal {s['goal']}: "
          f"{'reached ' + str(s['goal_date']) if s['goal_date'] else 'not reached in this plan'}")
    print(f"Wrote {s['out']}")


def span(lo, hi, unit):
    """A zone's range: '143-191 W', '<140 W', '301+ W'; pace from slow to fast: '5:10-4:45/km'."""
    if unit == 'pace_s_per_km':
        mm = lambda v: f'{v // 60}:{v % 60:02d}'
        return f'slower than {mm(hi)}/km' if lo is None else f'faster than {mm(lo)}/km' if hi is None else f'{mm(lo)}-{mm(hi)}/km'
    u = ' W' if unit == 'watts' else ' bpm'
    return f'<{hi}{u}' if lo is None else f'{lo}+{u}' if hi is None else f'{lo}-{hi}{u}'


def print_targets(s):
    e, p, sm = s['event'], s['profile'], s['summary']
    print(f"Plan for {e['name']} ({p['discipline']}, {e['start']}; {p['chosen_by']}): {sm['weeks']} weeks from {s['start']}, "
          f"{s['approach']} (CTL ramp at most {sm['ramp_cap']:g}/week, {sm['cadence']} load:recovery)")
    print('Phases: ' + ', '.join(f"{ph['phase']} wk {ph['weeks'][0]}-{ph['weeks'][1]}" for ph in s['phases']))
    by_week = {}
    for x in s['sessions']:
        by_week.setdefault(x['week'], []).append(x)
    print(f"{'Wk':>3} {'starts':<10} {'phase':<10} {'h':>5} {'TSS':>4} {'CTL':>5}  key and long sessions")
    ctl = {w['week']: w['ctl_end'] for w in s['plan_weeks']}
    for w in s['weeks']:
        ss = by_week.get(w['week'], [])
        hours = sum(x['hours'] for x in ss if not x['name'].startswith(('RACE', 'TEST')))
        tss = sum(x['planned_tss'] for x in ss)
        main = [x['name'] for x in ss if x['key'] or x['name'].startswith(('Long', 'Back-to-back', 'Overnight', 'Durability'))]
        print(f"{w['week']:>3} {w['start']:<10} {w['phase'] + (' R' if w['recovery'] else ''):<10} {hours:>5.1f} {tss:>4} "
              f"{ctl.get(w['week'], ''):>5}  {'; '.join(main)}")
    print('(R: recovery week. Hours exclude races. Every session, with its structure: sessions.csv; zone minutes per '
          'week: plan_targets.csv.)')
    for wk in sorted(by_week)[:2]:
        print(f'Week {wk}:')
        for x in by_week[wk]:
            print(f"  {x['date']} {x['sport']:<5} {x['name']}" + (f"\n{'':>19}{x['structure']}" if x['key'] and x['structure'] else ''))
    for sport, zt in s['zones'].items():
        unit = next((u for u in ('watts', 'pace_s_per_km', 'hr') if u in zt['z1']), None)
        if unit:
            print(f"Zones, {sport}: " + ', '.join(f"{k.upper()} {span(*z[unit], unit)}" for k, z in zt.items()))
    for d in s['decisions']:
        wks = f" (weeks {', '.join(map(str, d['weeks']))})" if d['weeks'] else ''
        print(f"{'!' if d['severity'] == 'warn' else '·'} {d['message']}{wks}")
    print(f"Wrote {s['out']}, plan_schedule.csv, plan_targets.csv and plan_decisions.json; pin a session (pinned=1 in "
          'sessions.csv) to keep it when you build again.')


STATUS = {'done': 'done', 'partial': 'part', 'missed': 'MISSED', 'pending': 'today'}


def print_adapt(r):
    """tl plan adapt: this week against the plan, then the proposed changes."""
    w = r['week']
    print(f"Plan {r['folder']}, as of {r['today']}. Readiness: {r['readiness']['verdict']}"
          + (f", form (TSB) {r['tsb']:.0f}" if r['tsb'] is not None else '') + '.')
    print(f"This week (from {w['week_start']}): planned {w['planned_hours']:.1f} h / {w['planned_tss']} TSS; done "
          f"{w['done_hours']:.1f} h / {w['done_tss']} TSS" + (f"; unplanned {w['extra_hours']:.1f} h / {w['extra_tss']} TSS"
                                                            if w['extra_hours'] else '') + '.')
    for x in r['matched']:
        s, a = x['session'], x['activity']
        did = f" <- {a['name'] or a['uid']} {a['hours']:.2f} h" + (f", {a['tss']} TSS" if a['tss'] is not None else '') if a else ''
        print(f"  {s['date']} {STATUS[x['status']]:<6} {s['session']} ({s['hours']:.2f} h, {s['planned_tss']} TSS){did}")
        if x.get('work'):
            k = x['work']
            print(f"{'':20}{ZONE_NAMES[k['zone']]} or harder: {k['done_min']} of {k['planned_min']} min"
                  + (' by heart rate, which lags' if k['basis'] == 'hr' else ''))
    for a in r['extras']:
        print(f"  {a['date']} extra  {a['name'] or a['uid']} ({a['sport']}, {a['hours']:.2f} h"
              + (f", {a['tss']} TSS" if a['tss'] is not None else '') + ')')
    acts = [c for c in r['changes'] if c['action'] in ('drop', 'move', 'replace')]
    print('Proposed changes:' if acts else 'No changes: the plan stands.')
    for c in r['changes']:
        b, a = c['before'], c['after']
        what = {'drop': f"drop {b['session']}",
                'move': f"move {b['session']} to {c['to_date']}",
                'replace': f"{b['session']} -> {a['session'] if a else ''}",
                'missed': f"{b['session']} (missed)"}[c['action']]
        print(f"  {c['date']} {what}. {c['reason']}")
    for w in r['more_running']:
        print(f'  Heads-up: {w}')
    if r['progression']:
        print('Progression levels (1-10): ' + ', '.join(f'{k} {v}' for k, v in sorted(r['progression'].items())))
    if r['applied']:
        print(f"Applied. The previous version is in {r['applied']}.")
    elif acts:
        print(f'Nothing written. To apply: tl plan adapt "{r["folder"]}" --apply')
