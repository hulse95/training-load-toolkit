# Architecture

How the toolkit's code is organised, the rules that keep it that way, and how those rules are enforced.
Version 1.18 · adapted from the Ultra Router Architecture Principles (v1.7) for a single-user, local, Python toolkit.

**Rules here are enforced, not aspirational.** `tools/check_architecture.py` and the test suite run in CI
(`.github/workflows/ci.yml`) on every push. A rule that can't be checked by a machine is marked *(review)*.

---

## 1. Tenets

1. **Boundaries are explicit and enforced.** Every package has a declared place in the dependency graph, and the
   graph is checked on every commit. A boundary that isn't checked will erode.
2. **The simplest thing that works.** The standard library, a few small packages and plain functions. A Mac needs
   no dependency; pip adds what Python lacks elsewhere (tzdata and tzlocal on Windows, keyring off a Mac; ADR 0112). pypdf and
   Pillow (an assistant reading your documents) are optional. No framework, no plugin system, no database: JSON and CSV files are the store.
3. **One source of truth per concept.** The canonical schema lives in `domain/schema.py`. The training-load model
   lives in `domain/load.py`, shared by the analysis, the plan builder and the dashboard's what-if calculator. The
   training zones live in `domain/zones.py` (the methods to set them by in `domain/zone_methods.py`), shared by the plan builder and the analysis.
   Config validation lives in `athlete/config_checks.py`, events in `athlete/events.py` (`events.csv`) and `athlete/event_links.py` (`event_activities.csv`), and the folder
   layout in `platform/paths.py`. Docs describe the
   code; if they disagree, the code wins and the docs get fixed.
4. **Raw data is immutable; everything else is derived.** Extracts are never edited, and the master and every run
   can be rebuilt from them. That makes refactoring safe: a change is verified by rebuilding and diffing.
5. **Validate at the edge, trust inside.** Config is validated once at load time. Bundles are validated once at
   ingest. Inner code assumes valid input and does not re-check.
6. **Fail clearly at the boundary.** Problems the user can fix raise `ToolkitError` with an actionable message.
   Anything else is a bug and keeps its traceback.
7. **Evolve deliberately.** A significant decision gets an ADR (`docs/adr/`). Every behaviour change gets a
   CHANGELOG entry and a version bump (RUNBOOK → Change management).

## 2. Shape: a modular monolith

One Python package, `trainingload/`, split into bounded contexts. `scripts/tl.py` is the one entry point: it puts
the repo on `sys.path` and calls `trainingload.cli`, which sets an owner-only umask (ADR 0033).

```
trainingload/
├── cli/          composition root: argparse, wiring, printing, exit codes; tl and its Host   (the only layer that prints/exits)
│
├── ops/          operations: every change to events, thresholds and the plan, proposed then applied,  front-end
│                 for any front-end: commands (changes by name) and queries (reads) (ADR 0028);         facing
│                 fit: the FIT tools on files in fit/, by name (ADR 0051)
├── web/          tl serve: the dashboard with forms, on 127.0.0.1 (server → ops.commands; refresh; fit → fittools) front-end
├── assist/       tools for AI assistants: one catalogue (→ ops.queries, ops.commands) served as MCP     front-end
│                 over stdio, or as Anthropic/OpenAI tool definitions (ADR 0029)
│
├── ingestion/    use cases: ingest, rebuild, window, status                     ─┐
├── analysis/     compute (pure) → report (files); runs lookup                     │ application contexts
├── dashboard/    build (run folder → data) + page/ (markup, styles, scripts)     │ (use cases)
├── plan/         projection, demand, periodise, library, place, guard,          │
│                 adapt, strength, workout (pure) + build (plan folder → sessions,        │
│                 schedule + chart) and                                          │
│                 revise (tl plan adapt: propose, apply with a revision kept)   ─┘
│
├── connectors/   fetch raw data from a service into files (garmin, strava, inbox; later MCP)       ports & adapters
├── sources/      adapters: raw export → canonical bundle (garmin, garmin_api, garmin_export, strava, strava_export, trainingpeaks_export, whoop_export,
│                 apple_health_export, file)
├── store/        repositories: extracts + manifest, the derived master                                 persistence
│
├── domain/       schema (the contract), load (TSS, CTL/ATL/TSB), metrics (NP, MMP, HRV), combine (dedupe),  pure core
│                 thresholds, readiness, zones, durability, intervals, matching (planned to done), measures (the daily ones)
├── fittools/     the athlete's own FIT files, losslessly: profile, model, codec, validate, info,       a toolkit
│                 edit, summary, structure, compare, edits/, tools, formats/, from_gpx, service (pure, on bytes) + run   of its own
│                 (reads the file, writes a new one).
│                 cli, web and ops import it; ingest keeps platform/fit (ADR 0051)
├── athlete/      the athlete's own files: config, events, event links, corrections, data reviews, your time, lab tests, dashboard layout    settings
│                 (ADR 0047, 0064)
└── platform/     paths, errors, file helpers, the FIT reader, worker processes, the clock,     infrastructure
                  the change log, the secrets store, text recognition (ocr)
```

### Layering inside a context

Each context follows the same order, and calls flow only downward:

| Layer | Here | Does |
|---|---|---|
| handler | `cli/*.py` | parse arguments, call one use case, format output |
| service | `ingestion/service.py` and `lifecycle.py`, `analysis/compute.py`, `dashboard/build.py`, `plan/build.py` | orchestrate a use case; return values, raise `ToolkitError` |
| repository | `store/master.py`, `store/extracts.py`, `analysis/report.py` | own one set of files; nothing else reads or writes them |
| athlete | `athlete/*` | the user's own files: read, check and write each one |
| platform | `platform/*` | paths, errors, atomic writes |

## 3. The dependency law

Imports point **inward**: cli → use cases → store/sources → domain, and everything but domain may use platform. The graph is
**acyclic**. The table is `ALLOWED` in `tools/check_architecture.py`; this is a copy for reading.

| Package | May import |
|---|---|
| `platform` | nothing internal (leaf) |
| `domain` | nothing internal (leaf; pure) |
| `athlete` | platform |
| `connectors` | domain, platform (the CLI passes in the pull window and a Host; connectors never see the store) |
| `sources` | domain, platform |
| `store` | domain, platform |
| `ingestion` | sources, store, athlete, domain, platform |
| `analysis` | athlete, domain, platform (it receives the master as a value; it never opens the store) |
| `dashboard`, `plan` | analysis (the run-folder contract), athlete, domain, platform |
| `web`, `assist` | ops, platform (front-ends like cli; cli starts them and passes in the follow-ups); `web` also fittools (the FIT tools' page, ADR 0051) |
| `ops` | analysis, dashboard, plan, ingestion, athlete, domain, platform, fittools (changes go through the file owners: `athlete/events`, `athlete/config`, `athlete/activity_corrections`, `plan/revise`; a session added by hand is ingested through `ingestion`, ADR 0036; FIT files in `fit/` through `fittools`, ADR 0051) |
| `fittools` | domain, platform (imported by `cli`, `web` and `ops`: a toolkit for files the athlete names, ADR 0051) |
| `cli` | everything |

Contexts do not import each other sideways. The exception is the published run-folder contract
(`analysis/runs.py` and the output files), which the dashboard and the plan builder read.

## 4. Rules enforced by `tools/check_architecture.py`

| # | Rule | Why |
|---|---|---|
| 1 | **Layers:** imports follow the table above | keeps the core independent of I/O and the UI |
| 2 | **Acyclic:** no import cycles between modules | cycles make modules impossible to change one at a time |
| 3 | **Completeness:** every package has a row in the table | a new package must be placed deliberately, not drift in |
| 4 | **Purity:** `domain/*` (readiness included), `analysis/compute` and `plan/projection`, `demand`, `periodise`, `library`, `place`, `guard`, `adapt`, `workout`, `strength`, and `fittools/*` but `run` import no I/O module, call no `open()` and read no clock | the maths is testable without files and reproducible for any as-of date |
| 5 | **Output:** only `cli` prints or exits; library code returns or raises `ToolkitError` | use cases are callable from tests, agents and other code |
| 6 | **Ownership:** only `store` uses the raw-data paths; only `athlete/config` reads the config file, and each of the athlete's other files has its one module in `athlete` (`platform/clock` also reads the time zone in `config.json` and the trips' in `events.csv`) | one owner per file set, so a format change touches one module |
| 7 | **Bootstrap:** no `sys.path` changes inside the package | imports resolve the same way everywhere |
| 8 | **Hygiene:** no unused imports in `trainingload/`, `tests/`, `tools/`, `scripts/` (`# noqa: F401` marks a deliberate re-export) | dead imports hide real dependencies and mislead rule 1 |
| 9 | **Network:** only `connectors` makes outbound connections (`urllib.request`, `http.client`, `socket`, `ssl`, ...); only `web` and `cli/oauth` run a local server | personal data leaves the computer only through a connector, where it is reviewed; nothing else can send it anywhere |
| 10 | **Opt-outs say why:** every `# noqa`, `# nosec` and `# type: ignore` has a reason after its codes or a comment above | an unexplained exception can't be told from a mistake, so it is never revisited |
| 11 | **Clock:** only `platform/clock` reads the date or time (`date.today`, `datetime.now`, ...); everything else takes `today` from its caller | one definition of "today", in the athlete's time zone (ADR 0032), and reproducible runs |
| 12 | **Data folder:** only `cli` calls `paths.default()`; everything else is given a `Paths` | the same code serves any folder: a test's, or another front-end's or athlete's |
| 13 | **Writes:** only `platform/files` opens a file to write; everything else uses `atomic_write`, `write_json`, `write_csv`, `write_text` or `append_line` (the adapters' `trim()` into ingest's scratch folder is exempt) | a write is all or nothing, and the file is readable by its owner only (ADR 0033) |
| 14 | **Analysis runs:** only `analysis` names a run's files (`metrics.json`, `daily_load.csv`, ...); everything else reads a run through `analysis.runs.Run` | the run format has one owner, and its contract test covers every reader (ADR 0034) |
| 15 | **Size:** no function is longer than 120 lines | a long function hides its steps; splitting it early is cheap |

**Waivers.** If a rule must be broken temporarily, add `(rule, module, reason, expiry)` to `WAIVERS`. An expired
waiver fails the check, so exceptions can't become permanent by accident.

## 5. Ports and adapters (sources)

Data comes in through two kinds of port implementation. A **connector** (`connectors/`) fetches raw data from a
service and returns files; a **source adapter** (`sources/`) converts a file into the canonical bundle. They are
separate so that a new way of fetching (an API, an MCP server) reuses an existing adapter, and the extract always
keeps the raw response. Connectors interact with the user only through the `Host` the CLI passes them
(`cli/host.py` in the terminal, a fake in tests), so rule 5 holds and they can be driven by an agent (ADR 0006).
How the terminal looks (marks, sections, tables, the live progress line) lives in `cli/term.py`; lower layers that
take long report through an optional `progress(done, total)` callback the CLI renders, never by printing.

A source adapter is registered in `sources/__init__.py`:

- **JSON adapter:** defines `KEY`, `detect(raw)`, `validate_raw(raw) → (errors, warnings)` and
  `to_canonical(raw, options) → bundle`.
- **File adapter:** defines `KEY`, `EXTENSIONS` and `read(path, options) → (bundle, errors, warnings)`.

The registry runs the canonical validator on every adapter's output, then reduces streams with `domain.metrics`.
Adding a source means one new module and one line in the registry; nothing downstream changes. A test checks
that every registered adapter declares its contract. See SCHEMA.md → Adding an adapter.

## 6. Errors

`platform/errors.py` holds the whole taxonomy:

| Error | Meaning | Example |
|---|---|---|
| `ToolkitError` | the user can fix it; `str(e)` is the message and `e.details` lists the specifics | |
| `ConfigError` | `config.json` is missing or invalid; every problem is listed | `goal.ctl: required number` |
| `DataError` | input data was rejected or is missing | bundle fails validation; extract hash mismatch; no runs yet |

`cli.run()` is the single boundary that turns these into `Error: …` on stderr with exit status 1. Any other
exception is a bug and is shown with its traceback.

## 7. State and data flow

The whole pipeline, from a service to the dashboard. Paths are relative to the data folder. Module names are under `trainingload/`.

```
 ① FETCH                       connectors/ · cli/tl.py · cli/host.py (TerminalHost)
 ┌────────────────────────────────────────────────────────────────────────────────────────────────────────────┐
 │ tl pull garmin · tl refresh       ingestion.service.window(): since = latest activity held − 14 days,      │
 │                                   daily data − 7 days (--full: all history)                                │
 │   garmin (api)      ──▶ Garmin Personal API (tl connect garmin once; key in the keychain) ──▶ same bundle  │
 │   garmin (browser) ──▶ without a key: script run in the signed-in Garmin Connect tab                       │
 │                        ──▶ ~/Downloads/garmin_bundle_*.json (host.wait_for_file, up to 15 min)             │
 │   inbox  (folder)   ──▶ raw/inbox/: files, and unzipped Strava / WHOOP exports (other folders left alone)  │
 │   tl ingest <file>  ──▶ any file or export folder, directly                                                │
 │   strava (api)      ──▶ Strava API: activities + streams (tl connect strava once; tokens in the keychain)  │
 │   google-calendar   ──▶ your calendar's events ──▶ calendar_events.json, to choose from; not ingested      │
 │                                                                                                            │
 │ each pull ──▶ connectors.base.Pulled(path, adapter?, remove_after_ingest) ──▶ ② INGEST, one file at a time │
 │ store.connector_state ──▶ raw/connectors/<key>.json: cursor + run log (saved only after a clean ingest)    │
 └───────────────────────────────────────────────────┬────────────────────────────────────────────────────────┘
                                                     ▼
 ② INGEST                      ingestion.service.ingest() · holds store.lock throughout
 ┌────────────────────────────────────────────────────────────────────────────────────────────────────────────┐
 │ a. cut down   sources.trimmer(): an account export (strava_export, whoop_export) is trimmed into a scratch │
 │               zip of its training files only: no messages, photos, journal (ADR 0016)                      │
 │ b. repeat?    sha256 / source_sha256 / content_sha256 already in the manifest ──▶ AlreadyIngested          │
 │               (an inbox copy is removed, unless that extract is retired)                                   │
 │ c. convert    sources.load(): JSON adapter by detect(raw) (garmin, strava_api), file adapter by extension  │
 │               and claims() (whoop_export, strava_export, file: FIT/TCX/GPX) ──▶ canonical bundle           │
 │               ──▶ domain.schema.validate (the one edge check) ──▶ domain.metrics.derive_activity           │
 │               (streams ──▶ NP, avg power, mean-max power; the samples: ingestion/samples.py)               │
 │ d. cache      store.cache: the bundle, keyed by hash + adapter + options + adapter code version            │
 │ e. file       store.extracts.store ──▶ raw/extracts/<YYYY-MM-DD-HH-MM>_<source>_<method>[_mode][_n]/       │
 │               read-only; manifest.json entry: hashes, counts, coverage, merge result, warnings             │
 │ f. merge      store.master.merge (pure; newest observation wins) ──▶ master.without(tombstones)            │
 │               ──▶ master/ saved with built_from = the manifest state it reflects                           │
 │ any failure after (e): the extract is discarded and the master put back; nothing is half-written           │
 └───────────────────────────────────────────────────┬────────────────────────────────────────────────────────┘
                                                     ▼
 STORED                        store/ (the only package that uses paths.raw; §4 rule 6)
 ┌────────────────────────────────────────────────────────────────────────────────────────────────────────────┐
 │ raw/extracts/<id>/        bundle.json or source.zip/.fit/…   immutable, hashed: the record of what arrived │
 │ raw/manifest.json         one entry per extract; retired flags; tombstones. Each entry also in its extract  │
 │ raw/master/               activities.json (one record per activity per source), hrv/rhr/sleep/weight.csv   │
 │                           (one row per date per source), thresholds.json, master_meta.json   ◀ derived     │
 │ raw/master/streams/       samples per activity, and an index with each one's spread (ADR 0072) ◀ derived    │
 │ raw/cache/                converted bundles                                                   ◀ derived    │
 │                                                                                                            │
 │ lifecycle (tl data): rebuild · verify · retire/restore · forget/unforget · deleted · trim · relabel ·      │
 │ backup. Each is a manifest change, then a rebuild; extracts are never edited (ADR 0008)                    │
 └───────────────────────────────────────────────────┬────────────────────────────────────────────────────────┘
                                                     ▼
 ③ ANALYSE                     analysis.compute (pure) · tl analyse, or tl refresh when something arrived
 ┌────────────────────────────────────────────────────────────────────────────────────────────────────────────┐
 │ in: master/ · config.json · events.csv + event_activities.csv · activity_corrections.csv (athlete)         │
 │                                                                                                            │
 │ domain.combine.dedupe: one record per real session                                                         │
 │   1. fallback_sources (default whoop): dropped where they overlap another source at all; lend nothing      │
 │   2. one session: overlap ≥ 80% of the shorter, same sport group (other groups: start ≤ 10 min apart too)  │
 │   3. source_priority picks the record, then the one with more data; gaps filled from the same sport group  │
 │   4. merged_from keeps every source's uid ──▶ links to Garmin Connect, Strava, …                           │
 │ domain.combine.pick_daily: HRV, resting HR, sleep: one row per date, by source_priority per dataset        │
 │ domain.thresholds: FTP / LTHR / pace as dated series ──▶ domain.load: TSS per session (power, HR, pace,    │
 │   flat-rate estimate) ──▶ daily load ──▶ CTL / ATL / TSB                                                   │
 │ event_results: each event's sessions (linked, race_tag, longest, part, multi) · power curve · EF ·         │
 │   HRV / RHR / sleep baselines                                                                              │
 └───────────────────────────────────────────────────┬────────────────────────────────────────────────────────┘
                                                     ▼
 ④ REPORT AND VIEW             analysis.report · dashboard.build · plan
 ┌────────────────────────────────────────────────────────────────────────────────────────────────────────────┐
 │ analysis/<date> analysis/   versioned run format (analysis/runs.py)                                        │
 │   activities.csv, event_activities.csv, events.csv, daily_load.csv, weekly_summary.csv, hrv/rhr/sleep.csv, │
 │   power_curve.csv, ef.csv, metrics.json, run_meta.json (versions, extracts used), config_used.json,        │
 │   summary.md, dashboard.html                                                                               │
 │ dashboard.build ──▶ dashboard.html (a copy of the latest run's page, offline; readiness from               │
 │   domain.readiness, which tl plan adapt also reads)                                                        │
 │ plans/<date> plan/ ──▶ plan.projection (pure) ──▶ plan_schedule.csv ──▶ read by the dashboard              │
 │ tl status: manifest + connector run logs + latest run ──▶ freshness, readiness, health, next step          │
 │ tl prune: old runs (keeps recent ones, one a month, any with notes or a plan)                              │
 └────────────────────────────────────────────────────────────────────────────────────────────────────────────┘
```

Where a decision is made decides what it costs to change it. What *arrived* is fixed at ingest (extracts never
change). Which record *represents* a session or a night is decided at analysis time from config, so changing
`source_priority` or `fallback_sources` needs only a new `tl analyse`, never a re-pull. A new adapter or a change
to one needs `tl data rebuild` (the cache misses, so every extract is converted again).

- `store.master.merge(master, bundle, extract_id, observed)` returns a **new** `Master` and leaves its input
  unchanged. Ingest and rebuild share this one definition of how data accumulates. Competing values are ordered by
  when they were observed (`schema.observed_at`), not by ingest order, so rebuild is independent of manifest order
  (ADR 0007).
- The master's `master_meta.json` records the manifest state it reflects (`built_from`); `master.load()` refuses a
  master out of step with the manifest, so a crash between the two writes is caught, not silently built upon.
- Thresholds are dated series (`domain/thresholds.py`, pure): config history > fixed config > source snapshots >
  opt-in estimates > back-fill. `analysis.compute` looks up each session's values on its day and counts the basis
  used (`metrics.json → thresholds.scored_with`) (ADR 0009).
- The run folder is a versioned contract (`analysis/runs.py`: `RUN_FORMAT`, `COLUMNS`, `METRICS_KEYS`). `report.py`
  writes from those constants and `dashboard.read_run()` calls `runs.check()` first, so a run it can't read is a
  clear error, not a KeyError.
- Connectors keep state between pulls in `ctx.state`; `store/connector_state.py` persists it (only after a fully
  successful ingest, never anything credential-like) with a bounded log of each connector's runs. `tl status`
  shows a health report from those logs, the manifest and the latest run (ADR 0010): `ingestion/health.py` looks at the
  data and its pulls, `ops/health.py` adds your files and the analysis, so any front-end can ask for it.
- Lifecycle (ADR 0008): extracts are never edited or deleted. `retire` (per extract) and `forget` (per activity,
  as manifest tombstones) are manifest changes applied by rebuild; `service._change_manifest` saves the manifest,
  rebuilds, and puts the manifest back if the rebuild fails. `built_from` pins the active extracts and tombstones.
- `store/lock.py`: ingest and rebuild hold an OS file lock on the data folder, and `master.load()` takes it briefly,
  so concurrent `tl` processes take turns and never read a half-finished ingest. Released by the OS on a crash.
- `platform/lock.py` is that lock's mechanism. The operations layer holds a second one, on `.tl-changes.lock` in the
  project folder, while a change is written (`ops.changes`), so `tl`, `tl serve` and `tl mcp` take turns too.
- `connectors/net.py` is how the API connectors make requests: redirects are followed, but credentials go only to
  the host they were meant for, over https.
- All file writes in `store` are atomic (write to a temp file, then rename). If an ingest fails after its extract
  is filed, the extract is removed and the master restored, so the manifest never misses a stored file.
- `store/cache.py` keeps each extract's converted bundle, keyed by the extract hash, adapter, options and
  `sources.code_version(adapter)`, so `rebuild` reuses conversions until the conversion code changes. The version is
  per adapter: a hash of the adapter, every toolkit module it imports (found by reading the imports), the registry
  and the schema and stream metrics, so changing one adapter re-reads only its own extracts. Like the master, it is
  derived and safe to delete. `rebuild` prunes entries it didn't use.
- `platform/parallel.py` runs CPU-bound conversions in worker processes, results in input order (ADR 0023):
  a Strava export's activity files, and the extracts `rebuild` has to convert again. The merge into the master is
  never parallel; it runs in manifest order.
- `schema.validate()` is the single edge check for everything that reaches the master: activities, daily rows,
  thresholds and the `meta` fields that name files. Extracts are immutable, so a bad value let in here would come
  back on every rebuild.

## 8. Testability

- **Tests:** `python3 -m unittest discover -s tests -t .`. They use the standard library only (a
  few drive Chrome or Node where installed, and are skipped otherwise) and need no personal data. The whole suite takes
  several minutes; run a module by itself while working (`python3 -m unittest tests.test_events`).
- **Pure functions take values**, so most tests need no files at all. Use cases take a `Paths`, and tests point it
  at a temporary root (`tests/helpers.TempRoot`).
- **Fixtures are built in code, not checked in:** `tests/helpers.fit_file()` encodes FIT bytes, and bundles are
  dicts. The tests show exactly what each input contains.
- **Each fix comes with a test that failed before the fix** *(review)*.
- **Golden output** (`tests/test_golden.py`) runs a fixed synthetic history through compute → report → dashboard
  and compares every data file and the dashboard payload with `tests/golden/`. An intended output change is made
  by regenerating it (`UPDATE_GOLDEN=1`), reviewing the diff and bumping the version.
- **Refactors are verified by output:** rebuild the master and re-run an analysis on a scratch copy of real data,
  then compare the files byte for byte with the previous code's output (RUNBOOK → Change management).

## 9. Governance

| Practice | Where |
|---|---|
| Fitness functions | `tools/check_architecture.py` and `tests/`, both run in CI |
| Static checks | lint (ruff), types (mypy), code security scan (bandit, CodeQL), dependency vulnerabilities (pip-audit, Dependabot alerts), secrets (gitleaks over the history; GitHub push protection before a push lands); CI on every push and weekly, settings in `pyproject.toml` |
| Decisions | `docs/adr/NNNN-title.md`: context, decision, consequences. Supersede an ADR; never edit an accepted one |
| Behaviour changes | `CHANGELOG.md` with a component version bump (RUNBOOK → Change management) |
| Conformance checklist for a change *(review)* | see below |
| Review of this document | when a rule is waived twice, or a new context is added |

### Conformance checklist (before committing)

- [ ] `python3 tools/check_architecture.py` passes, the tests pass, and so do the static checks (README → Development).
- [ ] New logic sits in the right layer: maths in `domain`, file access in `store` or `report`, printing in `cli`.
- [ ] Any new package has a row in `ALLOWED`, and any waiver has a reason and an expiry.
- [ ] A fix comes with a test that failed before it.
- [ ] Output formats unchanged, or the change has a version bump and a CHANGELOG entry.
- [ ] A significant or hard-to-reverse decision has an ADR.

### Not adopted from the source principles (and why)

| Principle | Status here |
|---|---|
| Statelessness, horizontal scale, service ports | Not applicable: a local, single-user tool whose state is files by design |
| Structured logging | Deferred: the CLI's output *is* the log; the manifest and `run_meta.json` hold provenance |
| Tech Radar, quarterly review | Too heavy for a one-maintainer tool; the "Review of this document" triggers above replace it |
| dependency-cruiser | Same idea, in Python: `tools/check_architecture.py` (stdlib `ast`) |

## Document history

| Version | Date | Change |
|---|---|---|
| 1.39 | 2026-12-30 | `domain/heart.py` (pure): a session's heart rate second by second, measured into the sample store's index and used by `load.tss_for`; ADR 0115 |
| 1.38 | 2026-12-27 | A race's details and routes: `athlete/race_details.py` (pure), `athlete/routes.py` owns `routes/`, `page/js/race.js`; ADR 0113 |
| 1.37 | 2026-12-27 | A Mac, Windows and Linux alike: `platform/windows.py`, `cli/schedulers.py` (launchd, systemd, Task Scheduler), `cli/scheduled.py`; ADR 0112 |
| 1.0 | 2026-12-06 | First version: `trainingload` package, dependency law, fitness functions, ADRs 0001–0004 |
| 1.1 | 2026-12-06 | After the first standard review: rule 8 (hygiene), edge validation of daily rows/thresholds/meta, conversion cache, golden-output test, ADR 0005 |
| 1.2 | 2026-12-07 | `connectors` package and the `tl` command; ADR 0006 |
| 1.3 | 2026-12-07 | Store consistency: observation-ordered merge, manifest-state check, store lock; master schema 4; ADR 0007 |
| 1.4 | 2026-12-07 | Extract lifecycle: retire/restore, forget/unforget (tombstones), deletions at the source; ADR 0008 |
| 1.5 | 2026-12-07 | Dated thresholds (`domain/thresholds.py`) and the versioned run format (`analysis/runs.py`); ADR 0009 |
| 1.6 | 2026-12-07 | Connector state and run log (`store/connector_state.py`), pipeline health in `tl status`; ADR 0010. Stream store proposed (ADR 0011) |
| 1.8 | 2026-12-07 | §7: the end-to-end pipeline diagram (fetch, ingest, store, analyse, report). Export trimming (ADR 0016), WHOOP adapter, fallback sources, labelled extract names |
| 1.13 | 2026-12-16 | Export: `domain/dictionary.py` (pure), `ingestion/takeout.py`, `ops/export.py`; `files.private_zip`; ADR 0045 |
| 1.14 | 2026-12-17 | `athlete`, a package for the athlete's own files, out of `platform`; `connectors`, `sources` and `store` may not import it; ADR 0047. Health checks out of the CLI: `ops/health.py`, `ingestion/health.py`. Rule 15 (function size); the toolkit is an installable package |
| 1.15 | 2026-12-22 | The clock reads trips' time zones from `events.csv` (ADR 0065); `athlete/availability.py` owns `availability.csv` (ADR 0064); `fittools/compare` is held to rule 4. The document checked against the code |
| 1.20 | 2026-12-25 | Long rides: `domain/durability.py` (pure), measured by `ingestion/samples.py` into the sample store's index; `page/js/durability.js`; ADR 0086 |
| 1.21 | 2026-12-25 | Injury history: `athlete/injuries.py` owns `injuries.csv`, `ops/injuries.py`, `cli/injuries.py`, `page/js/injuries.js`; ADR 0087 |
| 1.22 | 2026-12-25 | Training blocks (`page/js/blocks.js`, ADR 0088); heat and efficiency (`domain/heat.py`, `ef.csv` → `avg_temp_c`, `ef_cool`, ADR 0089) |
| 1.23 | 2026-12-25 | Time in the heat (`heat.csv`, `metrics.json → heat`, `page/js/heat.js`) and `expected_temp_c` in `events.csv`; ADR 0090 |
| 1.24 | 2026-12-25 | `domain/graded.py`: a run's normalised, hill-adjusted pace, measured into the sample store's index and used by `load.tss_for`; ADR 0091 |
| 1.25 | 2026-12-25 | Activity fields `rated_effort` and `rated_feel`, read by `connectors/garmin_api.py` from each recent activity; ADR 0092 |
| 1.26 | 2026-12-25 | A threshold's preview scores the sessions both ways: `compute.scored`, `effect.rescored`, `ingestion/samples.recorded`; ADR 0093 |
| 1.40 | 2026-12-31 | Alcohol log: `athlete/alcohol.py` owns `alcohol.csv`, `domain/alcohol.py` (pure: the line beside a signal that is off), `ops/alcohol.py`, `cli/alcohol.py`, `page/js/alcohol.js`; ADR 0116 |
| 1.35 | 2026-12-26 | `domain/platforms.py` (pure): source names, and which device a week's readings are from; ADR 0102 |
| 1.36 | 2026-12-26 | `cli/setup.py`, `ops/setup.py` and `analysis/starting.py` (pure: settings suggested from the sessions held); `web/incoming.py` (files sent from the page), read in the one background job; ADR 0105 |
| 1.34 | 2026-12-26 | `domain/ratings.py` (pure): every platform's effort and feel on one scale, with `rated_source`; ADR 0101 |
| 1.36 | 2026-12-27 | `ops/plan.py` split: `ops/plan_sessions.py`, `plan_new.py`, `plan_settings.py`, `plan_revisions.py` and what they share, `plan_base.py`; ADR 0109 |
| 1.35 | 2026-12-27 | `ops/plan_fields.py`: what each plan operation takes, from which the command line's options and the assistant's tools are made; ADR 0108 |
| 1.34 | 2026-12-27 | A daily refresh by launchd: `cli/schedule.py`, which owns `.tl-schedule.json` in the data folder; ADR 0107 |
| 1.33 | 2026-12-25 | `ops/planned_targets.py`: a session's written targets follow a threshold or its zones; ADR 0100 |
| 1.32 | 2026-12-25 | Thresholds in doubt after a break: `domain/threshold_breaks.py`, `temporary` in `thresholds.history`; ADR 0099 |
| 1.31 | 2026-12-25 | Suggested thresholds: `domain/threshold_hints.py`, a measure in the sample index, among the actions; ADR 0098 |
| 1.30 | 2026-12-25 | Reading a lab's report: `platform/ocr.py`, `domain/lab_report.py`, `ops/lab_report.py`, `/api/lab/read`; ADR 0097 |
| 1.29 | 2026-12-25 | Lab tests: `athlete/lab_tests.py` (`lab_tests.csv`), `ops/lab_tests.py`, `cli/lab.py`, `page/js/lab.js`; ADR 0096 |
| 1.28 | 2026-12-25 | Zones by a method you choose: `domain/zone_methods.py`, `ops/zones.py`; ADR 0095 |
| 1.27 | 2026-12-25 | Connecting services on the page: `cli/connections.py`, handed to `web/server.py` by `cli/serve.py`; `page/js/connections.js`; ADR 0094 |
| 1.19 | 2026-12-24 | The dashboard's tiles and the athlete's own layout: `page/js/layout.js`, `athlete/dashboard_layout.py` owns `dashboard_layout.json`, `ops/layout.py`; ADR 0085 |
| 1.18 | 2026-12-23 | Refresh and intervals on the page: `web/refresh.py` (one background job, its work handed in by `cli/serve.py`), `domain/intervals.py` (pure), `ops/queries.intervals`; ADR 0078 |
| 1.17 | 2026-12-23 | Old data reviewed on the page: `domain/checks.source_ftp` and `domain/load.effect` (pure), `analysis/effect.py`, `ops/scoring.py`; ADR 0077 |
| 1.16 | 2026-12-23 | The athlete's own calendar: `domain/calendar_events.py` (pure: keys, changes, marks), `connectors/google_calendar.py`, `athlete/personal_calendar.py` owns `calendar_events.json` and `calendar_choices.csv`, `ops/personal_calendar.py`; ADR 0076 |
| 1.12 | 2026-12-16 | Data checks: `domain/checks.py` (pure), `ops/checks.py`; `athlete/data_reviews.py` owns `data_reviews.csv`; ADR 0044 |
| 1.11 | 2026-12-15 | `ops` may use `ingestion` (a session added by hand is an extract); `athlete/activity_corrections.py` owns `activity_corrections.csv`; ADR 0036 |
| 1.10 | 2026-12-13 | Rule 14 (`analysis.runs.Run`, the one run reader); `ops/pending.py` (changes waiting for a yes, for every front-end) and the result contract; `plan/workout.py`; `ingestion/lifecycle.py`, `connectors/garmin_parse.py`, `athlete/event_links.py`; ADRs 0032–0034 |
| 1.9 | 2026-12-13 | `ops` package: the operations layer every front-end calls to change events, thresholds and the plan; `web` package: `tl serve`; `assist` package: tools for AI assistants over MCP; ADRs 0028, 0029 |
| 1.7 | 2026-12-07 | Backup (`ingestion/backup.py`, members from `store` and `athlete.config`), run pruning (`analysis/runs.py`), plan builder checks the run format; ADR 0012 |
