# 0014 · Races and other events live in events.csv; the analysis matches past races to their sessions

**Status:** Accepted (2026-12-07). Event ids and the event–activity link table: [0015](0015-event-keys-and-links.md), which replaces `act_uids` below. Planning to a race date: [0024](0024-event-anchored-plan-generation.md), which supersedes the plan-builder clause below.

## Context
Events lived in `config.json` in two lists: `events` (shaded spans, kind `block` or `medical`) and `markers`
(labelled dates on the fitness chart). Neither could say a race's priority, distance, target or result, so a 600-TSS
day from an ultra looked like any other spike, and there was nowhere to record what the training is for. Race
history can be long, and JSON is a poor place to keep a table the user maintains by hand. Separately, Garmin tags
some activities as races (its event type), and Strava's workout type does the same, but the canonical schema
dropped the tag.

## Decision
- **One file, `events.csv`, at the top of the project folder.** One row per event: every race is an event, but not
  every event is a race. Only `name`, `start` and `type` are required; `end`, `priority` (A/B/C, as in
  TrainingPeaks), `sport`, `distance_km`, `elevation_m`, `target`, `result`, `status` (finished/dnf/dns) and
  `notes` are optional. Types: race, camp, block, travel, illness, injury, medical, test, other. Columns the toolkit
  doesn't know are kept and ignored, so the user can add their own.
- **`platform/events.py` owns the file**, as `platform/config.py` owns `config.json`: only it reads or writes
  `paths.events_file` (enforced by `tools/check_architecture.py`). It validates every row at load and reports all
  problems together, with line numbers. Dates must be `YYYY-MM-DD`: a spreadsheet's local date format is
  ambiguous, so the message says to format the column as text.
- **`config.load` merges it in.** `cfg["calendar"]` is every event (events.csv first, then `config.json`'s legacy
  `events` and `markers` that events.csv doesn't already have, matched by start date and name). `cfg["events"]` and
  `cfg["markers"]` become views of the calendar, so the charts and metrics written for the old keys keep working. A
  broken events.csv stops an analysis with a clear error, but not a pull, and `tl status` warns about it.
- **The legacy keys keep working.** `tl events import` copies them into events.csv (markers come in as type
  `other`, for the user to mark races and tests) and never edits `config.json`. `tl status` says when they're still
  there.
- **The analysis matches past races to sessions** (`compute.race_sessions`): sessions on the race's dates and in its
  sport. Sessions the source tags as a race win. Otherwise the longest session counts, with any at least 20% of
  its length in the same sport, so a 100-mile run split in two by a flat watch counts whole and a warm-up doesn't.
  No sport given: the longest session's sport. `multi`: every leg of 10 minutes or more. DNS: none. Every started
  event also gets the form going in (CTL and ATL the day before, TSB on the day).
- **A run writes `events.csv`** (the user's columns plus `days_to_go`, `ctl_before`, `atl_before`, `tsb_before`
  and the matched sessions' count, hours, km, climb, TSS and uids). It is an optional file in the run-format
  contract, so older runs stay readable and the dashboard falls back to their `config_used.json`.
  `metrics.json → races` gives the next race, the next A race, counts, and sessions tagged as races that no race
  event covers (suggestions: never added automatically).
- **Canonical schema: an optional `race` field** (true when the source marks the activity as a race). Additive, so
  `CANONICAL_SCHEMA` stays 2; `tl data rebuild` fills it in for history already held.
- **The goal stays a CTL number.** Races sit alongside it: the dashboard shows the plan's projected CTL for race
  day, but the plan builder doesn't plan to a race date (a possible later step).

## Consequences
- Races, camps, illness and tests are one table the user can keep in a spreadsheet. Ultra days have a label on the
  fitness chart, and the Races and events table shows each race's real time, TSS and form going in.
- `events.csv` is the user's own data: git-ignored by the whitelist, and included in `tl data backup`.
- Tests: `tests/test_events.py`; the golden history includes races (`tests/test_golden.py`).
