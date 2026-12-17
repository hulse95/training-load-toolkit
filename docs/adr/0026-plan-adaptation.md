# 0026 · A plan adapts to what was done and to readiness: readiness only subtracts, missed load isn't made up, and changes are proposed before they are applied

**Status:** Accepted (2026-12-11). Builds on [0025](0025-session-library-and-computed-load.md). Moves the readiness
verdict from `dashboard/readiness.py` to `domain/readiness.py` (unchanged), so the plan can use it.

## Context
A plan is written before the weeks it covers. Sessions get missed, extra rides happen, illness comes, and the
readiness verdict says some mornings to back off. Planners that adapt do so in different ways: TrainerRoad re-plans
from completed work, TrainAsONE never makes up missed load, Runna inserts a structured return after time off, and
AI Endurance proposes changes for the athlete to accept. The evidence that HRV-guided training changes outcomes is
weak, and there is none that catching up missed sessions helps, so the safe direction is one-way: adapting may take
load away, never add it. The plan is the athlete's; a tool, or an agent driving it, shouldn't rewrite it silently.

## Decision
- **`tl plan adapt [<folder>] [--apply] [--json]`.** Without `--apply` it only reports: this week against the plan,
  the sessions done, partial, missed or due today, unplanned activities, the proposed changes with reasons, and the
  progression levels. `--apply` copies `sessions.csv`, `plan_schedule.csv`, `plan_meta.json` and
  `progression.json` to `revisions/<as-of>_<n>/` with `changes.json`, then writes the new `sessions.csv` (changed
  rows pinned, `why` starting "Adapted <date>:"), re-projects the schedule, and writes `progression.json`. The
  folder defaults to the plan in force (as the dashboard picks it). Works for generated and manual plans.
- **`plan/adapt.py` (pure)** decides, from the plan, the latest run's activities, today's readiness and TSB,
  events and availability:
  - **Matching:** same sport, same day first, then a day either side, closest durations paired first; done is at
    least 85% of planned hours and TSS. `plan_matches.csv` (`date,slot,uid,note`; blank uid = missed) overrides.
  - **Missed:** an easy session is dropped. A key session from this week moves once, to the next day that keeps a
    day between hard sessions, replacing an easy session of the same sport there; otherwise it is dropped. Missed
    load is never added to other sessions.
  - **Extra load:** unplanned sessions in the last 7 days, with TSB below -30 or readiness not green, turn the next
    key session into endurance of the same length.
  - **Readiness, today only:** "Train, cap intensity": a key session becomes endurance, same time (ADR 0046: sweet
    spot, as the advice says). "Recovery
    first": at most an hour of Z1.
  - **Return:** nothing during an illness; after it, or after more than 7 days without training, 7 days at Z1-Z2 at
    50% then 75% of the planned time (BJSM's graded return, simplified). Injury and medical limits apply ahead.
  - Every change is checked to add no hours and no TSS; a session already adapted isn't adapted again, so running it
    twice changes nothing.
- **Progression is derived each time** from what was done (start at the approach's level, +1 done, hold on a miss,
  -1 for a second miss in a row, -1 per full week without training) and written to `progression.json` for
  reading. It is not yet fed back into generation.
- `PLAN_VERSION` 1.5.

## Consequences
- An agent can run `tl plan adapt --json`, show the proposal and apply it only on the athlete's word.
- The horizon is two weeks: adaptation edits sessions, it does not re-plan the macro arc. Rebuilding a generated plan
  with `tl plan` regenerates unpinned sessions (adapted ones are pinned) and drops nothing it hasn't been told to.
- Readiness data quality limits what this can do: the verdict is the existing three-level one; per-interval compliance
  needs power streams (ADR 0011).
