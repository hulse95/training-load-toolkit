# 0038 · An Apple Health export is read as a stream and stored cut down to weigh-ins, resting HR, sleep and workouts

**Status:** Accepted (2026-12-15). Follows [0016](0016-store-only-the-activities-of-an-export.md) (store only what an
export's adapter reads) and [0037](0037-weigh-ins.md) (weigh-ins as a daily dataset). Respects
[0030](0030-garmin-extracts-without-locations.md) (no locations stored).

## Context
Most iPhone users' health data meets in Apple Health: the Apple Watch's workouts, resting HR and sleep, and the
weigh-ins of nearly every smart scale (Withings, Renpho, Eufy, Fitbit, Garmin Connect) and those typed in by hand.
Health has no web API. The Health app's *Export All Health Data* writes one zip: `export.xml` (every record every
app wrote, often hundreds of MB to a few GB, with a document type declaration), `export_cda.xml` (clinical
documents), `workout-routes/*.gpx`, `electrocardiograms/*.csv` and, with health records, `clinical-records/`. Google's
equivalent (Health Connect) keeps data on the phone with no export file, so it is out of reach for now.

## Decision
- **A file adapter, `apple_health_export`** (source `apple_health`), for the zip or the `apple_health_export` folder
  it unzips to, in the inbox or with `tl ingest`.
- **It reads** weigh-ins (`BodyMass`, `BodyFatPercentage`, `BodyMassIndex`) into `weight`, resting HR into `rhr`,
  `SleepAnalysis` segments into `sleep`, and workouts (with their statistics: average and maximum HR, distance,
  energy, cycling or running power; indoor, open-water and time zone metadata; elevation) into activities.
- **It doesn't read HRV.** Health's HRV is SDNN, which reads differently from the overnight RMSSD that the readiness
  rules and the other sources use: mixing them would move the 7-day average for no physiological reason.
- **Several apps write the same thing to Health.** Workouts that overlap by 80% of the shorter are one session; the
  one with the most fields wins (then the longer, then by app name). Resting HR and sleep come, per date, from the
  app that recorded the most dates over all, and other apps only fill dates it lacks. Weigh-ins come from every app,
  with one weigh-in written twice (the same minute, the same weight to 0.1 kg) counted once.
- **Sleep:** segments (core, deep, REM, unspecified, awake) of one app less than 90 minutes apart are one night,
  dated by the morning it ended; core counts as light. Under 3 hours asleep is a nap and is not a night. In-bed time
  isn't read.
- **Streamed, never parsed whole:** expat with handlers, no tree; records nested in a correlation (blood pressure,
  food) are skipped. A document declaring entities is refused (the export declares only element and attribute
  lists). About 30 s and 40 MB of memory per GB of XML.
- **Stored cut down (0016):** `trim()` writes `export.xml` with only the records and workout parts read, and only
  the attributes read: no `Me` element (date of birth, sex, blood type), no device strings, no routes, ECGs,
  clinical documents, steps or heart-rate samples. The same export always trims to the same bytes, so a repeat is
  recognised, zipped or unzipped. A newer export supersedes an older one, as with Strava and WHOOP.
- **Times:** each record's time carries the offset Health wrote it with. A workout with an `HKTimeZone` is placed in
  that zone; uids are `apple_health:<UTC start>`.

## Consequences
- A Garmin, Strava or Zwift workout that also synced to Health is one session across sources too (`combine.dedupe`,
  `source_priority`), as is a weigh-in Garmin Connect wrote to Health (one row per date and source; the preferred
  source wins).
- Dates of records made while travelling can be an hour or more off, when the export's offset isn't the one in force
  then. Workouts with a time zone aren't affected.
- Not read for now: VO2 max, walking and cycling heart-rate samples (no per-second streams), workout routes.
- Tests: `tests/test_apple_health.py`.
