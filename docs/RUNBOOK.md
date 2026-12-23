# Runbook

How to set up the toolkit, refresh your Garmin data, run a dated analysis, and build a training plan. Every run is repeatable and leaves an audit trail. New here? Start with **First-time setup** below.

Personal notes (your own coverage figures, caveats, medical context) belong in `notes.md`, which git ignores.

## Foreword: what data this includes (and doesn't)

This section covers the **Garmin** pipeline. For other sources, see *Other sources* below and `SCHEMA.md`. They can supply any subset of the same datasets, and the dashboard hides what no source provides.

The Garmin pipeline pulls **five datasets** and a profile snapshot from Garmin Connect. Everything else Garmin holds is **not** extracted yet. Each analysis run's `summary.md` opens with the exact coverage dates for that run, and `tl data status` shows what you hold.

### Included

| Dataset | Grain | What's in it | Typical availability |
|---|---|---|---|
| **Activity summaries** | One row per activity | Type, start time, duration, distance, elevation; average/max HR and HR time-in-zone; average/max/normalised power, TSS, IF, power time-in-zone, and the best-power curve (1 s – 5 h); cadence; Garmin Training Effect and training load; per-activity VO2max estimate; temperature; respiration rate (newer devices); Body Battery and stress change during the activity (some activities); calories. Where it happened is left out (ADR 0030). | Your full Garmin history |
| **Overnight HRV** | One row per night | Last-night average HRV, 7-day average, **Garmin's personal baseline band** (balanced low/high) and HRV status | From when your watch started recording HRV. The first pull backfills 1 year. |
| **Daily resting HR** | One row per day | Garmin's daily resting heart rate | The first pull asks for 10 years. Garmin may hold less. |
| **Nightly sleep** | One row per night | Sleep score and quality, time asleep, deep/light/REM/awake minutes, Garmin's sleep need, bedtime and wake time, average sleeping HR, respiration, Body Battery gained overnight | The first pull backfills 2 years (set `SLEEP_SINCE` earlier by hand for more). **Older watches used movement-only sleep tracking:** no REM, most time classed as "deep", and inflated totals, so those nights aren't comparable. Hide them from the dashboard with `config.json → dashboard_sleep_start`; the master keeps them. Sleep scores exist from about 2022. |
| **Weigh-ins** | One row per day with one | The day's latest, lowest and highest weight, BMI, body fat and water, muscle and bone mass where the scale gives them (ADR 0037) | The first pull asks for 10 years |
| **Profile snapshot** | One per extract | FTP (and date set), LTHR, resting HR used for zones, max HR, HR zone floors, weight, VO2max (cycling/running) | Current values at each pull; history builds up from your first pull |

So **yes to baseline HRV**: Garmin's baseline band is captured for every night, and the HRV chart shades it.

### Not included

| Not extracted | Notes |
|---|---|
| **Sleep detail**: minute-by-minute stage timeline, movement, overnight HR/SpO2 samples | Only the nightly summary is pulled. The detail is per-night (`wellness-service/wellness/dailySleepData`), so a backfill would take one call per night. |
| **Body Battery, all-day stress, SpO2, all-day respiration, steps, intensity minutes** | Daily wellness data, not pulled. Only the per-activity Body Battery and stress fields above. |
| **Training Readiness, Training Status, Garmin acute/chronic load, recovery time** | Not pulled. The analysis computes its own CTL/ATL/TSB instead. |
| **Second-by-second activity data (FIT files)**: power/HR streams, laps, GPS tracks | With a Garmin API key, every activity's FIT file is downloaded once and its per-second power, heart rate, cadence, speed, distance, altitude and temperature are kept in the extract (`.json.gz`); laps, the file itself and its GPS track are not (ADR 0020). The analysis uses them for time in zones (ADR 0072) and for power curves where Garmin gives none; aerobic decoupling and interval detection aren't computed yet. The browser pull gets summaries only. |
| **History of FTP, LTHR, weight, VO2max changes before your first pull** | Only current values at pull time. Garmin's own power TSS uses the FTP Garmin had then. Other scores use the thresholds in force on the day where known (each pull adds a dated value), and back-fill the earliest known value before that. Add what you know to `thresholds.history`, or switch on estimates (see *Thresholds over time*). |
| **Planned workouts, calendar, courses, gear/bike mileage, personal records, nutrition/hydration logs** | Not pulled. |
| **Anything outside Garmin**: Strava, Zwift (except rides synced to Garmin), TrainingPeaks, medical data | Only what's in Garmin Connect. Record context such as races, illness, injury or surgery in `events.csv`. |

### Known data-quality caveats

- **Rides with NP but no source TSS** (often virtual rides synced from another app) get NP-based TSS, which uses the FTP in force on the ride's day (back-filled from your earliest known FTP before your first pull, unless you add `thresholds.history` or estimates). Set `"tss_from_np": false` in `config.json` to use HR-based TSS for them instead.
- **Activities without power** get an HR-based TSS estimate, and **activities with neither power nor HR** get a flat rate per hour. `metrics.json → tss_method_counts` shows how many of each you have.
- **Very long single activities** (multi-day ultras) can dominate daily TSS scales. The dashboard caps the axis and clips them.
- **HR source isn't recorded** (chest strap or wrist), so EF comparisons between rides can be skewed by sensor changes.

## Folder layout

The git-ignored items below are in `<repo>/data/`, or in the folder `TRAININGLOAD_ROOT`
names (ADR 0048). Data kept straight in `<repo>`, as before, is still found there, and so is a
`scripts/config.json`. Folders with the names used before (`01_Raw fitness files`, `02_Fitness analysis`,
`03_Training plan`) still work too (ADR 0050).

```
<repo>/                          tracked in git: only the toolkit (see .gitignore)
├── README.md, CHANGELOG.md, LICENSE
├── examples/                   config.example.json and events.example.csv: templates for config.json and events.csv
├── examples/plan/              example plan.json + sessions.csv for tl plan <folder>
├── examples/plan-generate/     example plan.json + availability.csv for a generated plan (sessions are generated)
│
│                               git-ignored: your data and outputs, never committed
├── dashboard.html              ← open this: interactive dashboard for the latest analysis run
├── config.json                 YOUR comparison windows, goal, thresholds
├── notes.md                    your personal notes (coverage, caveats, context)
├── change_log.jsonl            every change written to your plan, events, thresholds and data: when, what, and from where (tl changes)
├── tl-serve-open.html          opens the dashboard's link while tl serve runs (it holds the session's key; removed when it stops)
├── .tl-pending.json            changes proposed and not yet written, for 36 hours (tl changes pending); days in words are kept as dates
├── documents/ (optional)       your own files, in any sub-folders: letters, notes, scans, photos. An assistant can read them if you allow it (6e)
├── fit/ (optional)             FIT files for the FIT tools to work on from an assistant; what they write goes here too (ADR 0051)
├── raw/
│   ├── extracts/<YYYY-MM-DD-HH-MM>_<source>_<method>[_n]/   one folder per pull, read-only, never edited: bundle.json, or source.zip / .fit … for file exports.
│   │                           the time is when the data was pulled (else ingested), local; method: browser, api, export, file or bundle;
│   │                           pulls add _full or _incremental (e.g. 2026-12-07-22-27_garmin_api_incremental). tl data relabel renames older names.
│   ├── manifest.json           register of every extract: hash, counts, coverage, merge result (manifest.prev.json: before its
│   │                           last change; each extract's folder has its own entry too, extract.json,
│   │                           and forgotten.json lists the activities left out)
│   ├── inbox/                  drop files here (exports, FIT/TCX/GPX, JSON); tl refresh ingests and removes them
│   ├── connectors/<key>.json   each connector's state between pulls (e.g. a sync cursor) and a log of its recent runs
│   ├── .lock                   held while a tl command ingests or rebuilds, so two never interleave
│   ├── cache/                  DERIVED: each extract's converted bundle, so rebuild skips slow adapters; safe to delete
│   └── master/                 DERIVED, rebuildable from extracts at any time
│       ├── activities.json     canonical activities (SCHEMA.md), deduped by uid; the most recently observed value wins
│       ├── hrv.csv             one row per night and source
│       ├── rhr.csv             daily resting HR, one row per day and source
│       ├── sleep.csv           nightly sleep summary, one row per night and source
│       ├── weight.csv          weigh-ins: the day's latest, lowest and highest, and body composition, per day and source
│       ├── thresholds.json     FTP / LTHR / resting HR / weight snapshot per extract
│       ├── checked.json        windows a pull read completely (weigh-ins): older rows there it lacks were deleted at the source
│       ├── streams/            second-by-second samples, a file per activity, made by the analysis (ADR 0072); safe to delete
│       └── master_meta.json    master schema version, and the manifest state it was built from
├── analysis/
│   └── <YYYY_MM_DD> analysis/  one self-contained folder per run (see "What a run contains")
├── plans/
│   ├── <YYYY_MM_DD> plan/      plan.json + sessions.csv → plan_schedule.csv + plan_meta.json, pinned to a run
│   │                           (generate mode: plan.json + availability.csv → sessions.csv, plan_targets.csv,
│   │                            plan_decisions.json, then the same schedule, meta and chart)
│   │                           tl plan adapt --apply: progression.json, revisions/<date>_<n>/ (previous files
│   │                            + changes.json); plan_matches.csv you write to correct a match
│   └── archive/                plans put away by tl plan archive, whole; nothing else reads them
├── scripts/
│   └── tl.py                   the one entry point: refresh, status, pull, ingest, analyse, plan, open, data, ...
├── trainingload/               the code, by layer (docs/ARCHITECTURE.md)
│   ├── cli/                    argument parsing and output for each command; tl.py, and host.py (clipboard, browser, waiting)
│   ├── connectors/             fetch data: garmin (Personal API, garmin_api.py; else browser-assisted, garmin_pull.js), strava, inbox
│   ├── ingestion/              ingest, rebuild, window, status, backup, and the health of the stored data
│   ├── analysis/               compute (the numbers) → report (files) + charts (PNG)
│   ├── dashboard/              page builder; page/: index.html, styles.css, phone.css, js/
│   ├── ops/                    every change to your files, proposed then applied, and read-only queries, for any front-end
│   ├── web/, assist/           tl serve and the assistant tools: front-ends on ops
│   ├── plan/                   generated plans, adapting them, projection and plan files
│   ├── sources/                adapters → canonical bundle: garmin, garmin_api, strava_api, strava_export, whoop_export, apple_health, activity_files (FIT/TCX/GPX)
│   ├── store/                  extracts + manifest, the derived master: the only code touching raw/
│   ├── domain/                 schema (SCHEMA.md), load (TSS, CTL/ATL/TSB), metrics (NP, power curve, HRV), combine (dedupe), thresholds, readiness
│   ├── athlete/                your own files: config.json, events, corrections, data reviews
│   └── platform/               paths, errors, file helpers, the clock, the FIT reader
├── tests/                      unit tests (python3 -m unittest discover -s tests -t .)
├── tools/check_architecture.py the layering rules, checked in CI
├── pyproject.toml              the package (pip install -e . gives a tl command) and settings for the static checks, with their versions
└── docs/                       RUNBOOK.md (this file), SCHEMA.md, ARCHITECTURE.md and decision records (adr/)
```

## Principles

1. **Extracts are immutable.** A pull is filed exactly as downloaded, made read-only, and its SHA-256 is recorded in the manifest. Nothing edits it afterwards.
2. **The master is derived.** `tl data rebuild` recreates `master/` from the extracts, re-running each source's adapter. Never hand-edit the master. Fix problems by ingesting a new extract.
3. **Pull only what's new, plus a safety overlap.** Incremental pulls start **14 days before** the latest activity already held, and HRV 7 days before. That catches late syncs and edits to recent activities. Where an earlier pull failed, the next one starts from what is still missing. The merge is idempotent: re-pulled activities show as `unchanged` or `updated`, never as duplicates.
4. **One data model.** Every source is converted to the canonical schema (`SCHEMA.md`) before it touches the master, so the analysis never reads vendor fields. An agent can write a canonical bundle from an MCP connector and ingest it directly; see `SCHEMA.md → Getting data from an MCP connector`.
5. **Validate before writing.** A bundle with a truncated download (count mismatch), duplicate IDs, missing required fields or a wrong schema is rejected and nothing is written. Re-ingesting an identical file is refused (hash match).
6. **Runs are reproducible.** Each analysis run records the as-of date, the analysis version, the hashes of the code, config and master data, and which extracts were included (`run_meta.json`). It also keeps a copy of the config it used. `--as-of` ignores later data, so you can regenerate any past snapshot; `dashboard.html`, `tl status` and the plan stay on the newest day analysed.
7. **Runs never overwrite each other.** A second run on the same date gets `(2)`, `(3)`, … Extracts get `_2`, `_3`, ….
8. **Minimal personal data.** Garmin owner/profile fields are stripped at pull and again at ingest. No GPS position is stored from any connector: the FIT reader never reads it and Strava's `latlng` is dropped (per-second power, HR, cadence, speed and altitude are kept; ADR 0020). No credentials are stored in files: the browser pull uses your existing browser session, and API keys and tokens (Garmin, Strava) live only in the OS keychain.

## First-time setup

1. **Requirements:** Python 3.11+ (3.15 recommended; the oldest version that still gets security fixes is the minimum) with `pip install matplotlib` (optional: the PNG charts), a desktop browser with a developer console (Chrome, Edge, Firefox or Safari), and a Garmin Connect account with a recent watch.
2. **Config:** `mkdir -m 700 data`, then `cp examples/config.example.json data/config.json`, then edit it. Set `baseline_window` (a period you want to compare against), `goal`, `readiness_rules` (start from your Garmin HRV baseline band and normal resting HR), and copy `examples/events.example.csv` to `data/events.csv` for your races and other events.
3. **First pull and analysis:** `python3 scripts/tl.py refresh` (see the routine refresh below). With no master yet, it requests your full history, which can take a few minutes. It then analyses and opens `dashboard.html`.
4. **A plan (optional):** see step 6 of the routine refresh. Without a plan, the dashboard hides the plan projection and plan tiles.

## Routine refresh (about 5 min)

```
tl refresh          # or: python3 scripts/tl.py refresh
```

That's the whole routine. It runs each connector in `config.json → connectors.refresh` (default: the inbox, Strava once connected, then Garmin), ingests what they bring, analyses, and opens the dashboard:

- **Inbox:** every file in `raw/inbox/` is ingested and removed; a file that fails stays there with the reason shown.
- **Garmin, with a personal API key** (`tl connect garmin` once; README → Garmin without the browser): fetched directly, nothing to do. `tl status` warns before the key expires.
- **Garmin, without a key:** `tl` copies the pull script, filled in with the dates to request, to your clipboard and opens Garmin Connect. Paste it into the browser console and press Enter: Cmd-Opt-J / Ctrl-Shift-J in Chrome and Edge, Cmd-Opt-K / Ctrl-Shift-K in Firefox, Cmd-Opt-C in Safari (turn on Settings → Advanced → "Show features for web developers" first). `tl` waits for the download (up to 15 minutes), then ingests it and deletes the download.
- **Analysis** runs if anything new arrived, or if today hasn't been analysed yet. Then it prints the readiness verdict and today's numbers.

If a file in the inbox can't be read it stays there; `--json` lists it under `left_in_place` with the reason. If one connector fails, the others still run and the analysis still happens; `tl` reports the failure at the end. Add `--no-open` to keep it off your screen (no dashboard, browser tab or clipboard; for agents and scripts), `--json` for one machine-readable result, or `--source garmin` to run one connector. `tl status` shows how fresh each source is and suggests a refresh when one is 3+ days old. Its **Health** section lists anything that needs attention, each with the fix: a failed, partial or skipped pull, an incomplete extract, an analysis that doesn't include the latest data (`!`, warnings), and data-quality notes such as activities deleted at the source, flat-rate TSS or back-filled thresholds (`-`, information). `tl status --json → health` has the same list.

You can also ask Claude: *"refresh my training data"*. `CLAUDE.md` tells it the steps: run `tl refresh --no-open --json` (in the background without a Garmin key), run the pull script (`tl pull garmin --print-script`) in your signed-in Garmin tab if one is needed, and report the result.

### The same steps by hand

These are what `tl refresh` does for Garmin, one step at a time (for debugging, or to see what each step does).

1. **Get the pull window**
   ```
   python3 scripts/tl.py data window --source garmin
   ```
   → `{"mode": "incremental", "since": "2026-11-22", "hrv_since": "2026-11-29", "rhr_since": "2026-11-29", "sleep_since": "2026-11-29", "weight_since": "2026-12-03", ...}`
   A dataset that's new to the master gets a backfill window (HRV 1 year, resting HR 10 years, sleep 2 years, weigh-ins 10 years). Weigh-ins are asked for on every pull from a week before the newest one held (ADR 0037). For more history, set that `*_SINCE` date earlier by hand; the merge skips nights you already hold.

2. **Pull from Garmin Connect**
   - Sign in at https://connect.garmin.com in Chrome.
   - Run the pull script in that tab: `tl pull garmin --print-script` prints it with `__SINCE__`, `__HRV_SINCE__`, `__RHR_SINCE__`, `__SLEEP_SINCE__` and `__WEIGHT_SINCE__` filled in (the source is `trainingload/connectors/garmin_pull.js`). Claude does this with Claude in Chrome. Otherwise, paste it into the browser console (see above for each browser's shortcut).
   - It starts in the background and returns at once. Check `window.__garminPull` until `status` is `done`; an incremental pull takes about 10 seconds.
   - It saves **one** file: `~/Downloads/garmin_bundle_<timestamp>.json`. It's one file on purpose, because Chrome blocks a second automatic download.
   - If a step fails, whatever was collected is still saved as `…_PARTIAL.json`. Ingest accepts it with a warning and the manifest marks it `partial`; re-pull to complete.

3. **Ingest**
   ```
   python3 scripts/tl.py ingest ~/Downloads/garmin_bundle_<timestamp>.json
   ```
   This validates the bundle, files it in its own folder in `extracts/`, merges it into the master, appends to `manifest.json`, then deletes the download (add `--keep` to keep it).

4. **Analyse**
   ```
   python3 scripts/tl.py analyse                       # as of today
   python3 scripts/tl.py analyse --as-of 2026-12-20    # or a specific date
   ```
   → `analysis/<YYYY_MM_DD> analysis/`, including `dashboard.html`. It also refreshes `dashboard.html` in the project folder.
   To rebuild only the dashboard (e.g. after editing the template or the plan): `tl open [run folder]` (add `--no-open` to rebuild without opening it).

5. **Commentary (optional).** Add a narrative `.md` to the run folder, e.g. `Fitness assessment.md`, covering what changed since the last run and what it means for the plan. `summary.md` is auto-generated, so don't edit it.

6. **Plan (when needed).** Copy `examples/plan/` (or your latest plan) to `plans/<YYYY_MM_DD> plan/`, dated the day you write it (on or before the analysis run you build it from). In `plan.json`, set `start` (a Monday on or after the run's as-of date; days in between count as rest), `analysis_run` (the run folder, to pin the projection), `sport` (`bike`, `run`, `swim`, ...) and `working`: the thresholds your sessions are written against, e.g. `{"ftp_w": 250}` or `{"run_threshold_pace": "4:15", "run_lthr": 172}` (any threshold field; the older `working_ftp` still works). The dashboard shows them as working estimates next to your sources' values. Write your weeks in `sessions.csv` (`week,phase,day,session,hours,planned_tss`, plus an optional `sport` column for a multisport plan; one row per day, days left out are rest), then run:
   ```
   python3 scripts/tl.py plan "plans/<YYYY_MM_DD> plan"
   ```
   → `plan_schedule.csv`, `projected_ctl.png` and `plan_meta.json` (the run, start CTL/ATL, rest days assumed before the start, goal date and a summary per week, stamped with the plan builder's version; `tl plan <folder> --json` prints the same). The dashboard picks up the newest plan dated on or before the run. Sessions with "test" in the name appear as test days.

   **Generated targets instead (ADR 0024).** Start from `examples/plan-generate/`: `"mode": "generate"`, `goal.event_id` (from `tl events`; null for the first A race after `start`), `weekly_hours` `{min, max}`, `approach` (`conservative` 3 CTL/week with 2:1 load:recovery, `moderate` 4, `balanced` 5, `demanding` 6.5, `aggressive` 8), `sports` (others than the race's are easy cross-training, 10% of the hours each), `run_minimum` (default true: a plan for any race but a run keeps a minimum of short easy runs for bone health, 2 a week in Base, 1 in later phases, none in race week, 20-30 min each, taken out of the main sport's hours; ADR 0031), `long_day`, `max_key_sessions` (default 3, 2 for conservative; a cycling plan's third goes inside the long ride when no other day keeps the spacing; ADR 0066), `weeks` (`{"2027-01-04": {"hours": 7, "easy": true}}`: weeks you set, by their Monday) and `skipped` (what you took out, written by `tl plan skip` and the like), `working` (the thresholds the sessions are written in) and `strength` (default `{"sessions": "auto", "equipment": "dumbbells"}`: strength sessions from `plan/strength.py` for the goal's discipline, 2 a week in adaptation, Base and Build, 1 in Specific and the first taper week, none in the last 9 days, their time taken out of the main sport's hours and never cut by the ramp cap; `sessions` 0-2 sets the count, `equipment` is `bodyweight`, `dumbbells` or `gym`, `false` turns them off; ADR 0035). `availability.csv` (`day_or_date,max_h`, optional `sport` (the one sport allowed that day) and `slots` (1 or 2; default 2, so an easy cross-training session can join another); `0` hours for a day off; a date overrides its weekday) is optional. Give the race a `discipline` and `duration_h` in `events.csv`, and a clinician's `limits` on any illness, injury or medical row. `tl plan` prints the phases, a line per week with its key and long sessions, the first two weeks in full, your zones and every decision (ADR 0025). It writes `sessions.csv` (every session: `slot`, `date`, `structure` in your units, `steps` (the same workout as data, for export: a JSON list of `{"m": minutes, "t": zone or [low, high] fraction of threshold, "l": label}`, a repeat `{"x": times, "s": [steps]}`; ADR 0034; a strength exercise `{"e": "back_squat", "sets": 4, "reps": 5, "pct": 0.82, "rir": 2, "rpe": 8, "rest": 120}`, with `sec` for a hold and `bw` for bodyweight only; ADR 0035), `planned_tss` computed from it, `key`, `template`, `pinned`, `why`), then `plan_schedule.csv`, `plan_meta.json` and `projected_ctl.png` as for a manual plan (the dashboard shows it), plus `plan_targets.csv` and `plan_decisions.json`. To keep a session when you build again, set `pinned` to 1 (or add your own row with `date`, `hours`, `planned_tss` and `pinned` 1); everything else is regenerated. A hand-written `sessions.csv` without a `template` column is never overwritten: `tl plan` stops and says so.

6b. **Change the plan without editing files (ADR 0028).** `tl plan new --hours 6-10` writes `plan.json` for a generated plan in a new folder named for its start (the next Monday, or `--start`) and its `--name`, and builds it: its goal is `--event <id>` (a race or test), or one it adds to `events.csv` when applied (`--goal ftp=320`, `--goal pace=4:05` or `--goal fitness`, with `--end <date>`; ADR 0061), or the next A race, with `--approach`, `--sports`, `--long-day`, `--max-key` and `--working ftp_w=245`. `--weekday-hours 1.5 --weekend-hours 4 [--rest-days mon,fri]` write the plan's `availability.csv` (each day's most) and, without `--hours`, give the hours a week as the days' sum. Under `tl serve` the Plan page's *+ New plan* asks the same step by step and shows the plan before it is made. `tl plan move <day> <to day>`, `tl plan skip <day>` and `tl plan add <day> --sport bike|run|swim|other --session "..." --hours H [--tss N] [--key]` change one session of the plan that holds the day: the plan in force, or from its date one that starts later (ADR 0062; `--slot` when a day has two, `--note` for why, `--plan <folder>` for another plan; an added session goes after the day's others, its load an easy Z2 session's unless `--tss` is given, and only the athlete adds load: `tl plan adapt` never does). `tl plan edit <day> [<day> ...]` with any of `--session`, `--sport`, `--hours`, `--tss`, `--key`/`--not-key` changes those fields of sessions in place, all the days named in one revision (a new name, sport or hours takes out the session's written workout, which was for the old one; load, key and note keep it); with `--exercises back_squat,single_leg_rdl [--stage adapt|max|power|maintain]` add and edit write a strength session of those exercises, prescribed within the day's limits; with `--workout "15m z2, 4x(8m 95-100% / 4m z1), 10m z1"` in place of `--hours`, a session of those steps (ADR 0068): commas between steps, `4x(work / rest)` for repeats, each step a time (`8m`, `90s`, `1h30`) and a zone, a % of FTP or threshold speed, watts (`250W`, rides), a pace (`4:10/km`, runs) or a word (`easy`, `threshold`). Strength maxes: `tl strength set [--from D] back_squat=100 single_leg_rdl=8x20` (kg, or reps x kg to estimate, Epley) writes `config.json → strength.history` (`[{"from": "YYYY-MM-DD", "<exercise>": kg}]`); a generated plan turns % of max into kg with the max in force on the session's day and says when one is over 12 weeks old; like `tl plan adapt --apply` they keep the previous files in `revisions/<date>_<n>/`, pin the changed row and start its `why` with "Changed". `tl plan settings` (no options: show them, with availability) and `tl plan availability <day>=<hours>[:sport][/slots] ...` (`off`, `clear`) change a generated plan's `plan.json` keys and `availability.csv` in a scratch copy, rebuild it there with every row before today pinned (rows the rebuild adds before today are dropped), and preview the sessions and weekly hours/TSS that change from today; `--apply` keeps the current files (now including `plan.json` and `availability.csv`) as a revision and writes the copy's. A setting that changes no session yet is saved too, for later rebuilds. `tl plan week <day>=<hours>[:easy|:normal] ...` (`=easy`, `=normal`, `=clear`) sets single weeks the same way (`plan.json → weeks`), and a skip, a move to another week, or an edit that shortens a session, makes it easier or stops it being the long one is noted in `plan.json → skipped`, so rebuilds don't put it back; adding a session that day, an undo or `tl plan week <day>=clear` lets it back in (ADR 0066). A hand-written plan is refused. Your time (ADR 0064): `tl availability set <date>[..<date>]=off|<hours>[:sport][/1] ... [--note "why"]` (`=clear`: as usual) marks days in `availability.csv` in the data folder, which every generated plan reads over its own weekdays; it previews each generated plan holding a changed date rebuilt from today (a hand-written one gets warnings for its sessions those days), and on apply each plan's revision keeps the dates it holds as they were (`your_time.json`), so `tl plan undo` puts back those days only (a failure part-way puts back the plans already rebuilt). `tl availability` lists the days and the events that limit days from today. Rebuilds for settings, availability and marked days start from the run the plan was generated from (`plan_meta.json → built_on`, kept through moves, skips and edits); `tl plan rebuild` (ADR 0063) builds a generated plan again from the Monday of this week (`plan.json → rebuilt_from`): its targets start from the latest analysis's fitness the day before and its last four weeks' hours and longest session, to the goal's date with the plan's settings; earlier weeks keep their targets and sessions, and its result has `fitness` (CTL today, and on the goal's day before and after). One plan holds each day: `tl plan new --apply` ends the plan running at its start the day before (its later rows leave `sessions.csv`, `plan_schedule.csv` and `plan_targets.csv`; `plan.json` gets `ended` and `replaced_by`; a revision is kept), refuses a plan that starts on a day of the new one unless `--replace` archives it (ADR 0067), and `tl plan undo` refuses a version that runs into a later plan. `tl plan end [--on DATE]` ends a plan by itself (default: the first that runs into a later one, the day before it); an ended plan is not rebuilt. `--keep-mine` builds the new plan around the pinned sessions and set weeks of the plans it takes over from. `tl plan list` lists every plan; `tl plan archive <plan>` moves one to `plans/archive/`, `tl plan restore <plan>` moves it back unless another plan holds some of its days, and `tl plan delete <plan>` deletes an archived one for good (only a backup has it then). A new or rebuilt plan for an FTP or pace has `goal_check`: how likely it is by its day (ADR 0069), a rule of thumb. `tl plan undo [--to <revision>]` copies a kept version back (the latest, or the one named; `--list` lists them with what each change did), after keeping the current files as a new revision whose `changes.json` has `undo_of`, so an undo is undone the same way; later changes go with an older one, and the preview says which. A move warns about a session a trip's or clinician's limits rule out, two key sessions on neighbouring days, a session harder than an event's `cap:` allows, an illness, a day over its `max_h`, or what `availability.csv` says of the day; a past session can't be skipped (it already counts as missed). `tl events add|edit` and `tl thresholds set` change `events.csv` and `config.json` → `thresholds.history` the same way, then run a new analysis. Every one of them shows what it would do first: at a terminal it asks, elsewhere (agents, scripts) `--apply` writes, and `--json` prints the result. Thresholds must be believable (FTP 50-700 W, run FTP 50-800 W, threshold HR 90-230 bpm and well above resting HR, run threshold pace 2:00-12:00/km, CSS 0:45-5:00/100 m), or nothing is written. `tl thresholds set` rewrites `config.json` keeping keys, comments and order (the previous file is kept as `config.json.bak`).
6c. **The dashboard as an app: `tl serve`.** It builds the dashboard from the latest run and serves it at `http://127.0.0.1:8765/?t=<key>` (`--port`, `--no-open`), listening on this computer only, until Ctrl-C or its window is closed. `tl menu` lists the everyday commands to pick from (edit the dashboard, get new data, today's numbers, check the data) and runs any other `tl` command typed there; on a Mac, `tl menu --launcher [folder]` makes *Training dashboard.command* (in the toolkit folder unless you name one) to open it with a double-click; make it again if the toolkit or Python moves. Started while one is running, `tl serve` opens that one's dashboard again. The key is new each time and is in the link `tl serve` opens and prints: without it the page isn't served, so another account on the same computer can't read your dashboard or change anything. The page then has buttons beside what each changes (*+ Add event* on Races & events, *+ Add a session you did* on Activities, *+ Add session*, *Adapt* and *Undo* on the plan calendar, *Rebuild*, *Settings*, *Availability* and *+ New plan* on the Plan card, *Your time* below the calendar, *Record a new one* on a threshold tile, every form on *Tools*, and a notice when an assistant's change waits for your yes), *Edit* on each event, and a ⋯ menu (*Edit*, *Move to another day*, *Skip session*) on every session from today on in the plan calendar's week view and the fitness chart's day panel; drag a session to another day to move it. Each dialog previews the change, then *Apply* writes it through the same operations as the commands above, runs the analysis again (events, thresholds) or rebuilds the dashboard (plan changes), and reloads the page. The server answers only requests addressed to 127.0.0.1 or localhost and needs the token it put in the page on every change, so other websites can't use it; one change runs at a time. The plain `dashboard.html` file has none of these controls.
6d. **From an AI assistant: `tl mcp` (ADR 0029).** Add the server to an MCP client with the settings `tl mcp --print-config` prints (Claude Desktop, Cursor and most clients take `mcpServers`; VS Code `servers`; Claude Code a `claude mcp add` line); the client starts `tl mcp` itself. Its tools: `get_today`, `get_plan`, `get_activities`, `get_fitness`, `get_weeks`, `get_events`, `get_thresholds`, `get_actions` (tests and weigh-ins due), `get_strength` (exercise ids and your maxes), `get_plan_settings` (the plan's settings and availability), `get_your_time` (days you can't train), and for files in `fit/` `list_fit_files`, `get_fit_file` and `compare_fit_files` (summaries; those from the analysis carry its date, `as_of`; at most 400 days a call; never raw samples or GPS), the `propose_*` tools (a preview and a `change_id`; nothing written). You apply a proposal yourself (ADR 0042): *Tools → Waiting for your yes* on the `tl serve` dashboard, or `tl changes apply <id>`; it writes only if a fresh preview matches, then runs the analysis or rebuilds the dashboard. With `assistant.may_apply: true` in `config.json` the assistant also gets `apply_change(change_id)` and can write after asking you; restart its client after changing it. If a change is written but the analysis after it fails, the answer says it is saved (`follow_up_error`), on the dashboard too; run `tl analyse`, don't make the change again. Proposals wait in `.tl-pending.json` in the project folder for 36 hours (ADR 0034): `tl changes pending` lists them with who proposed them, and `tl changes apply <id>` or `tl changes discard <id>` settles one from the terminal, so an assistant's proposal from last night can be approved in the morning. `tl status` mentions any waiting. For a model's API without MCP, `tl tools --format anthropic|openai` prints the definitions and `tl tools call <tool> --args '{"date": "thu", "to_date": "sat"}'` runs one. Logs go to stderr (MCP clients show them in their logs).
6e. **Your own documents in the chat (ADR 0049).** Put letters, notes, scans or photos in `documents/`, in any sub-folders. To let an assistant connected through `tl mcp` list and open them, set `"assistant": {"read_documents": true}` in `config.json`, run `python3 -m pip install pypdf pillow` with the Python that runs `tl` (for PDFs and pictures), and restart the assistant. It then has `list_documents` and `read_document`. What it opens goes to the company that runs it, and the setting covers the whole folder. Reads text, Markdown, CSV and JSON, PDF, and JPEG, PNG, WebP, GIF and TIFF; save Word files and HEIC photos as PDF or JPEG.
7. **Adapt the plan (ADR 0026).** After a refresh (it needs today's analysis), `tl plan adapt` (or `tl plan adapt <folder>`; by default the plan the dashboard shows) matches this week's sessions to your activities (same sport, same day, else a day either side; one under a third of the planned time only if nothing better is there) and lists them as done, partial (under 85% of the planned time or TSS), missed or due today, with any unplanned sessions. It proposes changes, never adding load: a missed key session moves once to the next day this week with a day between hard sessions, replacing an easy one there (never onto an illness day, or one whose limits or `availability.csv` rule it out), or is dropped; missed easy sessions are dropped; unplanned load in the last week of more than 15% of this week's planned TSS, with form (TSB) below -30 or readiness not green eases the next key session (to endurance for form or Recovery first, else as for Train, cap intensity); readiness turns today's key session above sweet spot into sweet spot (a run: tempo) of the same length, leaving tempo and sweet spot as planned (Train, cap intensity), or at most an hour of Z1 (Recovery first); an illness in `events.csv` clears its days and, like more than 7 days without training, starts a 7-day easy return (half the planned time for 3 days, three quarters for 4; after an illness, counted from its last day); `limits` apply day by day to the whole plan ahead, from injury and medical rows and from trips: on a `travel` or `holiday` row with `only:run`, each ride from the first day to the last becomes a run of the same kind, about 60% of the time (easy and key runs at most 1 h, the long run 1.5 h, and in the first week 30 min, 45 min and 1 h 15; one key session a week, the rest easy), and strength sessions stay. A session over a day's `max_h` is shortened, and one with work above a `cap:` becomes easy. In a generated plan a trip limits a whole week only if it covers 4 of its days; adapt handles the rest. `tl plan adapt --apply` writes it: the previous `sessions.csv`, schedule, `plan_meta.json` and `progression.json` go to `revisions/<date>_<n>/` with `changes.json`, changed sessions are pinned with `why` starting "Adapted", and the schedule and dashboard are rebuilt. Running it again changes nothing already adapted, unless a limit says so. If a session was matched to the wrong activity, add a row to `plan_matches.csv` in the plan folder (`date,slot,uid,note`; the uid from `tl` or the activities table, blank if you missed it). `progression.json` holds each key session type's level (1-10), rebuilt from what you did each time.
   A hand-written plan works too, as long as it writes a `plan_schedule.csv` with the same columns plus `projected_ctl` and `projected_tsb`.

## Other sources

Other sources go through the inbox or `tl ingest`, and the analysis combines them (`SCHEMA.md → Several sources at once`). Set `source_priority` in `config.json` once you use more than one source.

| Source | How | Command |
|---|---|---|
| Strava, full history | strava.com → Settings → My Account → *Download or delete your account* → *Request your archive*. Strava emails a zip. | Drop the zip, or the folder it unzips to, into `raw/inbox/` and run `tl refresh --source inbox`; or `tl ingest ~/Downloads/export_<n>.zip` (add `--option files=no` for summaries only) |
| Strava, ongoing (needs a Strava subscription for the API app) | Once, in your own terminal: `tl connect strava` (create a free API app at strava.com/settings/api with callback domain `127.0.0.1`, paste its client ID and secret, approve access). Credentials stay in the keychain. | `tl refresh` (includes Strava once connected), or `tl pull strava` |
| Google Calendar (events to choose from, not training data; not yet tried with a real Google account) | Once, in your own terminal: `tl connect google-calendar`: make a project in Personal mode with a client of the type Desktop app, paste its ID and secret, approve both permissions, pick the calendars. Then every refresh reads them; choose on *Plan → My calendar* or with `tl calendar` (ADR 0076). "API is off": the message has the link that turns it on. `client_user_mismatch`: sign in to Google with the account that made the app. Settings: `connectors.google-calendar.calendars` (IDs; `tl calendar use` sets them) and `days_ahead` (183). |
| Strava, via Claude (Claude's Strava connector needs Strava premium) | Ask Claude: *"pull my new Strava activities with the Strava connector and ingest them"*. It follows `SCHEMA.md → Getting data from an MCP connector` and saves the API JSON as-is. | `tl ingest <file>` |
| Any device's files | Export the FIT (preferred), TCX or GPX file. | `tl ingest ride.fit --option source=wahoo` |
| WHOOP, full history | WHOOP app → App Settings → *Data Export*. WHOOP emails a zip. | As for Strava: the inbox, or `tl ingest ~/Downloads/my_whoop_data_<date>.zip` |
| Apple Health, full history (weigh-ins, resting HR, sleep, workouts) | Health app → profile picture → *Export All Health Data* → `export.zip` | As for Strava: the inbox, or `tl ingest ~/Downloads/export.zip`. Stored cut down (ADR 0038); HRV not read |
| Anything else (Oura, a spreadsheet, another MCP connector) | Write a canonical bundle (`SCHEMA.md`). | `tl ingest bundle.json` |

Only `raw/inbox/` is read: a file put in `raw/` itself is ignored. `tl refresh` runs every connector, so without a Garmin API key it also waits (up to 15 minutes) for a browser pull; `tl refresh --source inbox` takes the inbox alone. Use `tl data status` afterwards. It shows what each source holds and how many sessions more than one source recorded.

Your own files (FIT, TCX, GPX, export zips, JSON) are **kept** after ingest; add `--remove` to delete them. Only Garmin bundle downloads are deleted by default (`--keep` keeps them). Either way, a read-only copy is filed in `extracts/`.

The first ingest of a large Strava export parses every activity file and can take several minutes. Later `rebuild`s reuse the converted result from `cache/`, unless that adapter's code (or code it uses) or its options change; a change to another adapter leaves it cached. Reading an export's files and converting extracts run in worker processes, one per CPU (at most 8); set `TRAININGLOAD_WORKERS=1` to run them serially, e.g. when debugging an adapter (ADR 0023).

**What's stored from a Strava export** (ADR 0016): `activities.csv`, without its description, private-note and gear columns, and the activity files it names. Nothing else from the account (messages, contacts, logins, photos, routes) reaches `extracts/`. The cut-down copy is built the same way every time, so the same export, zipped or unzipped, is recognised as already ingested before anything is read; in the inbox, a repeat is simply removed. An export stored whole by an older toolkit is cut down with `tl data trim <id>` (`tl status` names it), which first checks the trimmed copy gives exactly the same activities. Each export holds your whole history, so after a newer one `tl status` suggests `tl data retire <older id>`.

**What's stored from a Garmin pull** (ADR 0030): the bundle without where each activity happened (start and end coordinates, bounds, place name, map track), which the toolkit never reads; a run from home is a home address. The connectors leave them out, and ingest trims any bundle that still has them. Extracts pulled before v0.10.2 hold them: `tl status` says how many, and `tl data trim --garmin` takes them out of every one. Each trim first checks the trimmed copy converts to exactly the same data (activities, HRV, resting HR, sleep, thresholds, samples), keeps the original's hash in the manifest so the original is still recognised, and puts the original back if interrupted. Backups made before a trim still hold the locations: make a new one and delete the older ones yourself if you want them gone.

## Periodic maintenance

| When | Command | Why |
|---|---|---|
| Monthly | `tl data verify`, then `tl data backup <folder on another disk>` | Re-hashes every extract against the manifest to catch corruption or accidental edits, then keeps a verified copy elsewhere. `tl status` warns when the last is 30 days old (`backup_warn_days`). |
| Every few months | `tl prune`, then `tl prune --delete` if the list looks right | Removes old analysis runs, keeping recent, monthly, plan-pinned and annotated ones. |
| After connecting an API key (Garmin, Strava) | `tl pull <key> --backfill`, then `tl analyse` | Fetches history's per-second samples in tranches, each stored as it arrives; waits out rate limits. It stops by itself if a tranche brings nothing in or the same downloads fail again (`tl status` shows why). Stop with Ctrl-C and run it again to continue. Without it, everyday pulls fetch history a small tranche at a time. `tl status` says while history is still being fetched. |
| Quarterly, or after bulk edits/deletions in Garmin | `tl pull garmin --full`, then `tl data deleted`, then `tl analyse` | Picks up edits older than the 14-day overlap and activities you uploaded late with old dates. Activities the full pull no longer returns (deleted in Garmin) stay in the master until you choose: `tl data deleted` lists them, `tl data forget --deleted` leaves them out (`tl status` mentions them too). |
| After changing the merge logic (`store/master.py`), an adapter or `domain/schema.py`, or when told the master is an old schema | `tl data rebuild` | Regenerates the master from extracts. |
| After changing `config.json` by hand | `tl analyse` | A new run with the new settings; each run keeps a copy of the config it used. |
| Any time | `tl status`, or `tl data status` for every extract | Data freshness per source, today's numbers; or extracts, master coverage per source and latest thresholds. |

### Correcting data

Nothing in `extracts/` is ever edited or deleted. Corrections are recorded in the manifest, survive `rebuild`, and can be undone:

| Problem | Command | Undo |
|---|---|---|
| A bad import (wrong file, a faulty sensor, a test) | `tl data retire <extract> --reason "..."` leaves the whole extract out; earlier values for its activities come back | `tl data restore <extract>` |
| One bad or duplicate activity, or one deleted at the source | `tl data forget <uid> --reason "..."` (uids look like `garmin:12345`; a run's `activities.csv` lists them). If it's a race recorded twice, `tl events link` is usually better: it says which recording the race was, and hides nothing | `tl data unforget <uid>` |
| Everything the latest full pull no longer returned | `tl data forget --deleted` | `tl data unforget <uid>` |

`tl data status` marks retired extracts and counts forgotten activities. A forgotten activity stays out even if a later pull returns it.

### A FIT file that won't upload or ingest

`tl fit validate <file>` (or `python3 scripts/fittools.py validate <file>`) says what is wrong with it, without a data
folder; `tl fit info <file>` what it holds. An **error** is something Garmin Connect or Strava will likely refuse or
read wrong; a **warning** is worth knowing. The common ones:

| Code | Means |
|---|---|
| `truncated`, `partial_message` | the file is cut short (a download or a copy that stopped); everything before is readable |
| `never_closed` | the device stopped before saving (a flat battery, a crash); ingest still reads it |
| `crc`, `header_crc` | a checksum doesn't match: bytes were changed after the device wrote them |
| `time_jump` | the clock jumps forward by more than a day: Strava's "corrupted time data" |
| `no_session`, `no_lap`, `no_activity` | summary messages the device didn't write (often a file cut short) |
| `lap_totals` | the laps don't add up to the session's time or distance |
| `system_time` | times count from when the device was switched on, not by date (some indoor apps) |

Changing a file: `tl fit sport|device|shift|power|spikes|strip|elevation|trim|cut|laps|join|merge|fill-gaps|repair
<file> ... [--apply]` (README → Your FIT files); two devices on one ride: `tl fit compare <file> --with <file> [--report]` (ADR 0055); another format: `tl fit convert <file> --format tcx|gpx|csv
[--apply]`, which refuses a file with errors (repair it first) and GPX of one with no track. The same tools are on
the `tl serve` dashboard (*Tools → Work on a FIT file*): the browser sends the file to `tl serve` only, and *Save*
downloads the result; nothing is written there, so `tl ingest` it from the Downloads folder. An assistant connected
through `tl mcp` works on files in `fit/` in the data folder (`list_fit_files`, `get_fit_file`, `propose_fit_edit`,
`propose_fit_convert`): approved, the new file goes beside the original there; a file changed since the preview is
not written (a new preview comes back instead). Each previews first; `--apply` writes `<name>.<tool>.fit` beside the file and never over it, and refuses
an output inside the data folder's `raw/`. An edit that would leave the file with an error the original hadn't is
refused before anything is written. To bring the result into the toolkit, `tl ingest <new file>`; if it stands in
for an activity already there, `tl data forget <uid>` the old one (ask first). For the errors above,
`tl fit repair` fixes `time_jump`, `no_session`, `truncated`, `crc`, `never_closed` and `partial_message` (what was
cut off stays lost); `lap_totals` is fixed by `tl fit laps` (laps again) and `no_lap` by repair. Join and the tools
that change structure work on one session: a multisport file is refused. The decoder keeps every byte of a file, so a sound file is
written back exactly as it was read; it was checked that way on several years of real activity files from many devices.

## What a run contains

| File | Content |
|---|---|
| `summary.md` | Auto-generated headline table, power curve, chart gallery |
| `metrics.json` | Every headline number (CTL/ATL/TSB, baseline vs last 28 days, EF, HRV, power curve, gap to goal), and since Analysis 3.36 `measured` (when each threshold was last measured, and how) and `sport_gaps` (stretches of 14 days or more without each sport), from which the actions are worked out (ADR 0053) |
| `daily_load.csv` | Date, TSS, CTL, ATL, TSB, hours, and hours per sport group (`bike_hours`, `run_hours`, `swim_hours`, `low_hours`, `other_hours`): the PMC data |
| `weekly_summary.csv` | Monday-week totals, with hours and km per sport group (`bike_km`, `run_hours`, `run_km`, ...) |
| `power_curve.csv` | Best 5 s – 60 min per window (from `config.json`), one set of rows per sport with power (`sport`: `bike`, `run`) |
| `charts/` | PMC (recent and long-term), weekly hours, power curve, EF, HRV |
| `dashboard.html` | Interactive dashboard for this run: readiness, KPI tiles, PMC with plan projection and race flags, weekly volume, plan week, HRV, resting HR, sleep, power curve, EF, races and events, recent activities, coverage and provenance |
| `events.csv` | Your events (from `events.csv` and any legacy `config.json` events/markers), each with `days_to_go`, the form going in (`ctl_before`, `atl_before` the day before, `tsb_before` on the day) and, for past races, the sessions that were the race (`act_n`, `act_hours`, `act_km`, `act_elev_m`, `act_tss`, `act_uids`). Optional in the run format: runs before Analysis 3.10 lack it (ADR 0014) |
| `weight.csv` | Weigh-ins (Analysis 3.22+): the day's latest, lowest and highest, body fat and muscle mass. `metrics.json → weight` has the newest, the last 28 days' average, and FTP per kg with today's weight (the newest weigh-in, if within 90 days) and with the weigh-in nearest the date that FTP took effect (within 30 days). Test events get W/kg the same way |
| `zones.csv` | Time in zones (Analysis 3.44+): the minutes of each ride and run in Z1 to Z6, what they were judged by (`basis`: `power`, `speed` or `hr`) and the threshold used (`anchor`). `metrics.json → zones` has the last 28 days |
| `ef.csv`, `hrv.csv`, `rhr.csv`, `recent_activities.csv` | The series behind the dashboard. `recent_activities.csv → source_ids` lists every source record behind a row (e.g. `garmin:123 strava:456`); the dashboard links each to its Garmin Connect or Strava page |
| `events.csv`, `activities.csv`, `event_activities.csv` | Three related tables (Analysis 3.11+): every event keyed by `id` with its totals and form going in; every session analysed keyed by `uid` (its TSS, method and source ids); and which sessions each event was, one row per pair, with `matched_by` (`linked` by you, or `race_tag`, `longest`, `part`, `multi` from the automatic match). ADR 0015 |
| `run_meta.json`, `config_used.json` | Provenance. `run_meta.json → run_format` versions the files above and their columns: the dashboard checks it before reading a run, and an older or broken run gets a clear "run `tl analyse`" message (ADR 0009) |
| *your commentary .md* | Optional narrative |

## Method (analysis v3.45)

`CHANGELOG.md` says what changed in each version.

- **Corrections first (ADR 0036):** `activity_corrections.csv` is applied to the master's activities before anything
  else, so a corrected sport also decides which records from different sources are one session. A correction to a
  record merged into another applies to the kept one. Unknown ids are reported (`tl status`, `summary.md`) and left out.
- **Old recovery data:** an HRV average or a single day's resting HR more than 2 days old is shown as out of date and doesn't count towards the readiness verdict.
- **Thresholds from several sources:** from the day a better-placed source in `source_priority` gives a threshold, the others' values for it no longer count.
- **One ride, two devices (ADR 0041):** recordings from one source that overlap by half of the shorter or more are one session, compared in UTC with stops included. The one with power, then heart rate, is kept when they are similar in length, else the longest; a similar-length one lends it the fields it lacks. An overlap of 20 to 50% is listed and both count. Nothing is removed from the master.
- **Two power meters (ADR 0054):** where both recordings of such a ride are bike rides with power, `metrics.json → power_meters` compares them: per session the second device (by name) against the first in percent, on the median of their best efforts of 5 minutes and longer (`mean_max_power`), else on the work each recorded; `comparable` when the recordings are within 10% in length and overlap by 90%. The summary per pair of devices takes the median of the last 10 comparable sessions: `ok` within 2%, `warn` beyond 5%. `config.json → power_preference` (device names, in order) picks whose power counts among recordings of similar length; listed devices only win where they have power. `tl power calibrate [<device>] [--against <device>] [--from <date>]` writes `power_calibration` (`{"Zwift": [{"from", "scale", "against", "sessions"}]}`): from that date every recording of that model has its average power, NP and power curve multiplied by the scale and is scored from them (the source's TSS and IF are dropped); `power_meters.calibrated` counts them. The comparison uses the recordings as made. `tl power uncalibrate <device>` takes it out.
- **What a recording holds (ADR 0043):** `recorded` and `device` in `activities.csv` and `recent_activities.csv` list the data types with real samples and the device model (`tl activities` shows both, the dashboard the device). `power_meter` (ADR 0056) is the sensor the power came from, as far as the file names it; the activity log's *Power source* shows it, else the recording device. A meter goes by the make it gave on any ride; name one yourself with `config.json → power_meter_names`, e.g. `{"a3f9": "P2M gravel bike"}`, using the code in the *Meter ID* column, then `tl analyse` (ADR 0059). Where the speed signal was lost while riding, that time is added to the moving time, so `moving_hours` can exceed the source's. A speed sensor's own copy of a ride (speed and distance only) is left out even when its clock is up to 30 minutes off; `summary.md` and `run_meta.json → same_source_recordings` say so. A model shown as "Garmin product 1234" is missing from `domain/devices.py`.
- **Data checks (ADR 0044):** after a refresh, `tl check` lists data that looks wrong, 90 days back (`--all` for everything). Fix it (`tl activities correct`, `tl data forget`) or mark it as fine (`tl check ok <id> --note why --apply`; `tl check reopen <id>` takes that back). A `history` finding means past numbers differ from the newest analysis made on an earlier day, and says whether the toolkit or your settings changed in between; if neither did, the source's data did. A `source_ftp` finding is a stretch of rides the source scored on an FTP it had wrong: `tl activities rescore <id> ...` scores them from their power and your FTP that day. The limits are constants at the top of `domain/checks.py`.
- **Exports (ADR 0045):** `ops/export.py` decides the layout, `ingestion/takeout.py` reads the store, `domain/dictionary.py` describes every column. When `tests/test_export.py` fails after you add a field, table or file: describe it in the dictionary, place it (`RUN_TABLES`, `PLACES`) or say why it is left out, raise `VERSION` (minor for an addition, major for a rename or removal), then `UPDATE_GOLDEN=1 python3 -m unittest tests.test_export` and review the diff.
- **TSS:** each session's sport group decides which thresholds apply, all as in force on the session's date. The first method that applies wins:
  0. `manual`: the athlete's own TSS (a correction, or a session added by hand); `rpe`: their session RPE (0-10) over
     its time, hours × IF² × 100 with IF from `domain/load.RPE_IF` (RPE 5 → 0.65, 7 → 0.75, 8 → 0.80, 9 → 0.88), the
     table the plan's strength sessions use.
  1. `power`: the source's own TSS (rides, runs and swims; Garmin gives it only from power). It rests on the FTP the source held: when that (NP ÷ its IF) is more than a third from yours, or more than 3% from an FTP you set (`tl thresholds set`), the session is scored by `np` instead, unless yours is back-filled or would put the session above IF 1.05 (ADR 0040, 0052).
  2. `np`: hours × IF² × 100 with IF = NP ÷ FTP. Rides use `ftp_w`; runs use the running FTP `run_ftp_w` (running power such as Garmin's or Stryd's is on a different scale, so a cycling FTP never scores a run).
  3. `pace`: runs: hours × IF² × 100 with IF = speed ÷ threshold speed (`run_threshold_pace`), on flat runs only. Pace isn't grade-adjusted, so trail runs and runs climbing more than 20 m per km use heart rate. Swims: hours × IF³ × 100 against critical swim speed (`swim_css`). A swim more than 20% faster than that for its whole length has a wrong moving time (common in the pool), so its total time is used; if that is too fast as well, heart rate or the flat rate scores it.
  4. `hr`: hrTSS = hours × 100 × ((avgHR − RHR)/(LTHR − RHR))². Runs use `run_lthr` when known, otherwise the general `lthr`. Yoga, walking and similar are capped at 30 TSS/h.
  5. `est`: duration × a flat rate (bike 50/h, easing to 37/h from 6 to 12 hours (ADR 0046), run 60/h, swim and other 40/h, yoga/walk 20/h).
- **Sleep:** Garmin's nightly summary. The dashboard compares the 7-day average score and hours with `readiness_rules` and with Garmin's sleep need, and shows the `baseline_window` average for context. Dates are the morning the night ended.
- **Resting HR:** daily values with a 7-day rolling mean, compared with the `baseline_window` average. A sustained rise of 3+ bpm suggests detraining, fatigue, illness or poor recovery.
- **CTL / ATL:** exponentially weighted, 42 / 7 days. TSB = yesterday's CTL − ATL.
- **EF (aerobic efficiency), per sport, each in its own unit:** cycling = NP ÷ average HR on road-style rides ≥ 75 min (W per bpm); running = speed in metres per minute ÷ average HR on road or track runs ≥ 30 min that climb no more than 20 m per km (m/min per bpm; treadmill and trail runs are left out). `ef.csv → sport` says which. Rides are split into outdoor and indoor (`virtual_ride`, `indoor_ride`; `ef.csv → setting`), each with its own baseline, as indoor power is steadier and cooling differs; a trainer ride recorded as a plain ride counts as outdoor until you correct its sport (ADR 0039). Only comparable over time with the same HR sensor (chest strap).
- **Power curves, per sport:** running power (Garmin, Stryd) is on a different scale from cycling power, so runs never enter the cycling curve, and a run curve is reported only when runs carry `mean_max_power`.
- **Your sports:** `metrics.json → sports` ranks sport groups by hours over the last 90 days. The dashboard shows a threshold tile for cycling and running when each has at least 10% of your hours.
- **Computed from streams:** when a source sends power or HR samples (`SCHEMA.md → streams`), ingest calculates average power, NP (30 s rolling, 4th-power mean), mean-max power at the standard durations, and average and max HR. Gaps of up to 5 s are filled with the last value; longer gaps count as stopped. Values the source gives directly are never overwritten.
- **HRV band:** the source's band where it gives one (Garmin's). Otherwise it's computed as the mean ± 1 SD of the 7-day averages over the previous 60 days, once at least 21 are available. A missing 7-day average is computed from at least 4 of the last 7 nights. On Garmin data the computed lower edge tracks Garmin's to about 1 ms, and the upper edge is narrower. Only the lower edge feeds the readiness verdict. `metrics.json → hrv_latest.baseline_source` says which was used.
- **Thresholds over time:** every threshold is a dated series, and each session uses the values in force on its day. The fields: `ftp_w` (cycling FTP), `lthr` (LTHR for cycling and any sport without its own), `resting_hr`, and the optional `run_ftp_w`, `run_lthr`, `run_threshold_pace` and `swim_css`. Paces are written `"4:30"` (min:sec per km; per 100 m for `swim_css`) or as seconds. Only `lthr` and `resting_hr` are required: without an FTP, rides are scored from heart rate. Garmin pulls supply FTP, both LTHRs, the running FTP and the running threshold pace from your profile. For each day, the first of these that covers it wins:
  1. `config.json → thresholds.history`: dated values you know, e.g. from tests: `[{"from": "2024-01-01", "ftp_w": 240, "lthr": 168}, {"from": "2025-03-01", "ftp_w": 255}]`. Each is in force until the next for that field. (The older `ftp_history` list is read the same way.)
  2. A fixed value (`thresholds.ftp_override_w`, or `lthr`, `resting_hr`, `run_lthr`, `run_ftp_w`, `run_threshold_pace`, `swim_css`): every day. Use only when no source provides the field, since it overrides all history.
  3. Estimates, for the fields `thresholds.estimate` lists (ADR 0019): `"ftp_w"` = 95% of the best 20-minute ride power in the previous 90 days; `"run_ftp_w"` = 95% of the best 20-minute equivalent over 150 days: any run effort of 15 to 60 minutes scaled to 20 minutes by Riegel's endurance law, so a 5 km race counts (ADR 0022); or, with `estimate_method` `"cp"`, critical power fitted to the best 2- to 15-minute run power (it sits above an hour-based FTP); with a heart-rate check beside it (power at run LTHR from at least 4 steady runs in 90 days; flagged `uncertain` when more than 8% apart); `thresholds.estimate_method` picks `"riegel"`, `"cp"` or `"20min"` per field; `thresholds.compare` (e.g. `["run_ftp_w"]`) computes an estimate the same way but only shows it beside the source's value, for an independent check, without scoring with it; an FTP estimate (used or compared) is flagged *likely too low* when a session of 30 minutes or more in the last 42 days scores above IF 1.05 against it; `"resting_hr"` = median of daily resting HR over the previous 28 days. `thresholds.estimate_window_days` (e.g. `{"run_ftp_w": 120}`) changes an FTP window. After a break (an illness, injury or medical event in `events.csv` of 14 days or more) an FTP estimate restarts: once an all-out effort follows the break (15 to 60 minutes closing at 98% of the sport's LTHR or more, such as a parkrun or a 20-minute test), only efforts since it count; until then the estimate from before it is held, and the summary and `tl status` say so (ADR 0027). A week without an effort in the window keeps the last estimate. No estimate exists for LTHR. A cycling FTP estimate names the ride it rests on and whether it was indoors or outdoors, and says when all-out efforts in the two settings imply FTPs more than 8% apart (ADR 0039). Switched on, an estimate is used ahead of the sources' values, which the dashboard tile and `summary.md` show beside it (`metrics.json → thresholds.compared`). With a Garmin API key this is how FTP stays current, as the API offers none.
  4. Source snapshots: each pull records the values then, in force from that day (FTP from Garmin's own FTP date).
  5. Back-fill: before the first known value, the earliest known one.

  **Likely too high (ADR 0027):** whatever an FTP's basis, an all-out effort in the last 42 days implying one more than 3% lower is flagged (`metrics.json → thresholds.likely_high`, the summary, and a `tl status` warning). The fix is a dated `thresholds.history` entry from the effort's day, e.g. `{"from": "2026-12-12", "run_ftp_w": 390}`, which rescores sessions from then; nothing changes until you add it.

  `metrics.json → thresholds.scored_with` counts which basis each scored session used, and `thresholds.history` lists every value; the run summary and the dashboard's Provenance say the same. A large back-filled count means older scores rest on today's values: dated test results in `history` fix that most reliably.

## The dashboard

Open `dashboard.html` (double-click it, or drag it into Chrome). All data is embedded, so nothing is fetched from the internet and it works offline.

**Six pages**, chosen by the tabs under the title (dashboard 1.43): *Training* (readiness, actions, key numbers, your plan, fitness and form, weekly volume, time in zones, what-if, power and efficiency), *Plan* (your plan with its phases on a timeline, this week, the plan calendar, *Your time* (ADR 0064), all plans; under `tl serve` *+ New plan*, the plan builder, ADR 0061), *Health* (HRV, resting HR, weight, sleep), *Activity log* (races and events with their benchmarks, then the sessions), *Tools* and *Data review*. The side menu lists the sections of the page shown. It opens on *Training*; `dashboard.html#health` opens that page, and a section's id (`#sec-sleep`) opens its page at it. Printing prints all six.

- **Activity log:** *Columns* above the table chooses what it shows (max HR, average power, best 5 minutes, calories…); the choice is kept in that browser and needs no new analysis. To add a column, see `activity_columns.js` (ADR 0057): a stored field appears in the picker by itself.
- **Tools** holds every form, grouped (the ones beside each section too, and strength maxes), plus *Compare devices on one ride* and *Calibrate a power meter*. They work under `tl serve`; a saved copy shows each one's command instead.
- **Data review** shows what `tl check` found in your whole history and you haven't marked as fine (the tab counts the last 90 days), by type, what changes your numbers most first (ADR 0077). *Compare with nearby sessions* puts one beside the sessions around it. Under `tl serve` each has *Correct*, *Leave it out* or *Score on my FTP*, whose previews say what it does to your fitness, and *It's fine*, also for a whole group; what you marked fine or left out is listed with the way back. Below: your corrections and the sessions added by hand, each with *Take it back*; the *Two power meters* card; and *Changing the underlying data*: where each kind of data lives (corrections, events, thresholds, extracts…) and the command or form that changes it. Marking a finding fine rebuilds the page at once.

**The dashboard adapts to your sources.** A card with no data behind it is hidden, such as HRV when no source provides it, sleep, the power curve, or EF. A section with nothing left is removed from the page and the navigation, and a section with one card left shows it full width. The wording names the real source: "Garmin band" or a computed HRV band, the FTP's source, and sleep need and stages only when a source records them. The *Data & provenance* footer lists each dataset's source and how many sessions more than one source recorded. A **Source** column in Recent activities names the source of each session (e.g. `garmin + strava`) and links each to the activity's page on Garmin Connect or Strava.

| Section | Inspired by | What it shows |
|---|---|---|
| **Today's readiness** | Whoop Recovery | Green / amber / red verdict from the plan's own rules (`config.json → readiness_rules`): HRV 7-day vs threshold, resting HR vs baseline and thresholds, sleep 7-day score and hours vs need, Form (TSB) zone, plus the next planned session |
| **Actions** | TrainingPeaks / TrainerRoad test reminders | The threshold tests and weigh-ins due for your goal and plan (ADR 0053): each with its status, due day and best day, when it was last measured, how to do it and how to record it; under `tl serve`, *Put the tests in my plan* |
| **Two power meters** (on Data review) | DC Rainmaker's dual-recording comparisons | Shown once a ride was recorded with two power meters (ADR 0054): whether they agree, and each session's average power, NP and difference |
| **KPI tiles** | TrainingPeaks dashboard | Fitness (progress to goal CTL and the date the plan reaches it), Fatigue, Form zone, a threshold tile for each sport with at least 10% of your hours (cycling: FTP, working vs source vs goal; running: threshold pace, run FTP or run LTHR), last 28 days volume, plan progress |
| **Plan calendar** | TrainingPeaks / TrainerRoad calendar | The plan in force by week or month (toggle), a lane per weekday, full screen on request: planned sessions by sport with key tags, what became of each (✓ as planned, ↑ over, ↓ under, ✗ missed) and how closely it was kept to in % (ADR 0074; hover or click for the activity), unplanned activities dashed, events such as trips; the week view adds each session's structure, its reason and activity links; the month view weekly totals on the left (click a day for its week) |
| **Performance management** | TrainingPeaks PMC | CTL/ATL with events, markers, dotted lines where each training plan starts and the last one ends (or its goal), and the dashed plan line (grey as written up to today, then continued from today's CTL/ATL with the plan's remaining sessions); Form panel; daily TSS (actual vs planned outlines). Hover a day for its numbers, activities and planned session; click it to pin a panel underneath with links to each activity on Garmin Connect or Strava and each planned session's structure and reason (Esc closes). Drag across it to zoom; the navigator strip underneath shows all history: drag the window to pan, its edges to resize, double-click the chart or press Reset zoom to go back. Keyboard: focus the window, then arrows, Shift+arrows, Up/Down, Home/End, Esc |
| **CTL what-if** | TrainingPeaks PMC planning | Enter TSS per session, sessions a week, target CTL and an optional weekly increase. Shows when CTL reaches the target, the ceiling CTL (weekly TSS ÷ 7), the lowest form in the first 4 weeks against the plan's TSB rule, peak fatigue, and the TSS per ride needed to match the plan's date. The chart has the what-if's CTL and ATL dashed, and your training plan's dotted. Inputs are remembered in the browser |
| **Weekly volume + plan week** | TrainingPeaks calendar | Hours or TSS per week by sport (a switch on the card, remembered by the browser) with planned weeks outlined; this week's sessions (with each session's sport in a multisport plan) |
| **HRV / resting HR** | Whoop / Garmin Health | Nightly values, 7-day trend, Garmin baseline band, baseline-window average |
| **Sleep** | Whoop Sleep / Garmin | Nightly stacked stages (deep, REM, light, awake) against sleep need; sleep score with 7-day average and baseline; a table of the last 30 nights with bedtime and wake time |
| **Power curve / EF** | WKO / TrainingPeaks | Best power by window; output per heartbeat on steady sessions (cycling: watts; running: speed). Switch sports above each chart. Indoor and outdoor rides are coloured apart in EF, each with its own baseline |
| **Races and events** | TrainingPeaks events (A/B/C priority) | Every row of `events.csv`: upcoming first with days to go and the plan's projected CTL / TSB for the day, then past ones with the race's time, TSS and form going in, all from the sessions recorded on its dates (or the ones you linked: `tl events link`). A race's time links to its activity in Garmin Connect or Strava, or, over several sessions, opens a list of them, each linked and saying how it was matched. Upcoming and ongoing events and the last five past ones show until *Show all*; search or filter by type, sport and dates. Below it, sessions tagged as races at the source that aren't in the file. The *Next A race* tile counts down to the next A race (else the next race), and races are flags on the fitness chart (A filled, B outlined, C a dot) with a dashed line for a one-day race, while a race over several days is shaded grey on every chart; the fitness chart runs on to the next A race within 26 weeks |
| **Time in zones** | TrainingPeaks, intervals.icu | Hours in each zone per week, or each zone's share of the week (a switch on the card), cycling or running: by power or pace where the session has it, by heart rate otherwise (which lags on short efforts). In the plan calendar, a done session shows its hard minutes against those planned |
| **Activities** | Any training log | Every session, 25 a page, with filters of its own (search, sport or type, races and tests, dates), distance, pace (runs, swims) or speed (rides) from time in motion, elevation and the TSS method; each source links to the activity on Garmin Connect or Strava. Click a header to sort; pick a week in Weekly volume and follow its link to list that week |

The header (title, range buttons, theme) stays locked at the top while you scroll. The left sidebar jumps to each section and highlights where you are. ☰ collapses it to an icon rail, and the choice is remembered. On narrow screens it slides in as a drawer. Section links are shareable anchors, e.g. `dashboard.html#sec-recovery`.

**On a phone** (or any window under 700 px wide) the same page is laid out for a finger: Today, Plan, Health, Log and More at the bottom, the page's sections as chips under the header, and the date range and theme behind the button at the top right. The calendar shows one day under a strip of the week: tap a day or swipe. Tap a chart for its values, and a card's description to read all of it. Move or skip a session from its ⋯ menu (`tl serve`). This is only the layout: `tl serve` still answers the computer it runs on, and nothing else (ADR 0075).

The range buttons (6W … All) scope every chart, and reset the performance chart's zoom. Hover any chart for exact values. The sun, moon and screen buttons choose the light or dark theme, or the system's; it is dark until you choose, and the choice is kept in the browser. Each chart has its legend, and the weekly and power tables sit under "View data table".

**Display units** are set at the bottom of the page: distance and speed (km, km/h or mi, mph), elevation (m or ft), running pace (min/km or min/mi) and swimming pace (per 100 m or 100 yd), or all at once. They change only the display; the data and every run file stay metric. The choice is kept in the browser, so it applies to every dashboard you open there. Efficiency (EF) keeps its own units, so a trend stays comparable across settings.

The dashboard contains health information, so keep it local. It is git-ignored.

## Updating `config.json`

- **Races and life events** (races, camps, illness, injury, travel, tests): add a row to `events.csv` in the project folder (README → Races and events). Races become flags on the fitness chart and rows in the dashboard's Races and events table; spans are shaded. `tl events` checks the file and lists each event's id; `tl events link <id> <uid>...` says which activities an event was, when the automatic match is wrong. Older configs' `events` and `markers` still work: `tl events import` copies them into `events.csv`.
- **Matching a race to its sessions:** sessions a source tags as a race (Garmin's event type, Strava's workout type) win. Otherwise the longest session on the race's dates and in its sport counts, with any at least 20% of its length (a run split in two by a flat watch counts whole, a warm-up doesn't). No `sport`: the longest session's sport. `multi`: every leg of 10 minutes or more. `dns`: none.
- **New goal:** edit `goal` and `baseline_window`. `goal.ftp_w` keeps FTP tests among the actions whatever your sports; `goal.weight_kg` adds weigh-ins (ADR 0053). `test_protocol` (`{"bike": "ramp"}`, default `20min`) is the test `tl plan tests` puts in. Keep `power_curve_windows` to 4 or fewer for chart legibility.
- **Readiness thresholds:** `readiness_rules` drives the dashboard's verdict. `sleep_7d_min_score` (60) and `sleep_7d_max_shortfall_h` (1.0 h under Garmin's need) set the sleep signal, which is amber only and never forces "Recovery first" on its own. Keep it in step with the plan's "How to adjust" rules.
- **Connectors:** `connectors.refresh` lists what `tl refresh` runs, in order (default `["inbox", "strava", "garmin", "google-calendar"]`, skipping one that isn't set up). A list of your own runs exactly what it names, so add `"strava"` to it after connecting Strava. `connectors.garmin.method` is `auto` (the Personal API when a key is connected, else the browser), `api` or `browser`; API connectors fetch per-second samples in tranches: an everyday pull takes `connectors.<key>.tranche` (Garmin 50, Strava 80), new activities first, then older ones, until every activity has its samples; `tl pull <key> --backfill` takes `backfill_tranche` (Garmin 400, Strava 90) at a time until done, waiting out rate limits (Ctrl-C stops; finished tranches are kept). `connectors.garmin.downloads` is your browser's download folder if it isn't `~/Downloads`; `connectors.inbox.folder` moves the inbox.
- **Time zone:** `timezone` (e.g. `"Europe/London"`) fixes which day "today" is, and how files without a zone (FIT, TCX, GPX, a Strava export) are read, wherever the toolkit runs. Unset, it is this computer's zone. Set it if you travel with your laptop or run the toolkit on a server. On a trip to another zone, give the trip's row in `events.csv` a `timezone` (`tl events edit <id> --timezone America/Los_Angeles`): on its days "today", file times and the dashboard follow it, and `timezone` here stays your home's (ADR 0065).
- **After an FTP or LTHR test:** add a dated entry to `thresholds.history`, e.g. `{"from": "2026-12-01", "ftp_w": 280}` (or update it in Garmin and pull). Don't use `ftp_override_w` for this: a fixed value applies to every day and rescores your whole history.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `Not signed in to Garmin Connect` | Sign in at connect.garmin.com, then rerun the pull in that tab. |
| 404 from `/gc-api/…` | You're on the SSO page, not the app. Open `connect.garmin.com/modern/activities` first. |
| `Bundle rejected … truncated download?` | The download was interrupted. Re-run the pull. |
| `Garmin refused the API key` | The key expired or was deleted at Garmin. Create a new one on Garmin Connect's Personal API Key page, then `tl connect garmin`. |
| A Garmin pull notes `response not recognised` | Garmin answered a path in a shape the toolkit doesn't read (days that simply have no resting HR aren't reported). Run `tl connect garmin --check` (field names only) and compare with `parse_sleep` / `parse_rhr_summaries` in `connectors/garmin_parse.py`. |
| `No Garmin bundle arrived` though the console says `downloaded` | The browser saved it somewhere else, or is waiting for you to pick a folder ("Ask where to save each file"). Save or move it into `~/Downloads` (or set `connectors.garmin.downloads`), then re-run the pull. |
| `Already ingested as extract …` | That exact file is already in the manifest. Nothing to do. |
| `hash mismatch` on verify/rebuild | An extract was modified. Restore it from backup (it should be read-only), or re-pull that window. |
| Pull very slow, or many `failed_windows` | Garmin is throttling. The script paces calls and retries 400/401/429/5xx with backoff. Windows that still fail are listed in the manifest, and the next pulls ask for them again, up to 3 times; `tl status` says what is still missing. After that, `tl pull garmin --full`. |
| `401` partway through a long pull | The web app rotated its session token. The script now re-reads the token on every retry. If it persists, reload the Garmin tab and re-run. |
| Garmin API shape changes | `ingest` validates required fields, and a clear error means the pull script or `trainingload/sources/garmin.py` needs updating. Old extracts stay valid. |
| `master/ is schema N` | The toolkit's data model was upgraded. Run `tl data rebuild`; it re-derives the master from your extracts. |
| `manifest.json ... is missing` or `is damaged`, or `extract(s) in extracts/ are not in the manifest` | The list of your extracts was deleted, cut short or replaced by an older one. Your data is still in `extracts/`. `tl data recover` shows what it can put back, and `--apply` writes it and rebuilds the master (ADR 0070). |
| A change you didn't mean (an event, a threshold, a correction, a plan) | `tl undo` shows what putting your files back would do; `tl undo --list` and `tl undo <id>` for an earlier one (ADR 0071). The versions are in `history/`, the last 200 changes. |
| `master/ is out of step with the manifest` | An ingest was interrupted between writing the master and the manifest (e.g. the machine slept or the process was killed). Run `tl data rebuild`; nothing is lost. |
| `The data folder is busy` | Another `tl` command (perhaps an agent's background refresh) is ingesting or rebuilding. Wait for it to finish; `tl` waits a minute before giving up. A crashed process never leaves the lock held. |
| `unrecognised file` on ingest | The file isn't a canonical bundle and no adapter recognised it. Check `SCHEMA.md`, or pass `--source <key>`. |
| A ride counted twice (it shows in two sources) | They didn't overlap by 80% (e.g. one recording started much later). Check `run_meta.json → cross_source_merges`; if it's a one-off, `tl data forget <uid>` the extra (deleting it in the source app isn't enough: it stays here until you forget it). |
| Wrong local times from TCX/GPX/Strava CSV | Those formats hold UTC only. Set `timezone` in `config.json` (and a trip's in `events.csv`) before ingesting, or give `--option tz=<Area/City>`. A file already stored keeps the zone it was read with, and the same file can't be ingested again: ingest the activity's FIT file instead (it usually carries the device's offset), then `tl data forget` the wrong one. |
| `file is truncated` / `checksum does not match` warning | The FIT file is damaged. What could be read was ingested; re-export it from the device or app if you can. |
| `unclassified activity types` warning | Add the type to the adapter's `SPORT_MAP`, then `rebuild`. Until then those activities count as `unknown` (group other). |

## Change management

`CHANGELOG.md` is the record of what the toolkit can do and when that changed. Its header lists the versioned components and where each version is stamped.

Every change to `scripts/` or `trainingload/`, to the meaning of a `config.json` key, or to the datasets the pipeline can pull gets an entry. Write it in the same session as the change:

1. **Add the entry under `[Unreleased]`** while working. Use Added, Changed, Fixed, Data or Removed, and tag the component, e.g. **Added (pipeline):**.
2. **Bump the version of each component the change touches:**
   - **Analysis:** `ANALYSIS_VERSION` in `trainingload/analysis/report.py`. Bump the minor version for new outputs or a method change. Bump the major version if old runs are no longer comparable. Update the version in the "Method" heading here too.
   - **Dashboard:** `DASHBOARD_VERSION` in `trainingload/dashboard/build.py`. Bump the minor version for a new section or capability, and the patch version for a fix or refinement.
   - **Pipeline:** bump `CANONICAL_SCHEMA` / `MASTER_SCHEMA` in `trainingload/domain/schema.py` only if the canonical format breaks, and update `SCHEMA.md`. Raw formats are versioned by their adapter (`RAW_SCHEMA` in `trainingload/sources/garmin.py`). Because extracts are stored raw and `rebuild` re-runs the adapters, a schema change needs only a rebuild, never a migration of extracts. Adding an optional field or dataset is backward-compatible: list it in the changelog, no bump needed.
3. **Release:** move the `[Unreleased]` items under a dated heading (`## YYYY-MM-DD · vX.Y`) and a `### <Component> <version> · <title>` line, and set `version` in `pyproject.toml` to the release's.
4. **Check before committing:** `python3 tools/check_architecture.py` and `python3 -m unittest discover -s tests -t .` must pass (CI runs both, and the static checks in README → Development). If you meant to change outputs, `tests/test_golden.py` will fail: regenerate it with `UPDATE_GOLDEN=1 python3 -m unittest tests.test_golden`, review the diff of `tests/golden/`, and bump the version. Follow the conformance checklist in `docs/ARCHITECTURE.md`. For a refactor that should not change results, rebuild and re-run an analysis on a scratch copy, then compare the run files byte for byte with the previous code's output.
5. **Keep the rest of the docs in step:** update this runbook (foreword, layout, method, dashboard, endpoints) wherever the change shows up.

Analysis runs and plans already record their versions (`run_meta.json`, folder dates). **Your own data changes** (new extracts, backfills) are recorded in `manifest.json` and, if you like, `notes.md`, not in the public changelog.

## Housekeeping

- **Privacy:** what the toolkit writes is readable by you only. Files written before this was added keep their old permissions
  until `tl data private` (it takes group and other access off the project folder and everything in it; `tl status`
  reminds you).
- **Format changes:** the data folder records its layout in `raw/layout.json`. If a new version
  changes it, `tl status` says so: back up (`tl data backup <folder>`), then `tl data migrate`.

- **Backups.** Git only holds the toolkit; your extracts are the irreplaceable part and are deliberately not in git. Files you drop in the inbox are removed after ingest, so for those the extract is the only copy. Either back up the whole folder (Time Machine is fine), or run `tl data backup <folder>` with a folder on another disk: one zip of everything `rebuild` can't regenerate (extracts, manifest, connector state, inbox, `config.json`, `events.csv` and its links, corrections, data reviews, `availability.csv`, the change log, plans, `notes.md`; `--with-runs` adds analysis runs). It is taken as one consistent state, checked against the manifest's hashes, and readable only by you. `BACKUP.txt` inside it has the restore steps (unzip, `tl data verify`, `tl data rebuild`, `tl analyse`). Your documents (`documents/`) and the files in `fit/` are not included.
- **Old analysis runs.** Each run is about 3 MB, less what it shares with others (tables and charts that are the same are stored once, ADR 0073), and `tl refresh` can make one a day. `tl prune` lists what could go; `tl prune --delete` removes it. It always keeps the newest 10 (`--keep N`), the newest run of each month, any run a plan's `plan.json → analysis_run` names, and any run you added your own files to (e.g. a commentary `.md`).
- **`.gitignore` is a whitelist:** it ignores everything, then re-admits only the toolkit files. A new folder or file is private by default. To publish a new toolkit file, add a `!path` line, then check `git status` before committing.
- Raw data, runs, plans, `config.json`, `dashboard.html`, `notes.md` and any personal documents are personal health information. Keep them out of cloud-shared folders and public repos.

## API endpoints used (for maintainers)

| Dataset | Endpoint (under `/gc-api`) | Per-call limit | Notes |
|---|---|---|---|
| Activities | `activitylist-service/activities/search/activities?limit=100&start=N&startDate&endDate` | 100 per page | `startDate` makes incremental pulls cheap |
| HRV | `hrv-service/hrv/daily/{from}/{to}` | ~89 days | |
| Resting HR | `userstats-service/wellness/daily/{displayName}?fromDate&untilDate&metricId=60` | 1-year windows | A single all-history request returns capped results, so pull one year at a time. Avoid `usersummary-service/stats/heartRate/daily/{from}/{to}`: it's capped at 28 days and throttles hard on backfills. |
| Sleep | `sleep-service/stats/sleep/daily/{from}/{to}` | 28-day windows | Longer ranges return 400. `individualStats[].values` holds the nightly summary; nights without a watch are absent. |
| Weigh-ins | `weight-service/weight/range/{from}/{to}?includeAll=true` | 1-year windows | Grams |
| Profile | `userprofile-service/userprofile/user-settings`, `biometric-service/biometric/latestFunctionalThresholdPower/CYCLING`, `biometric-service/heartRateZones` | | Incomplete snapshots are skipped at ingest |

**With a Personal API key** (`connectors/garmin_api.py`, ADR 0018) the same paths are called on `https://personal.connectapi.garmin.com` (no `/gc-api` prefix) with `Authorization: Bearer <token>`. The token comes from `POST /personalapitoken-service/personal-api/personal-api-key/token` with `Authorization: ApiKey <key>`; the body is the token itself, valid 24 hours. Where Garmin doesn't offer a path to a personal key (403/404), the documented one is used instead: resting HR from `usersummary-service/v2/dailysummaries?startDate&endDate`, sleep from `sleep-service/sleep/dailySleepSummariesByDate?startDate&endDate`, profile from `userprofile-service/userprofile/settings` and `biometric-service/heartRateZones/v2`. The path that worked is kept in `connectors/garmin.json → state.endpoints`. As seen on a personal key (December 2026): activities and HRV answer on the web paths; resting HR, sleep, profile and zones only on the documented ones; weigh-ins come from `weight-service/weight/range/{from}/{to}?includeAll=true` in yearly windows (`dailyWeightSummaries`, grams; the settings carry no weight), and the snapshot's weight is the newest of them; **FTP (cycling and running) and the running threshold pace aren't offered**, so they come from earlier browser pulls, `config.json → thresholds`, or an occasional `connectors.garmin.method: "browser"` pull. Sleep respiration comes as whole breaths per minute (the browser pull had decimals), and Body Battery gained overnight is absent. Garmin documents no rate limits: calls are paced (0.3 s) and 429/5xx are retried with back-off. `tl connect garmin --check` shows which paths answer and their field names.
