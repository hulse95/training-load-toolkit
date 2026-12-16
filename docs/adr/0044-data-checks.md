# 0044 · Look for data that imported cleanly but can't be right

**Status:** Accepted (2026-12-16).

## Context
Validation at ingest catches malformed data. It can't catch data that is well formed and wrong: a ride counted twice, a
moving time cut short by a sensor, a load built on three times the real FTP. Each of those reached the analysis without
a word, and was found only because the athlete asked. Separately, nothing said when the last backup was made, and
corrections, events and plans exist nowhere else.

## Decision
- Each analysis runs `domain/checks.py` (pure) over its sessions and writes `data_checks.csv`:
  - `speed`: an average nobody holds in that sport;
  - `intensity`: more load than can be held for the time;
  - `fit`: load from power, pace or a moving time that is three times off what heart rate suggests, or more;
  - `overlap`: two counted sessions sharing 10 minutes or more;
  - `guess`: a flat-rate score on a session of 3 hours or more, or in a sport that usually has heart rate or power.
- `history`: past sessions or fitness that differ from the newest analysis **made on an earlier day**, so that analysing
  twice in a day doesn't hide a change. It says whether the toolkit or the settings changed in between. Sessions the
  athlete corrected or added by hand are left out. It is worked out when read, not stored.
- `tl refresh` and `tl status` show open findings; `tl check` lists them. They cover 90 days: `--all` shows the rest.
- `tl check ok <id>` marks a finding as fine, in `data_reviews.csv`, and it isn't raised again. Nothing is corrected
  automatically: a check can't know which of two records is the right one.
- `tl data backup` is recorded in the change log. `tl status` warns without one, or after `backup_warn_days` (30).

## Limits chosen against real faults
Putting each of this month's fixed faults back raised it (duplicates, the moving time, the wrong FTP). With the fixes in,
ten years of history raised only sessions that are odd or a guess.

## Rejected
- **A missing sensor on its own:** a commute without power but with heart rate is scored well enough, and it was most of
  the findings. What matters is a score that became a guess.

## Consequences
- A backup made some other way (Time Machine, a copied folder) isn't seen: `backup_warn_days: 0` turns the warning off.
- Deleting old runs (`tl prune`) can leave nothing to compare the past with.
