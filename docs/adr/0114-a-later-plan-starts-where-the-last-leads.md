# 0114: A later plan starts where the one before it leads

**Status:** accepted. Extends [0024](0024-event-anchored-plan-generation.md) and [0063](0063-one-plan-at-a-time-and-a-rebuild-from-now.md).

## Context
A plan starts from the fitness of the latest analysis. The days between that and the plan's start counted as rest, right for a gap of a
few days. For a plan that follows another, weeks ahead, it meant months of rest: it began from almost no fitness, with short sessions.

## Decision
- Each day before the start belongs to the plan that holds it (the newest dated on or before it). Its sessions count as if done, in CTL
  and ATL, in the last four weeks' hours and in the longest session of the last 30 days.
- A day no plan holds is still rest. `gap_days` in `plan_meta.json` counts those.
- When more than six days are taken as planned, `tl plan new` says so with the CTL it starts from: it holds only if the sessions are done,
  so such a plan is best rebuilt when it is near.
