# 0013 · Each sport is scored with its own thresholds

**Status:** Accepted (2026-12-07)

## Context
The training-load model (TSS → CTL/ATL/TSB, ADR 0004) is sport-neutral, but the way a session became TSS was
built around cycling:
- Only rides could be scored from power. Runs with running power (Garmin, Stryd) and pace fell through to heart
  rate, scored against the cycling LTHR (the Garmin pull read the cycling heart-rate zones).
- There was one FTP and one LTHR. Running FTP, running LTHR, threshold pace and swim CSS had nowhere to live.
- FTP was required, so a runner without a power meter couldn't run an analysis without inventing one.
- Swims were in the catch-all "other" group.

## Decision
- **Thresholds gain sport-specific fields**, each a dated series under ADR 0009's rules (config history > fixed
  config > source snapshots > estimates > back-fill): `run_ftp_w`, `run_lthr`, `run_threshold_pace` (s/km) and
  `swim_css` (s/100 m). Config takes paces as `"m:ss"` or seconds. Only `lthr` and `resting_hr` are required;
  heart rate can score any sport.
- **Scoring is a chain per sport group** (`domain/load.tss_for`, which returns the score and the threshold fields it
  used): source TSS > NP against the sport's own FTP > pace against threshold pace (flat runs; swims with IF³) >
  heart rate (the run LTHR for runs when known) > a flat rate. A cycling FTP never scores a run: running power is
  on a different scale.
- **Pace isn't grade-adjusted** (summaries carry no grade data), so trail runs and runs climbing more than 20 m/km
  use heart rate instead of pace. Grade-adjusted pace waits for streams (ADR 0011).
- **Swimming is its own group** (`swim`), with the same flat rate as before (40/h).
- **The Garmin pull** reads the RUNNING heart-rate zone, the running FTP and the user-settings lactate-threshold
  speed. Garmin stores that speed in tenths of m/s, checked against a live profile: 0.414 is 4.14 m/s, 4:02/km.
  A converted pace outside 2:00–15:00/km is dropped, and the raw value is kept in the snapshot's `vendor` block.
- `tl status` notes runs scored from heart rate with the general LTHR, with the fix.
- Analysis 3.7, Dashboard 1.7.1. With no sport-specific thresholds known, every score is as before.

## Consequences
- Runs are scored on a scale that matches their own thresholds. On a real history with Garmin's running values,
  CTL moved by less than 1.6 on any day since 2025.
- Garmin snapshots ingested before this change carry no running fields. The next pull supplies them, in force from
  the pull date and back-filled before it, as with every snapshot. Dated values in `thresholds.history` are more
  accurate.
- **Outputs per sport (Analysis 3.8, Dashboard 1.8.0).** Volume is reported for every sport group (`<group>_hours`,
  `<group>_km` columns), EF and power curves per sport (an added `sport` column). These are additions, so the run
  format stays 1 and readers fall back for older runs (all cycling, the rest as "other"). The dashboard stacks weekly
  volume by sport, switches EF and power curves between sports, shows threshold tiles for the sports you do, and
  its readiness advice and what-if calculator talk about sessions rather than rides.
- **Plans for any sport (Dashboard 1.9.0).** `plan.json` names its `sport` and its `working` thresholds (any threshold
  field; `working_ftp` stays as shorthand for `{"ftp_w": ...}`), parsed by `domain/thresholds.working` for both the
  plan builder and the dashboard. `sessions.csv` may give each session a `sport`, carried into `plan_schedule.csv`
  (a new last column), for multisport plans. The projection itself is TSS only and was already sport-neutral.
- Running EF is speed per heartbeat on flat road and track runs, so it isn't comparable with cycling EF; each
  series carries its unit.
