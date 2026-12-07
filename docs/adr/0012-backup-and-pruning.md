# 0012 · One verified backup of what can't be regenerated; pruning keeps the record

**Status:** Accepted (2026-12-07)

## Context
Raw extracts are the only data the toolkit can't regenerate, and since the inbox removes files after ingest, for
those files the extract is the only copy anywhere. There was no way to take a consistent, checked copy. Separately,
analysis runs (~1 MB each) accumulate, one a day with `tl refresh`, and nothing removed old ones safely.

## Decision
- **`tl data backup <folder>`** writes one zip, under the store lock, of everything rebuild can't regenerate: the
  raw folder's extracts, manifest, connector state and inbox (listed by `store.extracts.backup_members`, since
  the store owns that folder), `config.json` (via `platform.config`, its owner), plans and `LOCAL_NOTES.md`. Runs
  only with `--with-runs`. Never master/, cache/, the dashboard, or personal `00_*/` documents.
- The zip is written to a temporary name, re-read (`testzip`, member count, every extract against its manifest
  hash), then renamed; on any failure nothing is left behind. It's created owner-only (umask, then 0600) and must be
  outside the toolkit folder. `BACKUP.txt` inside it says how to restore: unzip, `verify`, `rebuild`, `analyse`.
- **`tl prune`** lists runs that could go and `--delete` removes them. Kept: the newest N (default 10, at least 1,
  since the dashboard is built from the newest), the newest run of each month by as-of date, any run a plan's
  `plan.json → analysis_run` names, and any run holding files the toolkit didn't write. `runs.delete` refuses
  anything that isn't a run folder directly under the runs folder.
- The plan builder now calls `runs.check()` before reading a run, closing the last unchecked reader (ADR 0009).

## Consequences
- A restore is tested end to end (`tests/test_backup_prune.py`: backup, unzip into an empty root, verify, rebuild,
  same master and connector state).
- Pruned runs can be re-created for any date with `tl analyse --as-of`, though with the code of the day.
- Not adopted: scheduled or incremental backups (the zip of a few years of data is a few MB), and encryption (use an
  encrypted disk or archive tool; the toolkit stays standard-library only).
