# Runbook

How to set up the toolkit, refresh your Garmin data, run a dated analysis, and build a training plan. Every run is repeatable and leaves an audit trail. New here? Start with **First-time setup** below.

Personal notes (your own coverage figures, caveats, medical context) belong in `LOCAL_NOTES.md`, which git ignores.

## Foreword: what data this includes (and doesn't)

The pipeline pulls **four datasets** from Garmin Connect. Everything else Garmin holds is **not** extracted yet. Each analysis run's `summary.md` opens with the exact coverage dates for that run, and `python3 scripts/garmin.py status` shows what you hold.

### Included

| Dataset | Grain | What's in it | Typical availability |
|---|---|---|---|
| **Activity summaries** | One row per activity | Type, start time, duration, distance, elevation; average/max HR and HR time-in-zone; average/max/normalised power, TSS, IF, power time-in-zone, and the best-power curve (1 s – 5 h); cadence; Garmin Training Effect and training load; per-activity VO2max estimate; temperature; respiration rate (newer devices); Body Battery and stress change during the activity (some activities); calories; start/end coordinates. About 170 fields in total. | Your full Garmin history |
| **Overnight HRV** | One row per night | Last-night average HRV, 7-day average, **Garmin's personal baseline band** (balanced low/high) and HRV status | From when your watch started recording HRV. The first pull backfills 1 year. |
| **Daily resting HR** | One row per day | Garmin's daily resting heart rate | The first pull asks for 10 years. Garmin may hold less. |
| **Nightly sleep** | One row per night | Sleep score and quality, time asleep, deep/light/REM/awake minutes, Garmin's sleep need, bedtime and wake time, average sleeping HR, respiration, Body Battery gained overnight | The first pull backfills 2 years (set `SLEEP_SINCE` earlier by hand for more). **Older watches used movement-only sleep tracking:** no REM, most time classed as "deep", and inflated totals, so those nights aren't comparable. Hide them from the dashboard with `config.json → dashboard_sleep_start`; the master keeps them. Sleep scores exist from about 2022. |
| **Profile snapshot** | One per extract | FTP (and date set), LTHR, resting HR used for zones, max HR, HR zone floors, weight, VO2max (cycling/running) | Current values at each pull; history builds up from your first pull |

So **yes to baseline HRV**: Garmin's baseline band is captured for every night, and the HRV chart shades it.

### Not included

| Not extracted | Notes |
|---|---|
| **Sleep detail**: minute-by-minute stage timeline, movement, overnight HR/SpO2 samples | Only the nightly summary is pulled. The detail is per-night (`wellness-service/wellness/dailySleepData`), so a backfill would take one call per night. |
| **Body Battery, all-day stress, SpO2, all-day respiration, steps, intensity minutes** | Daily wellness data, not pulled. Only the per-activity Body Battery and stress fields above. |
| **Training Readiness, Training Status, Garmin acute/chronic load, recovery time** | Not pulled. The analysis computes its own CTL/ATL/TSB instead. |
| **Second-by-second activity data (FIT files)**: power/HR streams, laps, GPS tracks | Not pulled. The analysis uses summary values, so it can't do things like aerobic decoupling within a ride, interval detection, or a full mean-maximal power curve beyond Garmin's preset durations. |
| **History of FTP, weight, VO2max changes before your first pull** | Only current values at pull time. Earlier power TSS uses whatever FTP Garmin had then. |
| **Planned workouts, calendar, courses, gear/bike mileage, personal records, nutrition/hydration logs** | Not pulled. |
| **Anything outside Garmin**: Strava, Zwift (except rides synced to Garmin), TrainingPeaks, medical data | Only what's in Garmin Connect. Record context such as illness, injury or surgery as `config.json → events`. |

### Known data-quality caveats

- **Activities without power** get an HR-based TSS estimate, and **activities with neither power nor HR** get a flat rate per hour. `metrics.json → tss_method_counts` shows how many of each you have.
- **Very long single activities** (multi-day ultras) can dominate daily TSS scales. The dashboard caps the axis and clips them.
- **HR source isn't recorded** (chest strap or wrist), so EF comparisons between rides can be skewed by sensor changes.

## Folder layout

```
<repo>/                          tracked in git: only the toolkit (see .gitignore)
├── README.md, RUNBOOK.md (this file), CHANGELOG.md, LICENSE, requirements.txt
├── examples/plan/              example plan.json + sessions.csv for scripts/plan.py
├── scripts/                    the code, plus config.example.json
│
│                               git-ignored: your data and outputs, never committed
├── Dashboard.html              ← open this: interactive dashboard for the latest analysis run
├── LOCAL_NOTES.md              your personal notes (coverage, caveats, context)
├── 00_*/ (optional)            any personal documents you keep alongside, e.g. medical letters
├── 01_Raw fitness files/
│   ├── extracts/<YYYY_MM_DD>[_n]/bundle.json   one folder per pull, read-only, never edited
│   ├── manifest.json           register of every extract: hash, counts, coverage, merge result
│   └── master/                 DERIVED, rebuildable from extracts at any time
│       ├── activities.json     deduped by activityId; latest extract wins
│       ├── hrv.csv             one row per night
│       ├── rhr.csv             daily resting HR, one row per day
│       ├── sleep.csv           nightly sleep summary, one row per night
│       └── profile_history.json  FTP / LTHR / weight snapshot per extract
├── 02_Fitness analysis/
│   └── <YYYY_MM_DD> analysis/  one self-contained folder per run (see "What a run contains")
├── 03_Training plan/
│   └── <YYYY_MM_DD> plan/      plan.json + sessions.csv → plan_schedule.csv, pinned to an analysis run
└── scripts/
    ├── garmin_pull.js          runs in a logged-in Garmin Connect browser tab → one bundle download
    ├── garmin.py               status | window | ingest | rebuild | verify
    ├── analyse.py              master → dated analysis run (builds the dashboard at the end)
    ├── dashboard.py            run folder + latest plan → dashboard.html (self-contained, works offline)
    ├── dashboard_template.html layout and charts for the dashboard
    ├── plan.py                 plan.json + sessions.csv → plan_schedule.csv + projected CTL chart
    ├── config.example.json     template: copy to config.json
    └── config.json             YOUR events, comparison windows, goal, thresholds (git-ignored)
```

## Principles

1. **Extracts are immutable.** A pull is filed exactly as downloaded, made read-only, and its SHA-256 is recorded in the manifest. Nothing edits it afterwards.
2. **The master is derived.** `garmin.py rebuild` recreates `master/` from the extracts. Never hand-edit the master. Fix problems by ingesting a new extract.
3. **Pull only what's new, plus a safety overlap.** Incremental pulls start **14 days before** the latest activity already held, and HRV 7 days before. That catches late syncs and edits to recent activities. The merge is idempotent: re-pulled activities show as `unchanged` or `updated`, never as duplicates.
4. **Validate before writing.** A bundle with a truncated download (count mismatch), duplicate IDs, missing required fields or a wrong schema is rejected and nothing is written. Re-ingesting an identical file is refused (hash match).
5. **Runs are reproducible.** Each analysis run records the as-of date, the analysis version, the hashes of the script, config and master data, and which extracts were included (`run_meta.json`). It also keeps a copy of the config it used. `--as-of` ignores later data, so you can regenerate any past snapshot.
6. **Runs never overwrite each other.** A second run on the same date gets `(2)`, `(3)`, … Extracts get `_2`, `_3`, ….
7. **Minimal personal data.** Garmin owner/profile fields are stripped at pull and again at ingest. No credentials are ever stored: the pull uses your existing browser session.

## First-time setup

1. **Requirements:** Python 3.9+ with `pip install -r requirements.txt` (matplotlib), Chrome (or any browser with a DevTools console), and a Garmin Connect account with a recent watch.
2. **Config:** `cp scripts/config.example.json scripts/config.json`, then edit it. Set `baseline_window` (a period you want to compare against), `goal`, `readiness_rules` (start from your Garmin HRV baseline band and normal resting HR), and any `events`.
3. **First pull:** `python3 scripts/garmin.py window` returns `"mode": "full"` because no master exists yet. Run `scripts/garmin_pull.js` with `SINCE = null` and the window's `*_SINCE` dates (step 2 of the routine refresh), then ingest it. A full history pull can take a few minutes.
4. **First analysis:** `python3 scripts/analyse.py`, then open `Dashboard.html`.
5. **A plan (optional):** see step 6 of the routine refresh. Without a plan, the dashboard hides the plan projection and plan tiles.

## Routine refresh (about 5 min)

You can ask Claude: *"refresh my Garmin data and run a new analysis"*. It follows these steps.

1. **Get the pull window**
   ```
   python3 scripts/garmin.py window
   ```
   → `{"mode": "incremental", "since": "2026-11-22", "hrv_since": "2026-11-29", "rhr_since": "2026-11-29", "sleep_since": "2026-11-29", ...}`
   A dataset that's new to the master gets a backfill window (HRV 1 year, resting HR 10 years, sleep 2 years). For more history, set that `*_SINCE` date earlier by hand; the merge skips nights you already hold.

2. **Pull from Garmin Connect**
   - Sign in at https://connect.garmin.com in Chrome.
   - Run `scripts/garmin_pull.js` in that tab with `__SINCE__`, `__HRV_SINCE__`, `__RHR_SINCE__` and `__SLEEP_SINCE__` replaced by the window values. Claude does this with Claude in Chrome. Otherwise, paste it into the DevTools console (Cmd-Opt-J).
   - It starts in the background and returns at once. Check `window.__garminPull` until `status` is `done`; an incremental pull takes about 10 seconds.
   - It saves **one** file: `~/Downloads/garmin_bundle_<timestamp>.json`. It's one file on purpose, because Chrome blocks a second automatic download.
   - If a step fails, whatever was collected is still saved as `…_PARTIAL.json`. Ingest accepts it with a warning and the manifest marks it `partial`; re-pull to complete.

3. **Ingest**
   ```
   python3 scripts/garmin.py ingest ~/Downloads/garmin_bundle_<timestamp>.json
   ```
   This validates the bundle, files it in `extracts/<date>/`, merges it into the master, appends to `manifest.json`, then deletes the download (add `--keep` to keep it).

4. **Analyse**
   ```
   python3 scripts/analyse.py                 # as of today
   python3 scripts/analyse.py --as-of 2026-12-20   # or a specific date
   ```
   → `02_Fitness analysis/<YYYY_MM_DD> analysis/`, including `dashboard.html`. It also refreshes `fitness/Dashboard.html`.
   To rebuild only the dashboard (e.g. after editing the template or the plan): `python3 scripts/dashboard.py [run folder]`.

5. **Commentary (optional).** Add a narrative `.md` to the run folder, e.g. `Fitness assessment.md`, covering what changed since the last run and what it means for the plan. `summary.md` is auto-generated, so don't edit it.

6. **Plan (when needed).** Copy `examples/plan/` (or your latest plan) to `03_Training plan/<YYYY_MM_DD> plan/`, dated the day you write it (on or before the analysis run you build it from). In `plan.json`, set `start` (a Monday on or after the run's as-of date), `analysis_run` (the run folder, to pin the projection) and `working_ftp`. Write your weeks in `sessions.csv` (`week,phase,day,session,hours,planned_tss`; days left out are rest), then run:
   ```
   python3 scripts/plan.py "03_Training plan/<YYYY_MM_DD> plan"
   ```
   → `plan_schedule.csv` and `projected_ctl.png`. The dashboard picks up the newest plan dated on or before the run. Sessions with "test" in the name appear as test days.
   A hand-written plan works too, as long as it writes a `plan_schedule.csv` with the same columns plus `projected_ctl` and `projected_tsb`.

## Periodic maintenance

| When | Command | Why |
|---|---|---|
| Monthly | `python3 scripts/garmin.py verify` | Re-hashes every extract against the manifest to catch corruption or accidental edits. |
| Quarterly, or after bulk edits/deletions in Garmin | Full pull: run `garmin_pull.js` with `SINCE = null` and `HRV_SINCE` ~365 days back, then ingest | Picks up edits older than the 14-day overlap and activities you uploaded late with old dates. It lists activities deleted in Garmin in the manifest (`merge.missing_from_source`); they stay in the master and aren't deleted silently. |
| After changing `garmin.py` merge logic | `python3 scripts/garmin.py rebuild` | Regenerates the master from extracts. |
| After changing `analyse.py` or `config.json` | Bump `ANALYSIS_VERSION` in `analyse.py` | Older runs stay labelled with the version that made them. |
| Any time | `python3 scripts/garmin.py status` | Shows extracts, master coverage and latest thresholds. |

## What a run contains

| File | Content |
|---|---|
| `summary.md` | Auto-generated headline table, power curve, chart gallery |
| `metrics.json` | Every headline number (CTL/ATL/TSB, baseline vs last 28 days, EF, HRV, power curve, gap to goal) |
| `daily_load.csv` | Date, TSS, CTL, ATL, TSB, hours: the PMC data |
| `weekly_summary.csv` | Monday-week totals |
| `power_curve.csv` | Best 5 s – 60 min per window (from `config.json`) |
| `charts/` | PMC (recent and long-term), weekly hours, power curve, EF, HRV |
| `dashboard.html` | Interactive dashboard for this run: readiness, KPI tiles, PMC with plan projection, weekly volume, plan week, HRV, resting HR, sleep, power curve, EF, recent activities, coverage and provenance |
| `ef.csv`, `hrv.csv`, `rhr.csv`, `recent_activities.csv` | The series behind the dashboard |
| `run_meta.json`, `config_used.json` | Provenance |
| *your commentary .md* | Optional narrative |

## Method (analysis v2.4: adds sleep; v2.3 the dashboard; v2.2 resting HR; v2.1 data-coverage foreword)

- **TSS:** Garmin power TSS where available; otherwise hrTSS = hours × 100 × ((avgHR − RHR)/(LTHR − RHR))²; otherwise duration × a fallback rate (bike 50/h, run 60/h, yoga/walk 20/h). Yoga, walking and similar are capped at 30 TSS/h.
- **Sleep:** Garmin's nightly summary. The dashboard compares the 7-day average score and hours with `readiness_rules` and with Garmin's sleep need, and shows the `baseline_window` average for context. Dates are the morning the night ended.
- **Resting HR:** daily values with a 7-day rolling mean, compared with the `baseline_window` average. A sustained rise of 3+ bpm suggests detraining, fatigue, illness or poor recovery.
- **CTL / ATL:** exponentially weighted, 42 / 7 days. TSB = yesterday's CTL − ATL.
- **EF:** NP ÷ average HR on rides ≥ 75 min. Only comparable when the same HR sensor is used (chest strap).
- **Thresholds:** taken from the latest profile snapshot on or before the as-of date. Override them in `config.json → thresholds`, e.g. after an FTP test, since Garmin's auto-FTP can be out of date.

## The dashboard

Open `Dashboard.html` (double-click it, or drag it into Chrome). All data is embedded, so nothing is fetched from the internet and it works offline.

| Section | Inspired by | What it shows |
|---|---|---|
| **Today's readiness** | Whoop Recovery | Green / amber / red verdict from the plan's own rules (`config.json → readiness_rules`): HRV 7-day vs threshold, resting HR vs baseline and thresholds, sleep 7-day score and hours vs need, Form (TSB) zone, plus the next planned session |
| **KPI tiles** | TrainingPeaks dashboard | Fitness (progress to goal CTL and the date the plan reaches it), Fatigue, Form zone, FTP (working vs Garmin vs goal), last 28 days volume, plan progress |
| **Performance management** | TrainingPeaks PMC | CTL/ATL with events, markers and the dashed plan projection to goal; Form panel; daily TSS (actual vs planned outlines) |
| **CTL what-if** | TrainingPeaks PMC planning | Enter TSS per ride, rides a week, target CTL and an optional weekly increase. Shows when CTL reaches the target, the ceiling CTL (weekly TSS ÷ 7), the lowest form in the first 4 weeks against the plan's TSB rule, peak fatigue, and the TSS per ride needed to match the plan's date. Inputs are remembered in the browser |
| **Weekly volume + plan week** | TrainingPeaks calendar | Hours per week (bike vs other) with planned weeks outlined; this week's sessions |
| **HRV / resting HR** | Whoop / Garmin Health | Nightly values, 7-day trend, Garmin baseline band, baseline-window average |
| **Sleep** | Whoop Sleep / Garmin | Nightly stacked stages (deep, REM, light, awake) against sleep need; sleep score with 7-day average and baseline; a table of the last 30 nights with bedtime and wake time |
| **Power curve / EF** | WKO / TrainingPeaks | Best power by window; watts per heartbeat on steady rides |
| **Recent activities** | Any training log | Last 90 days with TSS method shown |

The header (title, range buttons, theme) stays locked at the top while you scroll. The left sidebar jumps to each section and highlights where you are. ☰ collapses it to an icon rail, and the choice is remembered. On narrow screens it slides in as a drawer. Section links are shareable anchors, e.g. `Dashboard.html#sec-recovery`.

The range buttons (6W … All) scope every chart. Hover any chart for exact values. ◐ toggles light and dark. Each chart has its legend, and the weekly and power tables sit under "View data table".

The dashboard contains health information, so keep it local. It is git-ignored.

## Updating `config.json`

- **New life events** (illness, races, travel): add to `events`. They're shaded on charts.
- **New goal:** edit `goal` and `baseline_window`. Keep `power_curve_windows` to 4 or fewer for chart legibility.
- **Readiness thresholds:** `readiness_rules` drives the dashboard's verdict. `sleep_7d_min_score` (60) and `sleep_7d_max_shortfall_h` (1.0 h under Garmin's need) set the sleep signal, which is amber only and never forces "Recovery first" on its own. Keep it in step with the plan's "How to adjust" rules.
- **After an FTP test:** set `thresholds.ftp_override_w` (or update it in Garmin and do a new pull).

## Troubleshooting

| Symptom | Fix |
|---|---|
| `Not signed in to Garmin Connect` | Sign in at connect.garmin.com, then rerun the pull in that tab. |
| 404 from `/gc-api/…` | You're on the SSO page, not the app. Open `connect.garmin.com/modern/activities` first. |
| `Bundle rejected … truncated download?` | The download was interrupted. Re-run the pull. |
| `Already ingested as extract …` | That exact file is already in the manifest. Nothing to do. |
| `hash mismatch` on verify/rebuild | An extract was modified. Restore it from backup (it should be read-only), or re-pull that window. |
| Pull very slow, or many `failed_windows` | Garmin is throttling. The script paces calls and retries 400/401/429/5xx with backoff. Windows that still fail are listed in the manifest; re-pull those dates later. |
| `401` partway through a long pull | The web app rotated its session token. The script now re-reads the token on every retry. If it persists, reload the Garmin tab and re-run. |
| Garmin API shape changes | `ingest` validates required fields, and a clear error means the pull script needs updating. Old extracts stay valid. |

## Change management

`CHANGELOG.md` is the record of what the toolkit can do and when that changed. Its header lists the versioned components and where each version is stamped.

Every change to `scripts/`, to the meaning of a `config.json` key, or to the datasets the pipeline can pull gets an entry. Write it in the same session as the change:

1. **Add the entry under `[Unreleased]`** while working. Use Added, Changed, Fixed, Data or Removed, and tag the component, e.g. **Added (pipeline):**.
2. **Bump the version of each component the change touches:**
   - **Analysis:** `ANALYSIS_VERSION` in `analyse.py`. Bump the minor version for new outputs or a method change. Bump the major version if old runs are no longer comparable. Update the "Method" heading here too.
   - **Dashboard:** `DASHBOARD_VERSION` in `dashboard.py`. Bump the minor version for a new section or capability, and the patch version for a fix or refinement.
   - **Pipeline:** bump `BUNDLE_SCHEMA` in `garmin.py` only if the bundle format breaks. Ingest refuses other schemas, so older extracts would need a migration. Adding a dataset key is backward-compatible: list it in the changelog, no bump needed.
3. **Release:** move the `[Unreleased]` items under a dated heading (`## YYYY-MM-DD`) and a `### <Component> <version> · <title>` line.
4. **Keep the rest of the docs in step:** update this runbook (foreword, layout, method, dashboard, endpoints) wherever the change shows up.

Analysis runs and plans already record their versions (`run_meta.json`, folder dates). **Your own data changes** (new extracts, backfills) are recorded in `manifest.json` and, if you like, `LOCAL_NOTES.md`, not in the public changelog.

## Housekeeping

- Back up the whole folder, not just the git repo (Time Machine is fine). Git only holds the toolkit. Your extracts are the irreplaceable part and are deliberately not in git.
- **`.gitignore` is a whitelist:** it ignores everything, then re-admits only the toolkit files. A new folder or file is private by default. To publish a new toolkit file, add a `!path` line, then check `git status` before committing.
- Raw data, runs, plans, `config.json`, `Dashboard.html`, `LOCAL_NOTES.md` and any personal documents are personal health information. Keep them out of cloud-shared folders and public repos.

## API endpoints used (for maintainers)

| Dataset | Endpoint (under `/gc-api`) | Per-call limit | Notes |
|---|---|---|---|
| Activities | `activitylist-service/activities/search/activities?limit=100&start=N&startDate&endDate` | 100 per page | `startDate` makes incremental pulls cheap |
| HRV | `hrv-service/hrv/daily/{from}/{to}` | ~89 days | |
| Resting HR | `userstats-service/wellness/daily/{displayName}?fromDate&untilDate&metricId=60` | 1-year windows | A single all-history request returns capped results, so pull one year at a time. Avoid `usersummary-service/stats/heartRate/daily/{from}/{to}`: it's capped at 28 days and throttles hard on backfills. |
| Sleep | `sleep-service/stats/sleep/daily/{from}/{to}` | 28-day windows | Longer ranges return 400. `individualStats[].values` holds the nightly summary; nights without a watch are absent. |
| Profile | `userprofile-service/userprofile/user-settings`, `biometric-service/biometric/latestFunctionalThresholdPower/CYCLING`, `biometric-service/heartRateZones` | | Incomplete snapshots are skipped at ingest |
