# 0011 · A derived stream store, built when the first consumer needs it

**Status:** Superseded by [0072](0072-time-in-zones-and-the-sample-store.md) (2026-12-22), which built it with changes. Proposed 2026-12-07.

## Context
The canonical model holds activity summaries and daily rows. Sample streams (time, power, HR, cadence, speed)
are reduced at ingest to NP, average power/HR and the mean-max power curve, then dropped; the extract keeps them
if the source sent them. Metrics that need the samples (time in zone, aerobic decoupling, W′ balance, intervals)
can't be computed from the master.

Today no consumer needs streams, and the main source (the Garmin pull) sends none; Strava exports, FIT/TCX/GPX
files and the Strava API (with streams) do.

## Proposed design
- `master/streams/<source>/<source_id>.json.gz`: one file per activity, the canonical streams (`SCHEMA.md →
  streams`) after the same validation, written by ingest and rebuild from the extract. Derived like the rest of
  the master: deleting it loses nothing; retire/forget (ADR 0008) remove the matching files on rebuild.
- `store/streams.py` owns the folder (reads are by uid, lazily, so analysis memory stays flat). The master's
  activity record gains `has_streams` so analysis knows what exists without listing files.
- Stream-derived metrics live in `domain/metrics.py` (pure) and are computed at analysis time, so improving one
  re-scores all history without re-ingesting, as with TSS.
- Observation ordering (ADR 0007) applies per activity: the streams of the most recently observed record win.
- Size: tens of KB per hour of 1 Hz power+HR once compressed (to be measured), so years of rides could reach hundreds of MB, which is why
  it's opt-in per source (`config.json → streams: ["strava", "file"]`).

## When to build it
With its first consumer (e.g. weekly time in HR/power zones on the dashboard, or decoupling on long rides), and once
a source that sends streams is in use. Building it earlier would add an empty, untested store.
