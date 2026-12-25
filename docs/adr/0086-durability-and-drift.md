# 0086 · Durability and heart-rate drift of long rides

**Status:** Accepted (2026-12-25). Builds on [0072](0072-time-in-zones-and-the-sample-store.md).

## Context
The power curve says what an athlete can do, not whether they still can after hours of riding, which is what decides a long
event. Aerobic efficiency gives a ride one number, so it can't show the heart rate climbing towards the end.

## Decision
- **Durability is the best 5 and 20 minutes started after 1,500 kJ, beside the best started before 1,000 kJ**, each over 90
  days. By work rather than time, as an easy hour tires nobody. The fresh side counts every ride, as a test is often a short
  one; the tired side needs three rides that went far enough, or nothing is said.
- **Drift is how much less normalised power a heartbeat gives in the second half**, after a 10-minute warm-up, standing
  still left out. It is judged only where the halves' power is within 10%: easing off lowers power faster than heart rate, and
  would look like drift. The page shows the middle value of 90 days, as one ride says little.
- **Rides of 75 minutes or more with measured power only.** Running power is on another scale, and pace changes with the hills.
- **Measured once per recording, kept in the sample store's index** with a version of its own, so a new definition is measured
  from the store and no import is read again. `durability.csv` has a row per ride.
- **Shown, not acted on.** Neither changes the plan, the readiness verdict or any threshold.

## Consequences
- Both depend on the efforts made: an athlete who never goes hard late looks less durable than they are, and the page says so.
- Heat, drink and stops raise drift too. It isn't corrected for temperature, which many recordings lack.
- The first analysis after an update measures the whole history once.
