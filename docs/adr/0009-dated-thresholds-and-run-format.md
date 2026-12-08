# 0009 · Thresholds are dated series; the run folder is a versioned contract

**Status:** Accepted (2026-12-07); the order of estimates and source snapshots amended by [0019](0019-estimates-ahead-of-sources.md)

## Context
A design review found two gaps between the store and its readers:
1. **Thresholds were snapshots.** Only FTP had an effective date (`ftp_date`, or `thresholds.ftp_history`). LTHR
   and resting HR were "latest snapshot", so every past heart-rate score used today's LTHR and resting HR. Fixed
   config values and source values combined in a different way for FTP than for the others.
2. **The analysis → dashboard interface was implicit.** The dashboard read run files by name and column; the golden
   test pinned today's output, but nothing declared the format, so an older or partial run folder failed with a
   KeyError deep in the page builder.

## Decision
- `domain/thresholds.py` (pure) builds one `Series` per field (FTP, LTHR, resting HR). For a day, the first of
  these that covers it wins: config `history` (and the older `ftp_history`) > a fixed config value > source
  snapshots (in force from the field's own date, else from when observed) > estimates from data, only when
  `thresholds.estimate` asks > back-fill with the earliest known value.
- Estimates are opt-in because they change past scores: FTP = 95% of the best 20-minute power in the previous 90
  days, resting HR = median daily resting HR over 28 days. There is no LTHR estimate; dated test values are the
  way to fix LTHR history.
- Every scored session records which basis its thresholds came from; `metrics.json → thresholds.scored_with` counts
  them and `thresholds.history` lists the values. The run summary and dashboard say how much rests on back-fill.
- `analysis/runs.py` defines the run format: `RUN_FORMAT` (written to `run_meta.json`), the columns of each file
  (`report.py` writes from the same constants), optional columns, and the `metrics.json` keys readers need.
  `runs.check()` validates a folder; the dashboard calls it first. Additive changes keep the format number; removing
  or renaming anything readers need bumps it. Runs from before the format was versioned count as format 1 if they
  have what format 1 needs.
- Analysis 3.6, Dashboard 1.7.0.

## Consequences
- With the defaults, results only change where dated values exist, so for a single source with one snapshot the
  numbers are unchanged; history gets more accurate as pulls accumulate or as dated test values are added.
- A fixed config value now overrides every day, also for FTP. Previously a dated source FTP won over
  `ftp_override_w` after its date. After a test, the RUNBOOK now says to add a dated `history` entry instead.
- Older run folders open as before; a broken or newer one gets a clear message.
- Tests: `tests/test_thresholds.py`.
