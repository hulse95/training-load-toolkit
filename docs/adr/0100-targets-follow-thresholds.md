# 0100 · Planned targets follow a threshold

**Status:** Accepted (2026-12-25). Extends what [0095](0095-zones-you-choose.md) does for zones to thresholds.

## Context
A planned session keeps its steps as shares of the threshold, and beside them a text with watts or paces, written when the plan was built.
A new FTP changed the scoring and the zones, but the text stayed as it was until the plan was rebuilt. After a break (0099) that left
the targets as hard as before it, which a temporary value is there to prevent.

## Decision
- **Recording a threshold writes the text of the sessions from today again,** from the same steps, in the same change: previewed as a count, and undone
  with it. Hours, TSS and the sessions themselves stay.
- **Only a text the steps gave** with the thresholds before, or with an earlier one on record, is changed. One written by hand stays.
- **Not for a value that isn't in force today,** nor where the plan has its own working threshold.

## Consequences
- Workouts already sent or exported elsewhere keep their old targets.
- A value that comes from a source (Garmin) by a refresh changes no text: only a recorded one does.
