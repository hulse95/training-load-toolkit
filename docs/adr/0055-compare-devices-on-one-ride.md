# 0055 · Compare devices on one ride: second by second, from the files

**Status:** Accepted (2026-12-20). Builds on [0051](0051-fit-file-tools.md) and [0054](0054-two-power-meters-on-one-ride.md).

## Context
ADR 0054 compares two power meters from the summaries a source gives each activity (best efforts, work). Checking a
device properly, as DC Rainmaker's analysis tool lets reviewers do, needs the recordings themselves overlaid: where
one meter lags, drops out or reads high only under load, or a wrist's heart rate trails the strap's. The toolkit
keeps no per-second data after ingest, so this works from the FIT files, like the other FIT tools.

## Decision
- `fittools/compare` (pure) reads each file's records into one value a second per channel (power, heart rate,
  cadence, speed, altitude, temperature). Position is never read; a device is named by its model.
- **Alignment:** every file on the first (the reference), by the offset within 5 minutes at which a channel both have
  correlates best, power first, then cadence, speed, heart rate: on 5-second averages, then each second around the
  best. Below r 0.3 nothing counts as a match and the athlete gives the offset (`--align`).
- **Figures:** over the stretch all files cover (or a part asked for), per channel and device the average, maximum and
  gaps; against the reference the difference of the averages over the seconds both have, the median absolute
  second-by-second difference and the correlation; for power NP and best 5 and 20 minutes; per lap of the reference
  the averages of power, heart rate and cadence.
- **Shown:** `tl fit compare` (text or `--json`, without the series); `--report` writes one self-contained HTML page
  beside the first file, never over one; under `tl serve`, *Compare* in *Work on a FIT file* (`POST /api/fit/compare`);
  for an assistant, `compare_fit_files` on files in `fit/`, without the series. The page and the dashboard draw with
  one script (`page/js/fitcompare.js`): a chart per channel with smoothing, drag to zoom, and a table of the part in
  view worked out from the drawn points.
- At most 4 files, and a chart at most 12,000 points a series (a longer ride is drawn at 2 s, 3 s, ...).

## Consequences
- Getting the files is the athlete's step for now (Garmin Connect's *Export Original*). Fetching both originals by
  activity from Garmin is a later change to the connector.
- No map: the toolkit never reads position (ADR 0030), so the map overlay such tools have is left out on purpose.
- The figures don't feed the analysis: a steady difference becomes a calibration only through `tl power calibrate`
  (ADR 0054), on the athlete's yes.
