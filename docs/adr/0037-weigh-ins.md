# 0037 · Weigh-ins are a daily dataset, checked on every pull

**Status:** Accepted (2026-12-15). Follows [0001](0001-immutable-extracts-derived-master.md) (extracts and a derived
master) and [0018](0018-garmin-personal-api.md) (the Garmin Personal API connector).

## Context
Weight reached the toolkit only as one field of the thresholds snapshot: each Garmin pull asked for the last year of
weigh-ins and kept the newest. Every other weigh-in was thrown away, so there was no history to chart, no weight for
the date of an FTP test (for W/kg), and nothing to show whether a change was one heavy morning or a trend. The
browser pull read only the profile's weight, which the Personal API doesn't carry at all.

## Decision
- **`weight` is a fifth daily dataset** (`schema.DAILY`), beside HRV, resting HR and sleep: one row per date and
  source with the day's latest weigh-in (`weight_kg`), its lowest and highest (`min_kg`, `max_kg`) and how many
  there were (`entries`), and the body composition a smart scale reports (`bmi`, `body_fat_pct`, `body_water_pct`,
  `muscle_mass_kg`, `bone_mass_kg`). Masses are kg; Garmin's grams are converted. It is stored, merged and rebuilt
  exactly as the other daily datasets are (`master/weight.csv`, provenance per row, most recently observed wins).
- **Every Garmin pull checks for weigh-ins**, API and browser alike. The window is the daily one
  (`ingestion.service.window → weight_since`): from a week before the newest weigh-in held, so a late edit or a
  weigh-in synced late is picked up; on the first pull, ten years (as for resting HR), in yearly windows of
  `weight-service/weight/range`.
- **The thresholds snapshot takes its weight from the newest weigh-in of the pull**, then the profile's own, then
  (a backfill pull, which fetches no daily data) the one extra call as before.
- Days without a weigh-in have no row. Nothing is interpolated in the master.
- **A weigh-in deleted in Garmin Connect is deleted here too.** A pull that read every weight window without a
  failure says so (`meta.complete: ["weight"]`). The master keeps each such check (`master/checked.json`: dataset,
  source, since, until, when observed), and a row of that source and dataset observed earlier inside a later check,
  but missing from it, is gone: removed when the check is merged, and left out if the older row is merged after (a
  rebuild in any order agrees). An incremental pull re-reads only the last week; `tl pull garmin --full` re-reads all
  ten years after older deletions. Only weight is declared complete for now: a missing night of HRV or sleep is as
  likely a late sync as a deletion.
- **The analysis (3.22) uses it**: `weight.csv` in each run; `metrics.json → weight` with the newest weigh-in, the
  last 28 days' average, and each FTP in force per kg, with today's weight (the newest weigh-in if no more than 90
  days old) and with the weigh-in nearest the date that FTP took effect (within 30 days); a test event's implied
  FTP per kg likewise. The dashboard (1.23.0) has a *Weight* card (each weigh-in and the 28-day average of
  weigh-ins, since they are sparse) and W/kg beside FTP and in the tests table.

## Consequences
- An existing data folder needs no migration: a missing `weight.csv` reads as empty, and the next pull fetches the
  history. The manifest gains `weight_since` and `n_weight` per extract.
- W/kg is only as good as the weigh-ins near the date: one wrong entry shows. Delete it in Garmin Connect and pull
  with `--full`.
- Other sources (Strava's athlete weight, a WHOOP export, a canonical bundle from an agent) can supply `weight` rows
  in the same shape.
