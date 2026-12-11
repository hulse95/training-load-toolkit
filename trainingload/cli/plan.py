"""Turn a week-by-week session list into a dated plan with a projected fitness curve.

Usage
  python3 scripts/plan.py "03_Training plan/<YYYY_MM_DD> plan"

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

The projection starts from the CTL/ATL on the run's as-of date and uses the same 42/7-day model as the analysis
(trainingload/domain/load.py),
so it reproduces exactly as long as plan.json pins analysis_run. Sessions whose name contains "test" are
listed as test days on the dashboard.
"""
import argparse

from trainingload.plan import build
from trainingload.platform import paths as paths_mod


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('folder', help='plan folder holding plan.json and sessions.csv')
    rows, s = build.build(paths_mod.default(), ap.parse_args(argv).folder)
    for wk in range(1, rows[-1][0] + 1):
        r = [x for x in rows if x[0] == wk]
        print(f"Wk{wk:>2} {r[0][2]} {r[0][1]:<24} {sum(x[5] for x in r):>5.1f} h {sum(x[6] for x in r):>5} TSS  CTL -> {r[-1][7]}")
    gap = f", after {s['gap_days']} rest day{'s' if s['gap_days'] != 1 else ''} since the run" if s['gap_days'] else ''
    print(f"Start CTL {s['start_ctl']:.1f} (run {s['run']}{gap}); goal {s['goal']}: "
          f"{'reached ' + str(s['goal_date']) if s['goal_date'] else 'not reached in this plan'}")
    print(f"Wrote {s['out']}")


if __name__ == "__main__":
    from trainingload.cli import run
    run(main)
