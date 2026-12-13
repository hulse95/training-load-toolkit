# 0034 · Sessions as steps, one run reader, pending changes for every front-end, a result contract

**Status:** Accepted (2026-12-13). Follows [0033](0033-private-safe-writes-error-codes-layout.md).

## Context
- **A session was stored as text.** The plan builder works with a session's steps (minutes, a zone or a band of
  threshold, a label, repeats), but `sessions.csv` kept only the text rendering, so nothing after the build (export
  to a bike computer or Zwift, scoring a session against what was done, the dashboard) could read the workout
  without parsing English.
- **Run files were opened by name everywhere.** The dashboard, the plan builder, plan adaptation, the queries and
  three CLI commands each joined a run folder with `'metrics.json'` or `'daily_load.csv'` and read it, so the run
  format (ADR 0009) had readers the format's owner couldn't see.
- **Proposals belonged to the assistant only.** A `propose_*` tool's change lasted 30 minutes in a file only
  `apply_change` read: an assistant's proposal made overnight was gone by morning, and neither the terminal nor
  `tl serve` could approve it.
- **Every front-end relied on the shape of an operation's result** (`op`, `summary`, `changes`, `applied`,
  `follow_up`, ...), but that shape was a docstring.
- **Three modules had grown past 500 lines** (`ingestion/service.py`, `connectors/garmin_api.py`,
  `platform/events.py`), and **matplotlib was required** although only the run's PNG charts and the plan's
  projection image use it (the dashboard draws its own).

## Decision
1. **Steps are stored** (`plan/workout.py`, pure): `sessions.csv` has a `steps` column, a compact JSON list of steps
   (`{"m": minutes, "t": "z2" or [lo, hi], "l": label}`, a repeat `{"x": n, "s": [...]}`), written by `tl plan` and
   kept by every change (move, skip, adapt). `structure` stays as the rendering, in the athlete's units. A
   hand-written plan without the column still works (no steps). Plan version 1.10.
2. **One run reader** (`analysis/runs.Run`): `run.metrics`, `run.config`, `run.meta`, `run.as_of`, and
   `run.rows(name)` for a table by name (`daily`, `weekly`, `activities`, `events`, ...); `runs.latest(paths)`.
   Architecture rule 14: only `trainingload.analysis` names a run's files; everything else reads through `Run`. A
   contract test reads every table of a fresh run and checks the columns the format promises.
3. **Pending changes in the operations layer** (`ops/pending.py`), for every front-end: `propose` keeps the request,
   a fingerprint of its preview, its summary, changes and warnings, who proposed it, and until when (36 hours);
   `apply` writes it only if a fresh preview matches, otherwise it returns the new preview under a new id. The
   assistant tools use it; `tl changes pending | apply <id> | discard <id>` and `tl serve`'s `/api/pending` endpoints
   settle what any front-end proposed, and `tl status` mentions what is waiting. Kept in `.tl-pending.json`.
4. **A result contract** (`ops/__init__.py`): `Result`, a TypedDict; `RESULT_SCHEMA`, its JSON Schema, published as
   the MCP `outputSchema` of the change tools (with the error shape); `problems(r)`, which `commands.call` runs on
   every result, so an operation that breaks the contract fails in its own tests. mypy checks the bodies of
   untyped functions in `domain`, `plan` and `ops` (`check_untyped_defs`, `strict_equality`, `warn_return_any`).
5. **Splits:** the lifecycle use cases (retire, restore, forget, unforget, trim) move to `ingestion/lifecycle.py`;
   reading Garmin's responses and FIT files to `connectors/garmin_parse.py`; `event_activities.csv` to
   `platform/event_links.py`, its only reader and writer.
6. **matplotlib is optional.** Without it a run has no PNGs (summary.md says how to add them), a plan has no
   `projected_ctl.png`, and `tl status` mentions it; CI runs the whole suite in a job without it.

## Consequences
- Plans built before 1.10 have no `steps` until built again; everything that reads them treats a blank as "no
  steps". The next build or change writes the column.
- `.tl-proposals.json` is no longer read: a proposal made before this version has to be made again.
- `domain/schema.py` and `domain/metrics.py` are in every adapter's code hash, so they are left out of the stricter
  mypy checks until they change for a real reason: editing them would convert every extract again on the next
  rebuild.
- Nothing in the analysis output changes (analysis version unchanged).
