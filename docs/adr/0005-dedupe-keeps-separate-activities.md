# 0005 · Cross-source dedupe never collapses one source's separate activities

**Status:** Accepted (2026-12-06; found by the first standard code review)

## Context
`combine.dedupe` groups activities from different sources whose times overlap by 80% or more, transitively, and
kept one record per group. When a watch saved one ride as two files and another source (a FIT export, Strava) held
it as one, the group contained both watch records plus the other source's record. Only one record survived, so the
second watch activity silently vanished: a 2.1 h ride counted as 1.0 h.

## Decision
- A group is represented by **one source**, chosen by its best record: `source_priority`, then most data, then
  longest, then uid.
- **One record per source** (the usual case): keep that record and fill the fields it lacks from the others, as
  before.
- **Several records from the chosen source:** they are different activities, so keep all of them and drop the
  other sources' records. Fill nothing, because one part of a ride can't borrow the whole ride's values.

## Consequences
- The time and load of the session are counted once, from one source, whichever source is preferred.
- On data with one record per source per session, results are unchanged (verified on the reference data).
- `cross_source_merges[].kept` is a list when a group keeps several records.
- Tests: `tests/test_review_fixes.py::SplitRecordings`.
