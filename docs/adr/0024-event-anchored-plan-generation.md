# 0024 · The plan builder can generate weekly targets for a goal event: hours, a long session and time in each zone

**Status:** Accepted (2026-12-11). Sessions: [0025](0025-session-library-and-computed-load.md). Supersedes the clause of [0014](0014-events-csv.md) that the plan builder doesn't
plan to a race date; the rest of 0014 stands. Builds on [0004](0004-single-training-load-model.md) (the same CTL/ATL
model projects the plan).

## Context
A plan was a `sessions.csv` the athlete wrote by hand; the builder only projected its CTL. Nothing connected it to
the race it was for, to the hours the athlete actually has, or to an injury or a surgeon's limits. Planners such as
TrainerRoad, Runna, TrainingPeaks and JOIN start the other way round: from the event, its date and the athlete's
availability, they lay out phases and weekly volume, then fill the weeks with sessions. The research behind this is in
`reports/Adaptive training plan design.md` (kept out of git); its evidence grades are used below.

Three choices were the athlete's to make:
- **What a plan targets.** CTL alone says nothing about what to ride or run. The target is per week: hours, a long
  session, and minutes in each zone, in watts for cycling and pace (or heart rate) for running. CTL is projected
  only as a check.
- **How fast load may rise.** There is no evidence-based CTL ramp limit, so the cap is a tier the athlete picks
  (`approach`), as TrainerRoad's volume levels and TrainingPeaks' ramp settings are.
- **Returns from illness, injury or surgery.** The plan never guesses a return-to-play protocol. It obeys only the
  limits a clinician gave, recorded on the event.

## Decision
- **`plan.json → mode`: `manual` (the default, unchanged) or `generate`.** Generate reads the goal from `events.csv`
  (`goal.event_id`, else the first A race on or after the start), `weekly_hours {min, max}` (required), `approach`
  (`conservative` 3 CTL/week and 2:1 load:recovery, `moderate` 4, `balanced` 5 (default), `demanding` 6.5,
  `aggressive` 8; all 3:1 but conservative), `sports`, `long_day` (default `Sat`) and the `working` thresholds. An
  optional `availability.csv` (`day_or_date,max_h`, plus `sport, slots, indoor, notes` kept for later) caps days.
- **`events.csv` gains `discipline`, `duration_h` and `limits`.** `discipline` is one of 14 (crit to ultra_run); left
  blank, it is inferred from the sport and `duration_h`. `limits`, only on illness, injury and medical rows:
  `no:<sport>`, `cap:z<N>`, `max_h:<hours a day>`, `cleared:<date>`; until a cleared date only Z1-Z2 is planned.
- **`plan/demand.py` (pure)** maps a discipline to a demand profile: typical duration, taper length, the long session
  it needs, and a zone distribution per phase. Zones are Coggan's power levels, speed bands from threshold pace, and
  %LTHR, contiguous so every value falls in one zone.
- **`plan/periodise.py` (pure)** lays out phases counting back from the event (taper, then up to 6 weeks Specific,
  up to 8 Build, Base for the rest: a short runway loses Base first, never the taper), recovery weeks at 60%, a
  linear rise from the last 4 weeks' hours to `weekly_hours.max`, and a taper that cuts volume and keeps intensity.
  Guardrails, each a recorded decision: the ramp cap (scales the week down), availability, limits, B races (80% of
  the week), a second A race (warning), and for running a long run of at most 110% of the longest in the 30 days
  before it (Frandsen 2025). Where they leave the plan short of `weekly_hours.max` or the event's long session, it
  says so instead of breaking a rule.
- **Output:** `plan_targets.csv` (week x sport: hours, long session, minutes per zone, estimated TSS, projected CTL,
  limits in force) and `plan_decisions.json` (event, profile, starting state, zones in units, phases, decisions,
  weeks). `PLAN_VERSION` 1.3. `tl plan --json` emits the same.

## Consequences
- The athlete states goals and constraints instead of writing every session, and every number in the plan can be
  traced to a rule in `plan_decisions.json`.
- Sessions are not generated yet: a generated plan has no `plan_schedule.csv`, so the dashboard doesn't show it. The
  next step fills each week's targets with sessions from a library (`sessions.csv` written by the builder), after
  which the dashboard shows it as any plan. Adapting to completed or missed work, and readiness, come after that.
- Distribution presets, IF per zone and the phase lengths are convention, not evidence; they are constants in
  `plan/demand.py` and `plan/periodise.py`, documented there, to change in one place.
