# Changelog

Capabilities added to, and refined in, the fitness analysis toolkit. Newest first.
The rules for keeping this file are in `RUNBOOK.md → Change management`.

**Versioned components** (each version is stamped into its outputs, so any file can be traced back to an entry here):

| Component | Files | Version lives in | Stamped into |
|---|---|---|---|
| **Pipeline** | `garmin_pull.js`, `garmin.py` | `BUNDLE_SCHEMA` (bundle format) + entries below | every bundle (`schema`) and manifest entry |
| **Analysis** | `analyse.py` | `ANALYSIS_VERSION` | `run_meta.json`, `summary.md` |
| **Dashboard** | `dashboard.py`, `dashboard_template.html` | `DASHBOARD_VERSION` | dashboard footer → Provenance |
| **Config** | `config.json` | listed here when keys are added or change meaning | `config_used.json` in each run |
| **Plan builder** | `plan.py` | entries below | `plan_schedule.csv` |

Entry types: **Added** (new capability), **Changed** (existing behaviour refined), **Fixed** (bug), **Removed**. Your own data changes (pulls, backfills) are recorded in `manifest.json`, not here.

---

## [Unreleased]

Nothing yet.

---

## 2026-12-06

### Toolkit packaging · Dashboard 1.4.0 · Plan builder 1.0
- **Added:** `scripts/plan.py`, a general plan builder. `plan.json` (start Monday, pinned analysis run, working FTP) and `sessions.csv` (week, phase, day, session, hours, TSS) produce `plan_schedule.csv` and a projected-CTL chart using the same 42/7-day model as the analysis. An example 4-week block is in `examples/plan/`.
- **Added:** `scripts/config.example.json`, a commented template. `config.json` is now personal and git-ignored, and `analyse.py` explains how to create it if it's missing.
- **Added:** `README.md`, `LICENSE` (MIT), `requirements.txt`, and a whitelist `.gitignore`: only toolkit files are tracked, and all data, runs, plans, config and dashboards stay local.
- **Added (docs):** a first-time setup section in `RUNBOOK.md`. Personal context moved to a git-ignored `LOCAL_NOTES.md`.
- **Changed (dashboard):** working FTP is read from the plan's `plan.json`, falling back to a `FTP0 = …` line in a hand-written `plan.py`. The disclaimer is no longer specific to one person.

### Dashboard 1.3.2 · Hide pre-2023 sleep
- **Changed:** the dashboard only shows sleep from `config.json → dashboard_sleep_start`. Older watches used movement-only tracking, which isn't comparable. They stay in the master and in each run's `sleep.csv`.
- **Changed:** grey "No stage data" bars now only mark nights with a total and no stage breakdown. Nights with zero REM but with deep and light sleep keep their colours.
- **Changed:** display-only settings fall back to the live `config.json` when the run's config snapshot lacks them, so rebuilding the dashboard picks them up without a new analysis run.
- **Config:** added `dashboard_sleep_start`.

### Dashboard 1.3.1 · Long-range sleep views
- **Changed:** sleep charts show weekly averages for ranges over 1 year and monthly averages for ranges over 2 years. Nightly bars become unreadable beyond a year.
- **Changed:** the sleep-stage y-axis is capped at 12 h, with taller nights clipped (hover shows the real value).

### Analysis 2.4 · Dashboard 1.3 · Pipeline · Sleep
- **Added (pipeline):** nightly sleep summary as a fourth daily dataset: score, quality, time asleep, deep/light/REM/awake, sleep need, bedtime and wake time, average HR, respiration and Body Battery change. Pulled from `sleep-service/stats/sleep/daily` in 28-day windows, backfilling 2 years on the first pull (`SLEEP_SINCE` can be set earlier by hand). `SLEEP_SINCE` placeholder added. Manifest records `n_sleep` and `sleep_since`.
- **Added (analysis):** `sleep.csv` in each run, plus a sleep block in `metrics.json` (7-day hours, score and need, and baseline-window averages). Sleep is in the `summary.md` coverage and headline table.
- **Added (dashboard):** a Sleep section with nightly stacked stages against sleep need, sleep score with a 7-day average and baseline, and a 30-night table. A fourth readiness signal, "Sleep 7-day", can only raise the verdict to amber.
- **Config:** added `readiness_rules.sleep_7d_min_score` (60) and `sleep_7d_max_shortfall_h` (1.0).
- **Fixed (pipeline):** renamed the pull script's delay helper to `sleep_` so it doesn't clash with the sleep data array.

### Dashboard 1.2 · CTL what-if calculator
- **Added:** inputs for TSS per ride, rides per week (1–7, rest days spread out), target CTL and an optional weekly % increase. The inputs are remembered in the browser.
- **Added:** outputs for the date the target is reached (compared with the plan's date), the ceiling CTL (weekly TSS ÷ 7), the lowest form in the first 4 weeks against the plan's TSB rule, peak ATL, and the TSS per ride needed to hit the plan's date.
- **Added:** a chart of actual CTL for the last 6 weeks, then the what-if CTL and ATL against the plan projection, with form and daily TSS panels.
- **Changed:** `readiness_rules` is passed to the page.

### Dashboard 1.1 · Navigation
- **Added:** the header (title, date range, theme) stays locked at the top while scrolling.
- **Added:** a collapsible left sidebar that links to each section, highlights the current one, and remembers whether it's collapsed. On narrow screens it becomes a drawer. Each section has a link anchor (e.g. `#sec-recovery`).
- **Changed:** charts resize with the main column (ResizeObserver), including when the sidebar collapses.

### Dashboard 1.0.1 · QA fixes
- **Fixed:** the daily TSS panel's y-axis is capped at the 98th percentile (a single multi-day ride can flatten the rest), and taller bars are clipped.
- **Fixed:** overlapping chart marker labels are hidden. Identical power-curve windows are merged into one legend entry. January ticks show the year.
- **Changed:** the weekly chart is taller, and event shading in dark mode is softer.

### Analysis 2.3 · Dashboard 1.0 · Interactive dashboard
- **Added:** `Dashboard.html`, a self-contained page that works offline, with layout ideas from Whoop and TrainingPeaks:
  - a readiness verdict and signals
  - KPI tiles
  - the performance management chart (PMC) with the plan projection
  - weekly volume against plan, and the current plan week
  - HRV and resting HR
  - power curve and EF
  - recent activities
  - coverage and provenance
- **Added:** 6W–All date ranges, crosshair tooltips, light and dark themes, and table views.
- **Added (analysis):** `ef.csv`, `hrv.csv`, `rhr.csv` and `recent_activities.csv` in each run. `analyse.py` builds the dashboard at the end of every run.
- **Config:** added `readiness_rules` (HRV, resting HR and TSB thresholds that mirror the plan's adjustment rules).

### Analysis 2.2 · Pipeline · Daily resting HR
- **Added (pipeline):** daily resting HR from `userstats-service/wellness/daily` in 1-year windows, backfilling 10 years on the first pull.
- **Changed (pipeline):** the pull now runs in the background (`window.__garminPull`) to avoid automation timeouts. It re-reads the session token on every retry, retries 400/401/429/5xx with backoff, makes profile calls optional, saves a `_PARTIAL` bundle on error, and records `failed_windows`.
- **Added (analysis):** a resting-HR chart, and 7-day and baseline-window averages in `metrics.json`.

### Analysis 2.1 · Data-coverage foreword
- **Added:** a "what this data includes and doesn't" foreword in `RUNBOOK.md` and in each `summary.md`.

### Analysis 2.0 · Pipeline · Repeatable, dated runs
- **Added (pipeline):**
  - immutable extracts (read-only, SHA-256 hashed) with a `manifest.json` register
  - a derived master (`master/`) that can be rebuilt from the extracts
  - incremental pulls of new data only (14-day overlap for activities, 7 days for daily data)
  - validation at ingest: schema, counts, duplicates, required fields and owner-field stripping, with duplicate bundles refused
  - `garmin.py` commands `status`, `window`, `ingest`, `rebuild` and `verify`
- **Added (analysis):** one self-contained dated folder per run, with provenance in `run_meta.json` (hashes, extracts and config copy). `--as-of` reproduces past runs.
- **Added:** `RUNBOOK.md`.
- **Fixed (pipeline):** unchanged records are kept byte-identical when Garmin returns fields in a different order.


### Analysis 1.x · Initial assessment (not versioned)
- **Added:** a one-off fitness assessment: CTL/ATL/TSB, power curve, EF and HRV from a full Garmin pull.
