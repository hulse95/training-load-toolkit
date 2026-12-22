# 0036 · Activities are corrected in a file the athlete owns, applied by the analysis; sessions a device never recorded are added as manual extracts

**Status:** Accepted (2026-12-15). Builds on [0001](0001-immutable-extracts-derived-master.md) and
[0008](0008-extract-lifecycle.md) (extracts are never edited; corrections are records), follows
[0015](0015-event-keys-and-links.md) (a user-owned table keyed by uid) and [0028](0028-operations-layer.md) (one
operations layer, previewed changes). Takes up the follow-up left by [0035](0035-strength-sessions.md) (done strength
sessions and their load).

Amended 2026-12-22: the time zone it was in can be corrected too (`timezone`), as the source's UTC start is kept and only its
clock time is worked out again.

## Context
Plans, events, thresholds and strength maxes can all be created, changed and removed from every front-end. Activities
can't. What a source says about a session is final, apart from hiding the session entirely (`tl data forget`):

- **A wrong sport.** A strength session saved as "other" or "cardio", a hike saved as a ride, a turbo session saved as
  an outdoor ride. The sport picks the group, the thresholds that score it, the volume bar it counts towards, the EF
  trend, and whether `tl plan adapt` matches it to a planned session (matching requires the same sport). A wrong sport
  makes a done session look missed and an extra one look added.
- **A wrong or missing load.** A strength session scores a flat rate; heart rate badly underestimates it (0035). A ride
  with a faulty power meter scores from bad power. A session without heart rate or power falls back to the flat rate.
  The athlete knows better, but can't say so.
- **A race the source didn't tag**, or tagged when it wasn't one. Events prefer race-tagged sessions (0014).
- **A session the device never recorded**: strength done without starting the watch, a run with a flat battery. The
  athlete does strength this way today, so every planned strength session counts as missed (0035 → Consequences), and
  its load never reaches CTL.

Some of these can be fixed at the source (re-type the activity in Garmin Connect, then pull it again), but not all:
Strava exports are snapshots, a WHOOP export can't be edited, and a source has no notion of the toolkit's own sport
groups. A fix also shouldn't be lost when the athlete moves to another source, or when an old export is ingested again.

## Decision
- **Corrections are records, not edits.** Extracts and the master stay exactly what the sources said (0001, 0007): a
  rebuild from extracts gives the same master as before. A correction is the athlete's statement about one activity,
  stored beside the data like `event_activities.csv`, not inside it.
- **`activity_corrections.csv` in the project folder,** owned by `platform/activity_corrections.py` (the only module
  that reads or writes it; `paths.activity_corrections_file`, enforced by `tools/check_architecture.py`). One row per
  activity: `uid`, then one column per correctable field, empty meaning "as the source says", then `note` and `at`.
  Included in `tl data backup`; readable and editable by hand, with problems reported by line (as `events.csv`).
- **What can be corrected:**

  | Field | Values | Effect |
  |---|---|---|
  | `sport` | a canonical sport (SCHEMA → Sports) | The group, scoring chain, volume bar, EF trend, plan matching. The source's own value stays in `sport_raw`. |
  | `tss` | a number, or `rpe:<0–10>` | Replaces the scoring chain. `rpe:7` scores working time × the RPE→intensity table of 0035, the same scale as planned strength. The method is `manual` or `rpe`. |
  | `race` | `yes` / `no` | Overrides the source's race flag, for event matching and suggestions (0014). |
  | `name` | text | Shown in the dashboard and runs; changes nothing else. |

  The RPE→intensity table moves from `plan/strength.py` to `domain/load.py`, since analysis may not import `plan`
  (ADR 0003); the plan reads it from there, and planned strength TSS is unchanged.

  Not correctable: times, duration, distance, heart rate, power and the samples. Those are measurements; a bad one
  is fixed at the source, or the activity is forgotten (`tl data forget`). Allowing them would let a correction
  silently rewrite measured history.
- **The analysis applies corrections, before anything else reads the activities.** `compute.analyse` overlays them
  on the master's activities **before cross-source dedupe**, so a corrected sport also corrects which records count as
  the same session (dedupe compares sport groups; SCHEMA → Several sources at once). The resulting rules:
  - A correction on a uid that dedupe merges into another activity applies to the kept activity, the way a link to
    a merged duplicate finds its activity (0015). If two merged records carry different corrections, the kept
    record's own correction wins, and `tl status` reports the conflict.
  - A correction to a uid the master doesn't have (forgotten, not ingested yet, a typo) is kept, reported by
    `tl status` and the run's `summary.md`, and left out; it never stops an analysis.
  - When the source later says the same thing as a correction (the athlete re-typed it in Garmin too), the
    correction is redundant: `tl status` says so (`info`), and it can be removed.
  - The run's `activities.csv` gains a `corrected` column (the fields corrected, e.g. `sport tss`) and the method
    `manual` or `rpe`; `ANALYSIS_VERSION` is bumped. The dashboard tags corrected sessions and says in the tag's
    tooltip which fields were corrected.
- **Sessions with no recording are manual extracts.** `tl activities add <date> --sport strength --minutes 45
  [--rpe 7 | --tss 40] [--name …]` writes a one-activity bundle with source `manual` and ingests it through the
  ordinary path. Everything existing then applies unchanged: the extract is immutable and in the manifest, rebuild
  reproduces it, `tl data forget manual:<id>` removes it (and `unforget` brings it back), and backup includes it. Its
  uid is `manual:<date>-<HHMM>` (`-2`, `-3` for another at the same time). It is a canonical bundle, so it needs no
  adapter; `ops` gains `ingestion` among the packages it may use, to ingest it. Load comes from the RPE or TSS given, or the flat rate if neither. A manual session
  overlapping a recorded one by 80% is merged like any other source, with `manual` last in `source_priority` unless
  the athlete puts it elsewhere.
- **One operations layer, previewed first (0028):**
  - `ops/activities.py`: `list` (recent activities with uid, sport, load, method, and any correction), `@changes
    correct(uid, fields, note)`, `@changes uncorrect(uid, fields=None)`, `@changes add(...)`. Each previews, warns
    (the session is part of an event, matched to a planned session, or the sport moves it to another group), and
    writes on `--apply`, re-running the analysis. Every write goes to the change log (0032).
  - The CLI: `tl activities [--days 30] [--json]`, `tl activities correct <uid> --sport strength --rpe 7 --note …`,
    `tl activities uncorrect <uid> [--field sport]`, `tl activities add …`. A uid can be given as
    `<date>[#n]` (the nth activity that day), resolved and echoed in the preview.
  - The assistant: `propose_correct_activity`, `propose_add_activity` (assistant version bumped).
  - The dashboard under `tl serve`: *Correct* on a session in the activity table and day panel; *Add a session* on a
    day.
  - Undo is `uncorrect` (corrections) and `forget` (manual activities); both are themselves reversible.

## Options considered
- **Edit the master.** The simplest change, but a rebuild would silently undo every correction, and the master would
  no longer be a function of the extracts (0001, 0007).
- **Corrections as manifest records, like tombstones.** Tombstones belong there because they change which data
  exists. A correction is an opinion about data that exists, and the athlete should be able to read and edit it; the
  manifest isn't for hand-editing. A separate file also keeps the master's `built_from` digest independent of
  corrections, so correcting a sport doesn't force a rebuild.
- **Apply corrections at rebuild, into the master.** It would keep the analysis unaware of them, but every
  correction would need a rebuild under the store lock, and the master would no longer say what the sources said.
  Applying them in the analysis is one overlay in one place and cheap to change.
- **Fix it at the source only.** Right when possible, and `tl status` will say when a correction has become
  redundant, but exports can't be edited and a source switch would lose the fix.
- **Correct measured fields too** (a wrong distance, a power spike). Measurements belong to the source; letting
  corrections rewrite them blurs what was recorded. Forget the activity, or fix it at the source and pull it again.
- **A "done" mark on a planned session instead of a manual activity.** `plan_matches.csv` could mark a session done
  with no activity, but its load would never reach CTL, and a session done outside any plan couldn't be recorded.
  A manual extract feeds both.
- **A `sport_groups` setting instead** (it already exists): it moves a whole sport into another group for every
  activity. It is the right tool for "treat all yoga as low", not for one mislabelled session.

## Consequences
- A mislabelled or under-scored session is one previewed, reversible command (or one form on the dashboard), and
  the reason is kept in `note` and the change log.
- Strength done without a recording counts: `tl activities add` with an RPE gives it a load on the same scale as the
  plan's, and `tl plan adapt` matches it, which closes 0035's open point about strength counting as missed.
- Scoring a recorded strength activity by RPE is now the athlete's choice per session (`--rpe`); a default (every
  strength activity matched to a planned one takes its planned RPE) is left for later, once corrections show how
  far the flat rate is off.
- Analysis outputs change only for corrected or manual sessions. A data folder with no corrections and no manual
  activities analyses to the same numbers as before: the golden run gains only the empty `corrected` column, and
  `metrics.json` gains `corrections` and the new methods' counts only when they are used.
- New: `platform/activity_corrections.py`, the RPE table in `domain/load.py`, `ops/activities.py`, the `manual`
  source (a one-activity canonical bundle), the activity fields `rpe` and `manual_tss`, `tl activities`, the assistant tools, the dashboard forms, a `corrected` column and
  the `manual`/`rpe` methods in the run's `activities.csv`. SCHEMA (the file and the `manual` source), README
  (correcting and adding activities), RUNBOOK (methods) and CLAUDE.md (the agent's table) are updated.
- Tests: corrections survive a rebuild; a corrected sport changes dedupe, scoring, volume and plan matching; a
  correction to a merged duplicate applies to the kept activity; an unknown uid is reported and ignored; an RPE scores
  as 0035 does; a manual activity can be forgotten and unforgotten; no corrections give the golden run.
