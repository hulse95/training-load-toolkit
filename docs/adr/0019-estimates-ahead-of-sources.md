# 0019 · Threshold estimates you switch on come before the sources' values; a run FTP estimate

**Status:** Accepted (2026-12-07); the run FTP estimate: [0022](0022-run-ftp-critical-power-and-hr-check.md). Amends [0009](0009-dated-thresholds-and-run-format.md) (the order thresholds are taken
in). Uses the power samples of [0018](0018-garmin-personal-api.md).

## Context
ADR 0009 placed estimates from data after source snapshots: once a source had ever given an FTP, an estimate was
never used. Two things changed. The Garmin Personal API (ADR 0018) offers no FTP, so with an API key the sources'
FTP freezes at the last browser pull and grows stale. And a running FTP Garmin set months ago can be far from what
recent runs show, for example after a break from running. Runs scored from NP
against a stale run FTP are understated (or overstated), and so are CTL and ATL.

## Decision
- **Order, per field:** config `history` > a fixed config value > **an estimate, for the fields named in
  `thresholds.estimate`** > source snapshots > back-fill. A field not switched on is never estimated, so nothing
  changes for anyone who hasn't opted in.
- **A run FTP estimate (`run_ftp_w`):** 95% of the best 20-minute power from runs, as for rides, over a longer
  look-back, 150 days (rides: 90), because hard 20-minute run efforts are rarer. `thresholds.estimate_window_days`
  changes either. Weekly entries (Mondays); a week whose window holds no effort has none, so the last estimate stays
  in force rather than falling.
- **Before your first qualifying effort,** the source's value applies, then back-fill as before.
- **Visible both ways:** `metrics.json → thresholds.compared` holds, per field switched on, the estimate (and its
  rule) and the source's value; the dashboard's threshold tile shows the estimate in use with the source's value
  beside it, and `summary.md` lists both.
- **Complete inputs:** Garmin's activity list carries a power curve for only about half of runs with power. The
  Garmin API connector downloads the original FIT file of each activity with power but no curve, keeps only time,
  power and heart-rate samples, and ingest computes the curve (`domain.metrics`), so the estimate sees every effort.

## Consequences
- Switching an estimate on re-scores past sessions with it (`metrics.json → thresholds.scored_with` counts them).
- Rides with Garmin's own TSS keep it (power TSS from Garmin's FTP at the time); the cycling estimate scores the
  rest. Runs have no Garmin TSS, so the run estimate scores every run with power.
- 95% of a 20-minute best is a field rule, not a test: without a hard effort in the window the estimate stays where
  the last one was; a race or test raises it at once. Known values belong in `thresholds.history`, which outranks it.
- Analysis 3.13, Dashboard 1.14.0. Tests: `tests/test_thresholds.py`.
