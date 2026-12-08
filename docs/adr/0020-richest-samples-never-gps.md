# 0020 · Connectors fetch the richest per-second data a service offers, never GPS

**Status:** Accepted (2026-12-07); how many per pull: [0021](0021-api-downloads-in-tranches.md). Amends [0017](0017-strava-api-connector.md) (which streams) and
[0018](0018-garmin-personal-api.md) (which activities get samples).

## Context
The analysis needs only power and heart-rate samples, so the connectors fetched just those, and only where a source
gave no power curve. Later analysis (aerobic decoupling, intervals, cadence and climbing, heat) needs the other
channels, and history can't be fetched again cheaply once a key or subscription lapses. The project's rule is minimal
personal data: no GPS anywhere.

## Decision
- **Every activity, every channel but position.** The Garmin API connector downloads each recorded activity's
  original FIT file once and keeps time, power, heart rate, cadence, speed, distance, altitude and temperature, under
  Strava's stream names (`watts`, `heartrate`, `cadence`, `velocity_smooth`, `distance`, `altitude`, `temp`). The
  Strava connector asks for every stream kind except `latlng` (also `grade_smooth` and `moving`) and drops `latlng`
  if it is sent anyway. The FIT reader (`platform/fit.py`) never reads position fields, so no GPS can leave a file;
  the FIT file itself is never written.
- **Backfill without full pulls:** each Garmin API pull also pages the activity list for older activities still
  without samples and fetches a tranche (ADR 0021), until `state.samples_complete`. Earlier power-only
  downloads (`state.fit_done`, Strava `streams_fetched`) are fetched again with every channel.
- **Stored compressed:** a bundle with samples is written as `.json.gz` (gzip, mtime 0, so a repeat is recognised);
  extracts and `sources.load` accept it. About 20 KB per half-hour activity.
- **The analysis is unchanged:** adapters pass only time, power and heart rate on (`schema.STREAM_KEYS`); the rest
  stays in the extract, where `rebuild` and future analysis can read it.

## Consequences
- A Garmin history of ~3,000 activities is ~3,000 downloads (8 backfill tranches) and roughly 100–150 MB of extracts.
- Altitude is kept (it is not a position, but a profile could hint at where); latitude and longitude never are.
- Not changed: files you ingest yourself (FIT/TCX/GPX) are already stored as received; a Strava export is still
  stored cut down to `activities.csv` (ADR 0016), and the browser Garmin pull fetches no samples.
- Tests: `tests/test_garmin_api.py`, `tests/test_strava_connector.py`.
