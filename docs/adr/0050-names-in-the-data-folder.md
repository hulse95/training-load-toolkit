# 0050 · Plain names in the data folder; the old ones still work

**Status:** Accepted (2026-12-17). Builds on [0048](0048-data-folder-and-connector-use.md).

## Context
The data folder mixed styles: `01_Raw fitness files`, `Dashboard.html`, `LOCAL_NOTES.md`, `events.csv`. The numbers ordered
three folders out of five, and names with spaces need quoting in a terminal.

## Decision
- Lower case, no numbers, no spaces: `raw/`, `analysis/`, `plans/`, `documents/`, `reports/`, `dashboard.html`, `notes.md`.
- Runs and plans inside them keep their dated names (`2026_12_06 plan`), which plans, backups and commands refer to.
- **The old names still work.** `platform/paths.py` uses one where the new name isn't there, so an older folder or backup
  needs nothing done. With both there, the new one is used and `tl status` says the other isn't.
- No new layout version (ADR 0033): what is in the folders hasn't changed, and both names can be read.

## Consequences
- Renaming by hand is enough to switch: `tl` finds either.
- Earlier decision records and the change log keep the names of their time.
