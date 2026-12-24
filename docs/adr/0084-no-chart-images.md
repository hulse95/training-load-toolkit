# 0084 · No chart images: the dashboard draws the charts

**Status:** Accepted (2026-12-23). Replaces decision 6 of [0034](0034-steps-run-reader-pending-result-contract.md).

## Context
Each analysis drew up to nine PNG charts with matplotlib, and each plan build one more. They took about half of an
analysis, and everything that needs one waits for it: a refresh, a new threshold, a correction. Nothing read them but the
links in `summary.md`; the dashboard has drawn its own charts, with more in them, since its first version. `run_meta.json` listed
every merge of two sources' recordings: most of its size, read by nothing, and in every run anew.

## Decision
- Runs and plans have no images, and matplotlib is no longer used. `chart_start` in `config.json` did nothing else: it is
  no longer needed, and ignored where it still stands. An old plan image is removed when its plan is next built.
- `run_meta.json` keeps the number of merges. `activities.csv → source_ids` names the recordings behind each session.
- Times are read with `fromisoformat`, and each run's provenance once per process.

## Consequences
- A picture for a report is a screenshot or a print of the dashboard.
- Old runs keep their images and lists. `tl prune` shows which runs could go.
