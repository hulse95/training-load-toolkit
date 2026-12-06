"""TrainingPeaks-style analysis of the canonical master dataset (any source, see SCHEMA.md), written as one dated, self-contained run.

Usage
  python3 scripts/analyse.py                    # as of today
  python3 scripts/analyse.py --as-of 2026-12-06 # reproduce a past run (activities after that date are ignored)

Output: "02_Fitness analysis/<YYYY_MM_DD> analysis/"  (suffix _2, _3 ... if that date already has a run)
  summary.md          auto-generated headline numbers (narrative commentary goes in a separate .md)
  metrics.json        all headline numbers, machine readable
  daily_load.csv      date, TSS, CTL, ATL, TSB, hours
  weekly_summary.csv  per Monday-week totals
  power_curve.csv     best 5s..60min power per configured window
  charts/*.png
  ef.csv, hrv.csv, rhr.csv, sleep.csv, recent_activities.csv   series used by the dashboard
  dashboard.html      self-contained interactive dashboard for this run (also copied to fitness/Dashboard.html)
  run_meta.json       provenance: as-of date, master + config + script hashes, extracts included, TSS method
"""
import argparse, json, os
from datetime import date, datetime

from trainingload.analysis import charts, compute, report
from trainingload.dashboard import build as dashboard
from trainingload.platform import config, paths as paths_mod
from trainingload.platform.errors import DataError
from trainingload.store import extracts, master


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--as-of', default=str(date.today()))
    ap.add_argument('--label', default='analysis', help='folder suffix, e.g. "analysis" -> "2026_12_06 analysis"')
    args = ap.parse_args(argv)
    as_of = datetime.strptime(args.as_of, '%Y-%m-%d').date()
    p = paths_mod.default()

    cfg = config.load(p)
    m = master.load(p)
    if not m.activities:
        raise DataError('No data yet. Ingest a source first: python3 scripts/ingest.py ingest <file> (see RUNBOOK.md).')
    res = compute.analyse(m, cfg, as_of)

    out = report.new_run_folder(p.runs, as_of, args.label)
    report.write_data(res, out)
    charts.draw(res, cfg, os.path.join(out, 'charts'))
    report.write_summary(res, cfg, out)
    report.write_provenance(res, cfg, out, dict(
        config_sha256=config.raw_text_sha256(p), master_activities_sha256=master.activities_sha256(p),
        extracts_in_master=[e['id'] for e in extracts.load_manifest(p)['extracts']]))
    config.snapshot(p, os.path.join(out, 'config_used.json'))
    dashboard.build(p, out)
    print(f'Wrote {out}')
    print(json.dumps(dict(now=res.metrics['now'], gap_to_goal_ctl=res.metrics['gap_to_goal_ctl'],
                          hrv=res.metrics['hrv_latest']), default=str))


if __name__ == "__main__":
    from trainingload.cli import run
    run(main)
