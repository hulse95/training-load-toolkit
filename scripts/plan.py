#!/usr/bin/env python3
"""Turn a week-by-week session list into a dated plan with a projected fitness curve.

Usage
  python3 scripts/plan.py "03_Training plan/<YYYY_MM_DD> plan"

The plan folder holds two files you write (start from examples/plan/):
  plan.json      {"start": "YYYY-MM-DD" (a Monday), "analysis_run": "<run folder>" or null for the latest,
                  "working_ftp": 250, "notes": "..."}
  sessions.csv   week,phase,day,session,hours,planned_tss    (day = Mon..Sun; omitted days are rest)

It writes, next to them:
  plan_schedule.csv   week, phase, date, day, session, hours, planned_tss, projected_ctl, projected_tsb
                      (the dashboard reads this: plan projection, planned TSS, this week's sessions, goal date)
  projected_ctl.png   actual CTL from the analysis run, then the projection, with the goal line

The projection starts from the CTL/ATL on the run's as-of date and uses the same 42/7-day model as analyse.py,
so it reproduces exactly as long as plan.json pins analysis_run. Sessions whose name contains "test" are
listed as test days on the dashboard.
"""
import csv, json, os, sys
from datetime import date, datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNS = os.path.join(ROOT, '02_Fitness analysis')
DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']


def latest_run():
    runs = [r for r in os.listdir(RUNS) if os.path.exists(os.path.join(RUNS, r, 'run_meta.json'))]
    if not runs:
        sys.exit('No analysis runs yet: run scripts/analyse.py first.')
    return max(runs, key=lambda r: json.load(open(os.path.join(RUNS, r, 'run_meta.json')))['run_at'])


def main(folder):
    folder = os.path.abspath(folder)
    meta = json.load(open(os.path.join(folder, 'plan.json')))
    start = datetime.strptime(meta['start'], '%Y-%m-%d').date()
    if start.weekday() != 0:
        sys.exit(f"plan.json start {start} is a {DAYS[start.weekday()]}; use a Monday.")
    run = meta.get('analysis_run') or latest_run()
    run_dir = os.path.join(RUNS, run)
    hist = list(csv.DictReader(open(os.path.join(run_dir, 'daily_load.csv'))))
    cfg = json.load(open(os.path.join(run_dir, 'config_used.json')))
    goal = cfg.get('goal', {}).get('ctl')

    sessions = {}
    for r in csv.DictReader(open(os.path.join(folder, 'sessions.csv'))):
        if r['day'] not in DAYS:
            sys.exit(f"sessions.csv: day must be one of {DAYS}, got {r['day']!r}")
        sessions[(int(r['week']), r['day'])] = r
    weeks = max(w for w, _ in sessions)
    phases = {int(r['week']): r['phase'] for r in sessions.values()}

    # start from the last day of history before the plan (normally the run's as-of date)
    prev = [h for h in hist if h['date'] < str(start)]
    ctl, atl = float(prev[-1]['ctl_fitness']), float(prev[-1]['atl_fatigue'])
    rows, proj, d = [], [], start
    for wk in range(1, weeks + 1):
        for day in DAYS:
            s = sessions.get((wk, day))
            name, hours, tss = (s['session'], float(s['hours'] or 0), float(s['planned_tss'] or 0)) if s else ('Rest', 0.0, 0.0)
            tsb = ctl - atl                                  # form = yesterday's CTL - ATL, as in analyse.py
            ctl += (tss - ctl) / 42; atl += (tss - atl) / 7
            rows.append([wk, phases.get(wk, ''), d, day, name, hours, round(tss), round(ctl, 1), round(tsb, 1)])
            proj.append((d, ctl))
            d += timedelta(days=1)

    with open(os.path.join(folder, 'plan_schedule.csv'), 'w', newline='') as f:
        w = csv.writer(f)
        w.writerow(['week', 'phase', 'date', 'day', 'session', 'hours', 'planned_tss', 'projected_ctl', 'projected_tsb'])
        w.writerows(rows)
    for wk in range(1, weeks + 1):
        r = [x for x in rows if x[0] == wk]
        print(f"Wk{wk:>2} {r[0][2]} {r[0][1]:<24} {sum(x[5] for x in r):>5.1f} h {sum(x[6] for x in r):>5} TSS  CTL -> {r[-1][7]}")
    hit = next((x[2] for x in rows if goal and x[7] >= goal), None)
    print(f"Start CTL {float(prev[-1]['ctl_fitness']):.1f} (run {run}); goal {goal}: {'reached ' + str(hit) if hit else 'not reached in this plan'}")

    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    BLUE, ORANGE, INK2 = '#257de0', '#f47230', '#666666'
    lo = str(start - timedelta(days=120))
    H = [(datetime.strptime(h['date'], '%Y-%m-%d').date(), float(h['ctl_fitness'])) for h in hist if lo <= h['date'] < str(start)]
    fig, ax = plt.subplots(figsize=(11, 4))
    for side in ('top', 'right'):
        ax.spines[side].set_visible(False)
    ax.grid(color='#eeeeee')
    ax.plot([h[0] for h in H], [h[1] for h in H], color=BLUE, lw=2, label='Fitness (CTL): actual')
    ax.plot([p[0] for p in proj], [p[1] for p in proj], color=BLUE, lw=2, ls='--', label='Fitness (CTL): planned')
    if goal:
        ax.axhline(goal, color=ORANGE, lw=1.2, ls=':', label=f'Goal CTL {goal}')
    ax.set_title(f"Plan from {start:%d %b %Y}: projected fitness", loc='left', fontweight='bold')
    ax.legend(frameon=False, loc='upper left')
    ax.tick_params(colors=INK2)
    fig.tight_layout(); fig.savefig(os.path.join(folder, 'projected_ctl.png'), dpi=130); plt.close(fig)
    print(f"Wrote {os.path.join(folder, 'plan_schedule.csv')}")


if __name__ == '__main__':
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
