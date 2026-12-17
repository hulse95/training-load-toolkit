"""TrainingPeaks-style analysis of the canonical master dataset (any source, see SCHEMA.md), written as one dated, self-contained run.

Usage
  tl analyse                    # as of today
  tl analyse --as-of 2026-12-06 # reproduce a past run (activities after that date are ignored). Dashboard.html, tl status
                                # and the plan stay on the newest day analysed

Output: "02_Fitness analysis/<YYYY_MM_DD> analysis/"  (suffix (2), (3) ... if that date already has a run)
  summary.md          auto-generated headline numbers (narrative commentary goes in a separate .md)
  metrics.json        all headline numbers, machine readable
  daily_load.csv      date, TSS, CTL, ATL, TSB, hours
  weekly_summary.csv  per Monday-week totals
  power_curve.csv     best 5s..60min power per configured window
  charts/*.png
  ef.csv, hrv.csv, rhr.csv, sleep.csv, recent_activities.csv   series used by the dashboard
  dashboard.html      self-contained interactive dashboard for this run (also copied to Dashboard.html in the project folder)
  run_meta.json       provenance: as-of date, master + config + script hashes, extracts included, TSS method
"""
import os

from trainingload.analysis import runs
from trainingload.analysis import charts, compute, report
from trainingload.cli import term
from trainingload.cli.host import open_file
from trainingload.dashboard import build as dashboard
from trainingload.athlete import config, events
from trainingload.platform import clock
from trainingload.ops.queries import run_summary
from trainingload.platform.errors import DataError
from trainingload.store import extracts, master


def run_analysis(p, as_of, label='analysis'):
    """One analysis run: compute, write the run folder and its charts, build the dashboard. Returns (folder, Result)."""
    events.assign_ids(p)   # ids written into events.csv before they're used as keys in the run
    cfg = config.load(p)
    m = master.load(p)
    if not m.activities:
        raise DataError('No data yet. Ingest a source first: python3 scripts/tl.py pull inbox, or tl ingest <file> '
                        '(see RUNBOOK.md).')
    res = compute.analyse(m, cfg, as_of)
    out = report.new_run_folder(p.runs, as_of, label)
    try:
        report.write_data(res, out)
        charts.draw(res, cfg, os.path.join(out, 'charts'))
        report.write_summary(res, cfg, out)
        report.write_provenance(res, cfg, out, dict(
            config_sha256=config.raw_text_sha256(p), master_activities_sha256=master.activities_sha256(p),
            extracts_in_master=[e['id'] for e in extracts.active(extracts.load_manifest(p))],
            back_dated=as_of < clock.today(p)))
        config.snapshot(p, runs.Run(out).path(runs.CONFIG_USED))
        dashboard.build(p, out, current=runs.latest_run(p) == out)
    except BaseException:   # a chart that fails, Ctrl-C: no half-written run is left
        runs.discard(out)
        raise
    return out, res


# ---------------------------------------------------------------- for tl: a run with progress, and its close
def unreflected(p, run):
    """(extracts ingested since this run, extracts it used that have been retired since): its data is out of date if any."""
    used = set(runs.Run(run).meta.get('extracts_in_master') or [])
    now = [e['id'] for e in extracts.active(extracts.load_manifest(p))]
    return [x for x in now if x not in used], sorted(used - set(now))


LEVEL_MARK = {'good': 'ok', 'warning': 'warn', 'serious': 'fail', 'neutral': 'info'}   # readiness level -> mark


def today_facts(s):
    """[(label, value)]: today's numbers, for a footer or a facts block."""
    nr = s.get('next_a_race') or s.get('next_race')
    return [('advice', s['readiness']['advice']),
            ('fitness', f"CTL {s['ctl']} · fatigue (ATL) {s['atl']} · form (TSB) {s['tsb']:+} ({s['form_zone']})"),
            ('goal', f"CTL {s['goal_ctl']} (gap {s['gap_to_goal_ctl']})"),
            ('next race', f"{nr['name']}{' (' + nr['priority'] + ')' if nr.get('priority') else ''}, {nr['date']}, "
                          f"in {nr['days']} days" if nr else None)]


def finish_with_dashboard(p, run, host, open_it):
    """Close with today's numbers and where the dashboard is (opening it if asked). Returns the run summary."""
    s = run_summary(run)
    page = p.dashboard_copy if runs.latest_run(p) == run else runs.Run(run).path('dashboard.html')   # a past day: its own page
    opened = open_it and open_file(page)
    term.reporter_for(host).footer(f"Readiness: {s['readiness']['verdict']}",
                                   level=LEVEL_MARK.get(s['readiness']['level'], 'info'),
                                   facts=today_facts(s) + [('opened' if opened else 'dashboard', page),
                                                           ('run', os.path.basename(run))])
    return dict(s, dashboard=page)


def run_with_progress(p, as_of, host, label='analysis'):
    """One analysis run, with a live line while it works. Returns the run folder."""
    ui = term.reporter_for(host)
    with ui.waiting('analysing'):
        out, _ = run_analysis(p, as_of, label)
    ui.ok(f'Wrote {out}')
    return out
