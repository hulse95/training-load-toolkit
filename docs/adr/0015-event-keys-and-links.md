# 0015 · Events have permanent ids; event_activities.csv links them to activities

**Status:** Accepted (2026-12-07). Extends [0014](0014-events-csv.md).

## Context
ADR 0014 gave events no key of their own: an event was known by its start date and name, so renaming or re-dating
one silently made it a different event. Which activities an event was lived in one cell of the run's `events.csv`
(`act_uids`, space-separated, merged duplicates included), and the only way to set it was the automatic match. When
that match was wrong (a race recorded twice, as whole legs and as checkpoint segments), the only fix was to hide
activities from the whole analysis. The dashboard could not link a race to its activities.

## Decision
- **Every event has an `id`,** the first column of `events.csv`. A row without one gets `ev-` and a hash of its
  start date and name: the same every time, so derived ids are stable until written. `tl events` and every analysis
  write them into the file, and from then on the id stays when the event is renamed or re-dated. Users may choose
  their own (letters, digits, `- _ .`); a repeated id is a problem reported by line, like any other. Old config
  `events` and `markers` get the same derived id, and keep it when imported.
- **`event_activities.csv` in the project folder** is the link table the user owns: one row per `(event_id, uid)`
  pair, plus a note. `uid` is the activity's key in the master (`garmin:123`); a uid of a duplicate merged into
  another activity finds that activity. An event with links has exactly those sessions; without, the analysis
  matches them as before (ADR 0014). Any event type can have links (a test, a camp). Repeated pairs count once.
  Links to an id no event has, or to a uid the analysis doesn't have (forgotten, not ingested), are reported by
  `tl status` and the run's `summary.md` and left out; they never stop an analysis. Owned by `platform/events.py`
  (`paths.event_links_file`, enforced by `tools/check_architecture.py`); `tl events link|unlink` edit it and check
  that the event and the activities exist. Included in `tl data backup`.
- **A run writes three related tables** (Analysis 3.11, all optional in the run contract):
  `events.csv` keyed by `id` (`act_uids` removed), `activities.csv` (every session analysed, keyed by `uid`, with its
  TSS, method and `source_ids`), and `event_activities.csv` (`event_id`, `uid`, `matched_by`: `linked`, `race_tag`,
  `longest`, `part` or `multi`). The totals in `events.csv` are derived from the pairs. `recent_activities.csv`
  stays as it was, for readers of the run format.
- **The dashboard joins them by key.** A race's time links to the activity in Garmin Connect (or Strava) when it was
  one session; with several, it opens a list of them, each with its links and how it was matched. A 3.10 run's
  `act_uids` still work, with links only.

## Consequences
- An event can be renamed, re-dated or re-typed without losing its links or its history in runs.
- A wrong match is fixed by saying which activities the event was, not by hiding activities from the analysis.
- Each run holds a full per-session table (about 0.5 MB for 3,000 sessions), which later features can join to.
- Tests: `tests/test_events.py` (ids, links, the commands and the run's tables); the golden run includes all three.
