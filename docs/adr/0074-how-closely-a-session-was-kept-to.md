# 0074 · How closely a session was kept to

**Status:** Accepted (2026-12-22). Builds on [0026](0026-plan-adaptation.md) and [0072](0072-time-in-zones-and-the-sample-store.md).

## Context
The plan calendar ticked a session off once that day's hours in its sport reached 85% of it: 53 minutes and 79 TSS in place
of an easy 30 minutes and 34 TSS got the same ✓ as the session itself. `tl plan adapt` matched activities to sessions its
own, better way, so the two could disagree. And the calendar listed the activity again under the session it was.

## Decision
- **One matching** (`domain/matching.py`), for `tl plan adapt` and the calendar: one activity a session, on its day or a day
  either side, tests and races first, `plan_matches.csv` over all of it.
- **The mark is by TSS** (by time where either has none): ✓ within 85% either way, ↓ under, ↑ over, ✗ missed.
- **The score, 0 to 100%,** is the plain mean of how close the time was, how close the TSS was (half and double are both
  50%), and, for a session with hard steps, how much of its hard minutes were done. More hard minutes than planned take
  nothing off there; the TSS shows them. Hard minutes judged by heart rate are shown but not scored: it lags.
- **A test or race that was one** is ✓ without a score: it ends when it ends.
- **The activity is in a pop-up on the mark,** on hover, or kept open by a click or Enter: planned, done and match for each
  part. It isn't listed beside its session. One done on another day stays on its own day and says which session it was.

## Consequences
- A session recorded in two files is matched to one of them, as in `tl plan adapt`; the other shows as not in the plan.
- What `tl plan adapt` proposes doesn't change: it still goes by done, partial or missed. Whether the score should count
  there can follow once there are weeks of scores to judge it by.
