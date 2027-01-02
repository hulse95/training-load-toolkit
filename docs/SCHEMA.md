# Canonical data schema (bundle schema 2)

The analysis and dashboard never read a vendor's own fields. Every source is converted into this one format, then
ingested with:

```bash
python3 scripts/tl.py ingest <file>                # adapter detected from the file
python3 scripts/tl.py ingest <file> --source garmin
```

You can get data into this format in two ways:

- **An adapter** in `trainingload/sources/` converts a raw export into this format at ingest. The raw file is kept as the immutable extract. Because `rebuild` re-runs the adapter with the options it was ingested with, improving an adapter improves all past data too.
- **A canonical bundle** that already matches this format is ingested as-is. Use this when an agent fetches data through an **MCP connector** for a service with no adapter, or when you write a one-off converter. It needs no code changes.

| Adapter (`--source`) | Input | Source key | Notes |
|---|---|---|---|
| `garmin` | `garmin_bundle_*.json` from `tl pull garmin` (`trainingload/connectors/garmin_pull.js`); stored without activity locations (ADR 0030) | `garmin` | Activities, HRV, resting HR, sleep, weigh-ins, thresholds |
| `garmin_api` | the same bundle layout, written by `tl pull garmin` with a Personal API key (`trainingload/connectors/garmin_api.py`; `meta.source` = `Garmin Connect Personal API`; `streams`: `{"<activity id>": {"time", "watts", "heartrate", "cadence", "velocity_smooth", "distance", "altitude", "temp"}}` from FIT files; stored as `.json.gz`) | `garmin` | Activities (with per-second samples), HRV, resting HR, sleep, weigh-ins, thresholds |
| `garmin_export` | The account-export zip Garmin emails (*Account → Data Management → Export Your Data*), or the folder it unzips to | `garmin` | `*summarizedActivities*.json` (uid `garmin:<id>`, as a pull's), `*sleepData*.json`, and resting HR from `UDSFile*.json`; not the recordings, nor HRV. Its format is undocumented, so it only fills in what a pull hasn't given (`meta.fills_only`). Stored cut down to the fields read: no places or profile (ADR 0105) |
| `trainingpeaks_export` | The *Workout Summary* export from trainingpeaks.com (*Settings → Export Data*), a CSV or a zip of it | `trainingpeaks` | Workouts done, not those planned; the day without a time (`day_only`). TSS only with average power; `Rpe` and `Feeling` as ratings. Stored without comments, descriptions and plans (ADR 0105) |
| `strava` | Strava API JSON (below), e.g. saved from a Strava connector | `strava` | Activities, optional streams, athlete FTP and weight. Stored without GPS (start and end points, map, `latlng` streams) or the athlete's identity (name, city, profile picture), as `tl pull strava` stores its own (ADR 0030) |
| `strava_export` | The account-export zip from strava.com, or the folder it unzips to | `strava` | `activities.csv` plus each activity's FIT/TCX/GPX file. `--option files=no` reads summaries only. Stored cut down to those (ADR 0016) |
| `apple_health_export` | The `export.zip` from the Health app (*Export All Health Data*), or the `apple_health_export` folder it unzips to | `apple_health` | Weigh-ins (body mass, body fat, BMI), resting HR, sleep segments (one night per date) and workouts (uid `apple_health:<UTC start>`; HR, distance, energy, power). Several apps' copies of one workout or weigh-in count once. No HRV (SDNN). Stored cut down to those: no profile, routes, ECGs or clinical records (ADR 0038) |
| `whoop_export` | The data-export zip from the WHOOP app, or the folder it unzips to | `whoop` | `physiological_cycles.csv` (resting HR, HRV, sleep, dated by the morning) and `workouts.csv` (summaries, with distance and climb where it has them; uid `whoop:<UTC start>`). Stored cut down to those two: no journal (ADR 0016) |
| `file` | One `.fit`, `.tcx` or `.gpx` file (optionally `.gz`) | `file`, or `--option source=<name>` | From any device or app |
| (none) | A canonical bundle, `"schema": 2` | `meta.source` | |

Adapter options (`--option key=value`, repeatable) are recorded in the manifest:

- `tz=Europe/London` sets the time zone used for local time when a file holds UTC only (TCX, GPX, Strava's CSV, a FIT file without the device's offset), and for an Apple Health export. The default is `config.json → timezone`, with each trip's `timezone` from `events.csv` on its days (`Europe/London;2026-12-26..2027-01-08=America/New_York`, ADR 0065); without either, this computer's zone (Apple Health: the export's own offset). It can't be changed once a file is stored: the same file is refused as already ingested.
- `files=no` makes `strava_export` read summaries only.
- `source=wahoo` names the source for `file`.

Strava's export and API share activity IDs (`strava:<id>`), so an export followed by API pulls updates the same records. A later pull fills in and updates fields but never removes them: a power curve derived from the export's FIT file survives an API summary that lacks one.

The code that defines the format is `trainingload/domain/schema.py`. If this page and that file ever disagree, the code is right.

## Bundle

```json
{
  "schema": 2,
  "meta": {
    "source": "strava",
    "pulled_at": "2026-12-07T08:00:00",
    "mode": "incremental",
    "since": "2026-11-23",
    "notes": "pulled via the Strava MCP connector"
  },
  "activities": [ ... ],
  "hrv":   [ ... ],
  "rhr":   [ ... ],
  "sleep": [ ... ],
  "weight": [ ... ],
  "thresholds": { ... }
}
```

| Key | Required | Notes |
|---|---|---|
| `schema` | yes | Always `2`. |
| `meta.source` | yes | A short key for where the data came from: `garmin`, `strava`, `oura`, `fit`, … Lowercase letters, digits and `_`, starting with a letter. It becomes the prefix of each activity `uid`. |
| `meta.pulled_at` | recommended | An ISO date-time, e.g. `2026-12-07T08:00:00`. Its date names the extract folder. |
| `meta.activity_days` | optional | `["2026-01-01", "2026-03-31"]`: this bundle holds every session its source has from the first of these days to the last, so older `day_only` sessions of that source it lacks are removed (ADR 0105). |
| `meta.fills_only` | optional | `true`: what this bundle holds only fills in what its source hasn't given otherwise, and never replaces it, whichever came first (a Garmin account export, ADR 0105). |
| `meta.mode` | optional | `full`, `incremental` or absent. A `full` bundle makes ingest list any activities from this source that the master holds but the bundle lacks (they're kept, never deleted). |
| `meta.since` | optional | The first date this pull asked for (`YYYY-MM-DD`). |
| `meta.<dataset>_since`, `meta.complete` | optional | The first date asked for per daily dataset; `complete` lists the datasets read in full from that date to the pull date (e.g. `["weight"]`). A row of this source the master holds in such a window, observed earlier and missing from the bundle, was deleted at the source and is removed (ADR 0037). Leave `complete` out unless every request for the window succeeded. |
| `activities` | yes | Can be an empty list, e.g. for a bundle that holds only sleep data. |
| `hrv`, `rhr`, `sleep`, `weight` | optional | One row per date. |
| `thresholds` | optional | One snapshot, or `null`. |

### What ingest checks

Everything in a bundle is checked before anything is written, and every problem is listed. This matters because
extracts are immutable: a bad value that got into the master would come back on every `rebuild`. Ingest rejects:

- a `meta.source`, `meta.pulled_at`, `meta.mode` or `since` date that doesn't match the table above;
- activities with missing or wrongly typed fields, a non-canonical sport, or times not in `YYYY-MM-DD HH:MM:SS` form;
- activities whose `source` isn't `meta.source`, or with a negative duration, moving time, elapsed time or distance;
- daily rows without a valid `date`, or with non-numeric values in number columns;
- threshold values that aren't numbers, or an `ftp_date` that isn't a date.

## Activity

| Field | Type | Required | Notes |
|---|---|---|---|
| `uid` | string | yes | Exactly `"<source>:<source_id>"`, e.g. `"strava:12345678"`. |
| `source` | string | yes | The same as `meta.source`. |
| `source_id` | string | yes | The source's own activity ID, as a string. For `garmin` and `strava`, use the platform's numeric activity ID: the dashboard links each activity to its page there (`domain/schema.py → ACTIVITY_PAGES`). |
| `start_local` | string | yes | `"YYYY-MM-DD HH:MM:SS"` in the athlete's local time. Training days are counted from this. |
| `start_utc` | string | | `"YYYY-MM-DD HH:MM:SS"` in UTC. |
| `sport` | string | yes | A canonical sport (see below). |
| `sport_raw` | string | | The source's own type name, e.g. `"VirtualRide"`. |
| `name` | string | | |
| `duration_s` | number | yes | Elapsed time in seconds. |
| `moving_s` | number | | Moving time in seconds. TSS uses it when present. |
| `signal_gap_s` | number | | Seconds under way that `moving_s` leaves out because the distance signal was lost (ADR 0043). Added to the moving time, up to `duration_s`. |
| `distance_m` | number | | |
| `elapsed_s` | number | | Start to finish, stops included, when `duration_s` leaves them out (Garmin's timer). Used to tell when two recordings cover the same time. |
| `elev_gain_m` | number | | |
| `avg_hr`, `max_hr` | number | | bpm |
| `hr_close_10min` | number | | bpm: average over the closing 10 minutes of the session's effort (benchmarks): its best 20 minutes of power, or the whole session if it lasts 15–35 minutes; ingest fills it from samples |
| `avg_power_w` | number | | |
| `np_w` | number | | Normalised power. Needed for the aerobic-efficiency (EF) trend. |
| `intensity_factor` | number | | |
| `vendor_tss` | number | | Power-based TSS as the source reports it. Only a bike activity with this value counts as "power TSS". |
| `mean_max_power` | object | | Best average power per duration, keyed by seconds as a string: `{"5": 812, "60": 420, "300": 330, "1200": 285, "3600": 260}`. Drives the power curve. |
| `calories` | number | | |
| `rpe` | number | | The athlete's session RPE, 0–10. Scores the session (method `rpe`) when no `manual_tss` is given: a session added by hand (`tl activities add`), or a source that records perceived effort. |
| `manual_tss` | number | | The athlete's own TSS for the session (method `manual`), ahead of every other method. |
| `day_only` | true | | The source gives the day but no time (a TrainingPeaks CSV). Write `start_local` as noon. It is matched with another source's session by day, sport and length, never by time, and no time is shown (ADR 0105) |
| `race` | true / false | | The source marks this activity as a race (Garmin's event type, Strava's workout type). `false` when it says it isn't, which also takes back an earlier tag; leave it out when the source doesn't say. Past races in `events.csv` prefer these sessions, and tagged sessions not in `events.csv` are suggested for it (ADR 0014). |
| `recorded` | array | | The data types with real samples: any of `hr`, `power`, `cadence`, `speed`, `distance`, `altitude`, `temp`. Leave it out when unknown. A ride with only speed and distance is checked for being a speed sensor's copy of another (ADR 0043). |
| `device` | string | | The model it was recorded on, e.g. `"Edge 530"`. Never a serial number. |
| `power_meter` | string | | The sensor its power came from, as far as the file names it, e.g. `"Stages"` or `"Bluetooth power meter"` (ADR 0056). Never a serial number. |
| `power_meter_id` | string | | Which meter: 4 characters of a hash of its serial number (ADR 0059), never the number. |
| `avg_temp_c`, `max_temp_c` | number | | Temperature at the device in °C, from when it had settled after coming from indoors; none for a recording under 20 minutes (ADR 0103). Computed from FIT, Garmin and Strava samples; the air's, not the body's. |
| `rated_effort`, `rated_feel` | number | | The athlete's own rating at the source: how hard it was, 0 to 10, and how they felt, 1 (very weak) to 5 (very strong). Shown beside the load and never scored, unlike `rpe` (ADR 0092). Convert them first: see Ratings below. |
| `rated_source` | string | | Where they rated it, e.g. `"garmin"` or `"trainingpeaks"` (ADR 0101). Filled in with the source when left out. |
| `streams` | object | | Raw samples. See below. They're reduced to summary fields at ingest; the samples go to the sample store (`raw/master/streams/`, ADR 0072). |

### Ratings (optional)

Platforms store effort and feel on scales of their own, some with feel **the other way round**. The adapters convert them (`domain/ratings.py`); in a bundle you write yourself, do it first. Leave out a rating that wasn't given.

| Platform | `rated_effort` (0 to 10) | `rated_feel` (1 very weak to 5 very strong) |
|---|---|---|
| Garmin (Connect, and FIT session fields 193 and 192) | `value / 10` | `value / 25 + 1` (0 to 100) |
| Strava (*Perceived Exertion*) | as it is | not asked |
| Suunto (`feeling`) | not asked | as it is |
| TrainingPeaks (`Rpe`, `Feeling`) | as it is | `(11 - value) / 2`: 1 is strong, 9 is weak |
| COROS (`sportFeelInfo.feelType`) | `value * 2`: 1 very light to 5 max effort, 0 not rated. **Effort, despite its name** | not found |
| Polar (`user-rpe`) | 1 to 10 in this order: `RPE_NONE`, `EASY`, `LIGHT`, `FAIRLY_BRISK`, `BRISK`, `MODERATE`, `FAIRLY_HARD`, `HARD`, `EXHAUSTING`, `EXTREME` | not found |
| Intervals.icu (`icu_rpe`, `feel`) | as it is | `6 - value`: 1 is strong, 5 is weak |

The toolkit doesn't read the last four. Where their scales come from (December 2026): TrainingPeaks, its partner API's documentation (its *Workout Summary* CSV export has `Rpe` and `Feeling` columns too, taken to be on the same scales); COROS, open-source clients of its website, not COROS itself, and doubling its five steps is our choice; Polar, its API and SDK; Intervals.icu, its developer's posts. Check one session you remember before converting many.

### Streams (optional)

If a source gives you samples rather than summaries (Strava streams, a FIT file), send them, and the toolkit computes the summary fields itself:

```json
"streams": {"time": [0, 1, 2, 4, ...], "watts": [180, 182, null, 190, ...], "heartrate": [120, 121, 121, 122, ...]}
```

- The keys are `time` (seconds from the start; leave it out for 1 Hz samples), `watts` and `heartrate`. All the lists must be the same length, and each sample is a number or `null`.
- Ingest fills `avg_power_w`, `np_w`, `mean_max_power`, `avg_hr`, `max_hr` and `hr_close_10min`, but only those the activity doesn't already have. Gaps of up to 5 s hold the last value; longer gaps count as stopped.
- The extract keeps the samples, so a later improvement to the calculation applies to them after a `rebuild`. The master keeps only the summary fields.
- For rides that have `np_w` but no `vendor_tss`, the analysis calculates power TSS from NP and FTP. Summaries alone are enough for that, but the power curve needs `mean_max_power` or `watts` samples.

Numbers must be JSON numbers, not strings. Leave out any field you don't have; don't send `0` for a missing value.

### Sports

The sport decides the **group**. The group decides which thresholds score the session (RUNBOOK.md → Method), its flat-rate fallback, and which volume bar it counts towards.

| Group | Sports |
|---|---|
| bike | `ride`, `virtual_ride`, `indoor_ride`, `mtb_ride`, `gravel_ride`, `ebike_ride` |
| run | `run`, `trail_run`, `treadmill_run`, `track_run`, `virtual_run` |
| low | `walk`, `hike`, `yoga`, `pilates`, `breathwork`, `horse_riding`, `other` |
| swim | `swim`, `open_water_swim` |
| other | `row`, `strength`, `alpine_ski`, `nordic_ski`, `snowshoe`, `racket`, `elliptical`, `climb`, `unknown` |

- Use `unknown` for a type you can't map, and keep the original name in `sport_raw`. Ingest lists unknown types as a warning.
- The EF trend uses only `ride`, `virtual_ride` and `indoor_ride`, so mountain-bike and gravel noise stays out. `virtual_ride` and `indoor_ride` count as indoor, with their own baseline (ADR 0039).
- To move a sport into a different group for your own analysis, set `"sport_groups": {"strength": "low"}` in `config.json`. Groups: `bike`, `run`, `swim`, `low`, `other`.
- For pace-based scoring, give runs and swims `distance_m` and `moving_s`; for running power, `np_w` from the watch or pod.

Typical Strava mappings: `Ride`→`ride`, `VirtualRide`→`virtual_ride`, `MountainBikeRide`→`mtb_ride`, `GravelRide`→`gravel_ride`, `EBikeRide`→`ebike_ride`, `Run`→`run`, `TrailRun`→`trail_run`, `VirtualRun`→`virtual_run`, `Walk`→`walk`, `Hike`→`hike`, `Swim`→`swim`, `WeightTraining`→`strength`, `Yoga`→`yoga`, `Rowing`→`row`, `AlpineSki`→`alpine_ski`, `NordicSki`→`nordic_ski`. For Strava fields: `weighted_average_watts`→`np_w`, `average_watts`→`avg_power_w`, `moving_time`→`moving_s`, `elapsed_time`→`duration_s`, `total_elevation_gain`→`elev_gain_m`, `start_date_local`→`start_local` (drop the `T` and `Z`).

## Daily datasets

Each row is an object with a `date` (`YYYY-MM-DD`) and any of the columns below. Leave out what the source doesn't
provide. Values are numbers (a numeric string such as `"52"` is accepted) or blank, except the text columns
`status`, `quality`, `bedtime` and `wake_time`. The master keeps one row per date and source, and records which extract
it came from and when it was observed.

### Which value wins

Every record carries when it was observed at its source: the bundle's `meta.pulled_at` (or the ingest time, if
it has none). When two extracts hold the same activity (same `uid`) or the same date and source, the **more
recently observed** value wins each field both hold, and a field only one of them holds is kept. So an old export
ingested after a fresh pull fills gaps but never overwrites newer values, and `rebuild` gives the same master
whatever order the extracts arrived in. Set `pulled_at` to when the data was fetched, not when the file was written,
if those differ. Threshold snapshots are ordered the same way.

| Dataset | Columns |
|---|---|
| `hrv` | `last_night_avg`, `weekly_avg`, `baseline_low`, `baseline_high`, `status` (ms). Only `last_night_avg` is needed: a missing 7-day average and band are computed (RUNBOOK → Method). |
| `rhr` | `resting_hr`, `min_avg_hr`, `max_avg_hr` |
| `sleep` | `sleep_score`, `quality`, `total_min`, `deep_min`, `light_min`, `rem_min`, `awake_min`, `need_min`, `bedtime`, `wake_time`, `avg_hr`, `respiration`, `body_battery_change` |
| `weight` | `weight_kg` (the day's latest weigh-in), `min_kg`, `max_kg`, `entries` (weigh-ins that day), `bmi`, `body_fat_pct`, `body_water_pct`, `muscle_mass_kg`, `bone_mass_kg` (ADR 0037). Days without a weigh-in have no row. |

Sleep rows without `total_min` are ignored by the analysis.

## Thresholds

```json
{"ftp_w": 250, "ftp_date": "2026-01-15", "lthr": 170, "resting_hr": 48, "max_hr": 188, "weight_kg": 70.0,
 "run_ftp_w": 300, "run_ftp_date": "2026-01-10", "run_lthr": 175, "run_threshold_pace": 270, "swim_css": 105}
```

Every field is optional. Values are numbers: `run_threshold_pace` in seconds per km, `swim_css` (critical swim speed) in seconds per 100 m. `ftp_date` and `run_ftp_date` are `YYYY-MM-DD`. `lthr` is the general LTHR (cycling, and any sport without its own); `run_ftp_w` is on the running-power scale of the source's watch or pod. The analysis takes each field separately from the latest snapshot that has it, so you can get FTP from one source and LTHR from another. Values set in `config.json → thresholds` override them all.

## Several sources at once

The master keeps every source's records side by side. The analysis decides which record represents each real session or night, so the choice can be changed in `config.json` without re-ingesting:

- **Activities:** records from different sources are treated as the same session if their time spans overlap by at least 80% of the shorter one and they're in the same sport group, or, when one app calls it a different sport (a hike re-typed as a ride), they also start within 10 minutes of each other. The session is represented by one source, chosen by `source_priority`, then by which record has more data. With one record per source, that record is kept and any fields it lacks are filled from the others, but only from records in the same sport group. If the chosen source holds several records in the group (for example, the watch saved a ride as two files that another source holds as one), all of them are kept and nothing is filled, so no activity is lost or double-counted. A recording that starts before 1990 or lasts over 14 days has a wrong clock and is left out, and one of over three days isn't merged with one under a quarter of its length (ADR 0080). `recent_activities.csv` shows the combination (e.g. `garmin+strava`), and `activities.csv → source_ids` lists the recordings behind each session.
- **Fallback sources** (`fallback_sources`, default `["whoop"]`): their workouts count only where no other source recorded anything at the time. One that overlaps another source's activity by any amount is dropped and fills nothing in; it is still listed against that session. Use it for a source whose data is worse, such as wrist heart rate against a chest strap. `[]` makes every source ordinary.
- **One source, two devices** (ADR 0041, 0054): recordings from one source that overlap by half the shorter are one session. Where both are rides with power, `power_preference` (device names, e.g. `["Edge 840"]`) says whose counts, and `metrics.json → power_meters` compares the two meters. `power_calibration` (`{"Zwift": [{"from": "2026-12-20", "scale": 0.97, "against": "Edge 840"}]}`, written by `tl power calibrate`) multiplies a device's power from a date.
- **Daily data:** each source's row is kept per date. The analysis uses the preferred source's row for each date.

```json
"fallback_sources": ["whoop"]
"source_priority": ["garmin", "strava"]
"source_priority": {"default": ["garmin", "strava"], "hrv": ["oura", "garmin"], "sleep": ["oura", "garmin"]}
```

Sources not listed rank after listed ones. `tl data status` reports how many sessions are recorded by more than one source.

## Activity corrections (`activity_corrections.csv`)

The athlete's corrections to activities (ADR 0036), in the project folder beside `events.csv`. The extracts and the
master keep what the sources said; the analysis applies these on top. Written by `tl activities correct`; editable by
hand.

| Column | What it holds |
|---|---|
| `uid` | The activity's id in the master, e.g. `garmin:123` (`tl activities` lists them) |
| `sport` | A canonical sport (Sports above), or blank for the source's |
| `tss` | A number (the session's TSS, method `manual`), `rpe:<0-10>` (scored over its time, method `rpe`), `ftp` (a ride: from its power and your FTP that day, not the source's score, method `np`; ADR 0077), or blank |
| `race` | `yes`, `no`, or blank |
| `name` | Text, or blank |
| `note`, `at` | Why, and when it was written |
| `timezone` | The zone it was recorded in, e.g. `America/New_York`, or blank: its local start is then worked out from its UTC start |

A uid the data doesn't have is reported by `tl status` and left out. The run's `activities.csv` lists the fields
corrected per session in its `corrected` column (Analysis 3.21).

**Sessions added by hand** are bundles from the source `manual` (`tl activities add`): one activity, uid
`manual:<date>-<HHMM>`, with `sport_raw` `manual` and `rpe` or `manual_tss`. They are stored and rebuilt like any
extract; `tl data forget` (or `tl activities remove`) leaves one out.

## Your time (`availability.csv`)

The days the athlete can't train or has less time for (ADR 0064), in the data folder beside `events.csv`. Every
generated plan reads them over its own `availability.csv` (its usual week); on the same date these win. Written by
`tl availability set` and the Plan page's *Your time*; editable by hand.

| Column | What it holds |
|---|---|
| `date` | `YYYY-MM-DD`, one row a date (a later row wins) |
| `max_h` | The most hours that day, 0-16; `0`: no training |
| `sport` | Blank or `any`, or the one sport group allowed (`bike`, `run`, `swim`, `low`, `other`) |
| `slots` | Blank (up to two sessions) or `1` (one session) |
| `notes` | Why, shown on the calendar |

## Your own calendar (`calendar_choices.csv`, `calendar_events.json`)

What the athlete chose about the events of their own calendar (ADR 0076), one row an event. Written by *My calendar* and
`tl calendar`. `calendar_events.json` is the last read, replaced whole each time; deleting it loses nothing.

| Column | What it holds |
|---|---|
| `key` | The event's own, for good: `cal-` and 12 characters; one date of a repeating event adds `/YYYY-MM-DD`, the date the series gave it |
| `title` | As it was when chosen; blank for an ignored one |
| `choice` | `off`, `limit`, `trip`, `show` or `ignore` |
| `when` | Its times when chosen, `start/end` in UTC (dates for all day), separated by spaces: a later read is compared with these |
| `dates` | The days it marks: `YYYY-MM-DD` or `first..last`, separated by spaces |
| `max_h`, `sport`, `slots` | `limit` only, as in `availability.csv` |
| `event_id` | `trip` only: its row in `events.csv` |
| `calendar` | A short name for the calendar it came from; blank once left as it is and no longer followed |
| `at` | The day it was chosen |

## Data reviews (`data_reviews.csv`)

Data-check findings you've marked as fine (ADR 0044), one row each: `id` (as `tl check` shows it), `note` (why) and `at`
(when). Delete a row, or run `tl check reopen <id>`, to have it raised again.

## Injury history (`injuries.csv`)

Past and recurring injuries (ADR 0087), one row each; they remind and never limit. Written by *Health → Injury history* and
`tl injuries`, and yours to edit.

| Column | Meaning |
|---|---|
| `id` | Its key; leave it blank in a row you add |
| `area`, `side`, `what`, `when` | Where (required), `left`, `right` or `both`, what it was, and roughly when, in your words |
| `status` | `resolved` (the default), `recurring` or `managing` |
| `sets_off` | Kinds of planned session to be reminded before, separated by spaces: `run`, `long_run` (75 minutes or more), `hard_run`, `long_ride` (3 hours or more), `hard_ride`, `strength`, `swim` |
| `helps`, `notes` | What helps, and anything else |

## Alcohol log (`alcohol.csv`)

The days the athlete logged alcohol, or none (ADR 0116), one row each. Written by *Health → Alcohol log* and `tl alcohol`, and yours to
edit. A day without a row is not logged, which is not the same as none. It changes no number.

| Column | Meaning |
|---|---|
| `date` | The day of the drinking (`YYYY-MM-DD`), not the morning after |
| `alcohol` | `yes` or `no` |
| `drinks` | How many, or blank |

## Lab tests (`lab_tests.csv`)

Tests done in a laboratory (ADR 0096), a row per test and sport. Written by *Progress → Lab tests and VO2max* and `tl lab`, and
yours to edit. They change nothing by themselves. Every result is optional, but a row needs one.

| Column | Meaning |
|---|---|
| `id` | Its key; leave it blank in a row you add |
| `date`, `sport` | The day (`YYYY-MM-DD`), and `bike` or `run` (both required) |
| `lab`, `notes` | Who did it, and anything else |
| `vo2max`, `weight_kg`, `max_hr` | In ml/kg/min, kg and bpm |
| `lt1`, `lt1_hr` | The first (aerobic) threshold, LT1 or VT1: watts for cycling, min:sec per km for running; and the heart rate there |
| `lt2`, `lt2_hr` | The second (anaerobic) threshold, LT2 or VT2 |
| `threshold` | The FTP or threshold pace the lab gave, if any |
| `zones`, `zones_hr` | The tops of its zones 1 to 4 or 5, separated by spaces, in watts or paces, and in bpm |

## Dashboard layout (`dashboard_layout.json`)

How you arranged the dashboard's tiles (ADR 0085), written by *Edit layout* under `tl serve`. `tabs`: each page's tiles in
order, or null for the default order; `w`: the widths you chose, in twelfths. Delete the file for the default layout.

## Strava API format (`--source strava`)

Save what the Strava API (or a connector built on it) returns. Don't map it yourself:

```json
{"format": "strava_api", "pulled_at": "2026-12-07T09:00:00Z", "mode": "incremental", "since": "2026-11-23",
 "athlete": {"ftp": 280, "weight": 74.0},
 "activities": [ <SummaryActivity or DetailedActivity objects, as returned> ],
 "streams": {"<activity id>": <the activity's streams response: time, watts, heartrate> }}
```

`athlete` and `streams` are optional, and a bare list of activities also works. The adapter reads only training fields. Maps, coordinates, athlete details and gear are ignored. Power that Strava estimated (`device_watts: false`) is dropped.

## Getting data from an MCP connector (agent recipe)

1. `tl data window --source <key>` shows which dates are already held for that source.
2. Fetch activities from that date onward (plus daily data and thresholds, if the connector provides them) through the connector's tools. For power curves and NP, fetch the `time`, `watts` and `heartrate` streams of new rides too.
3. **If there's an adapter for the service** (Strava: the format above), save the connector's responses in that format. **Otherwise**, map them to a canonical bundle (the fields above). Either way, don't copy people's names, owner IDs, photos or locations into the file: it holds training data only.
4. Save the file into `raw/inbox/`, then run `tl refresh --source inbox --no-open` (or `tl ingest <file> --analyse --no-open` from anywhere else). If ingest rejects a file, it lists every problem and leaves the file in the inbox. Fix it and re-run; nothing is written until it passes.

## Adding an adapter

- **A JSON adapter** defines `KEY`, `detect(raw)`, `validate_raw(raw)` and `to_canonical(raw, options)`. See `trainingload/sources/garmin.py` and `strava_api.py`.
- **A file adapter** (zip, binary or XML) defines `KEY`, `EXTENSIONS` and `read(path, options)`, and optionally `trim(src, dest)` and `TRIM_NOTE` when only part of the input should be stored, `is_export_folder(path)` to accept the unzipped folder, and `claims(path)` when it shares an extension with another adapter (a WHOOP zip vs a Strava zip) (it must give the same bytes for the same input, so repeats are recognised). See `trainingload/sources/strava_export.py` and `activity_files.py`, which has reusable FIT/TCX/GPX parsers.

Register the module in `trainingload/sources/__init__.py`. The canonical validator runs on its output, and streams are reduced afterwards, so an adapter only has to map fields correctly.

An adapter may import only `trainingload.domain` and `trainingload.platform` (`docs/ARCHITECTURE.md`). Add tests in `tests/test_sources.py` that build the input in code, as the FIT, TCX and GPX tests do.

## Adding a connector

An adapter converts a file; a **connector** fetches it. `tl refresh` and `tl pull <key>` run connectors, then ingest what they return through the adapters. Four exist: `inbox` (a drop folder), `strava` (the Strava API, ADR 0017), `garmin` (the Garmin Personal API with a key, ADR 0018, else browser-assisted) and `google-calendar` (events to choose from, which it returns as `Pulled.calendar`: no training data, so nothing is ingested, ADR 0076). A new one is one module in `trainingload/connectors/`, registered in `CONNECTORS` in its `__init__.py`:

```python
KEY = 'strava'            # the source key; settings live in config.json -> connectors.strava
NAME = 'Strava'
KIND = 'api'              # browser | folder | api | mcp (all but browser can run with nobody there)
SUMMARY = 'activities and streams from the Strava API'
CLOUD = False             # True only if a hosted service for other people could use it too (ADR 0048)
TERMS = '...'             # what the service's terms mean for using it; tl sources and tl connect show it

def pull(ctx):            # ctx.window: the since-dates to request; ctx.settings; ctx.host; ctx.paths; ctx.state
    ...                   # fetch, write the raw response to a file (e.g. in a temporary folder)
    return [Pulled(path, adapter='strava')]
```

- **Return files in a format an adapter already reads**, written as the service returned them (e.g. Strava API JSON, above). The extract keeps that raw file, so `rebuild` re-converts it whenever an adapter improves. For a service with no adapter, write a canonical bundle.
- **Remember things between pulls in `ctx.state`** (a dict: a sync cursor, the last id you saw). Update it in place; it is saved to `raw/connectors/<key>.json` only after everything the pull returned was ingested, so a cursor never skips data that didn't land. JSON values only; anything that looks like a credential is refused. Every run is also logged there, and `tl status` reports a failed or partial last run (ADR 0010).
- **Talk to the user only through `ctx.host`:** `say`, `copy`, `open_url` and `wait_for_file`. Connectors never print, so they work the same from the terminal, from tests (a fake host) and from an agent.
- **Never write credentials to disk.** An `api` connector that needs a token (e.g. Strava's OAuth) keeps it in the operating system's keychain through `platform/secrets.py` (`get`, `put`, `delete`; macOS `security`, elsewhere the `keyring` package, and `secrets.use()` puts another store in place), not in `config.json` or the data folders. Set-up that asks for credentials belongs in `tl connect <key>`, which runs only in the person's own terminal: for OAuth the connector provides `connect_url`, `new_state` and `finish_connect` (Strava); for a personal API key, `CONNECT_KEY = True`, `connect_key(key, days)`, `EXPIRY_CHOICES` and `KEY_PAGE` (Garmin). Optional: `disconnect()`, `check()` (for `--check`: which paths answer, field names only) and `attention()` (a `tl status` health item, e.g. a key about to expire).
- **Say whether it's set up:** an optional `ready() -> (bool, what to do)`. `tl refresh` skips a connector that isn't, unless it was asked for by name.
- **An `mcp` connector** calls an MCP server's tools directly (e.g. through the `mcp` Python client) and saves their responses the same way. Until one exists, an agent using an MCP connector can do the same job by saving into the inbox (the recipe above).
- **Raise `ToolkitError`** (usually `DataError`) with a message saying what to do; `tl refresh` reports it and carries on with the other connectors.
- **Tests:** build any input in code and pass a fake host, as `tests/test_tl.py` does for `garmin` and `inbox`. The registry test checks every connector declares the contract.

A connector may import only `trainingload.domain` and `trainingload.platform`; `tools/check_architecture.py` enforces this.
