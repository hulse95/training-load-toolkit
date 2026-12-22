# 0068 · Workouts written as text

**Status:** Accepted (2026-12-22). Builds on [0034](0034-steps-run-reader-pending-result-contract.md).

## Context
Sessions have had structured steps since ADR 0034, but only the builder's library could make them: an interval session
added by hand was a name, hours and a guessed TSS, with nothing in the calendar and no zone minutes for the builder to count.

## Decision
- `plan/workout.parse` reads steps as people write them: `15m z2, 4x(8m 95-100% / 4m z1), 10m z1`. A step is a time and a target:
  a zone, a share of FTP or threshold speed, watts (rides), a pace (runs) or a word such as *easy*. Watts and paces are stored as
  shares of the threshold, so they follow it like the library's. What can't be read is refused with the part named, never guessed.
  `workout.text` writes steps the same way, so any session can be edited as text.
- `tl plan add|edit --workout`, the *Workout* field in the session forms (with buttons for the usual parts) and the assistant's
  `workout` argument use it. Time, TSS, zone minutes, a name (*Threshold 4x8 min*) and whether it is a key session come from the
  steps: 8 min or more at threshold and above, 5 min above that, or 20 min of tempo. A name, TSS and key given win; hours are
  refused with a workout, which has its own.

## Consequences
- The text is input only: `sessions.csv` keeps the JSON steps, and a workout is pinned as any edit is.
- A form fetches the current steps when it opens (`info/workouts`), so the page doesn't carry them.
