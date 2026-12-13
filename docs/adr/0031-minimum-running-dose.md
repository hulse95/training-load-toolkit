# 0031 · A plan for any sport but running keeps a minimum of short easy runs

**Status:** Accepted (2026-12-13). Extends [0024](0024-event-anchored-plan-generation.md) (weekly targets) and
[0025](0025-session-library-and-computed-load.md) (placing sessions); amends how
[0026](0026-plan-adaptation.md) moves a missed key session.

## Context
A generated plan for a cycling (or swimming) event was cycling only, unless `sports` added running at 10% of the
hours. Cycling and swimming put almost no impact load on the skeleton, and endurance cyclists commonly have low bone
density at the hip and spine (observational studies; the effect grows with years of training). Impact (running,
jumping) and heavy strength work maintain it; extra cycling doesn't. Running carries little over to cycling
performance, so the dose is for health, not fitness, and should be the least that does the job: short, easy and
regular. A cyclist's tendons and bones adapt to impact more slowly than their aerobic fitness, so the runs should be
slow and grow gradually.

## Decision
- **On by default** for a generated plan whose goal event is not a run. `"run_minimum": false` in `plan.json`, or
  `tl plan new --no-run-minimum` (and `run_minimum` on the assistant's `propose_new_plan`), turns it off.
- **Dose by phase:** 2 runs a week in Base, 1 in Build, Specific, recovery and taper weeks, none in race week
  (`periodise.RUN_MINIMUM`). The phases that build general fitness get more; the weeks before the event get the
  least that keeps the habit.
- **Length:** 20 minutes each, or 30 from the start after a run of 30 minutes or more in the 30 days before the plan;
  each load week adds 10%, rounded down to whole minutes, up to 30. That is within the 110% rule for runs (Frandsen
  2025) the guard already applies, so the guard never has to cut them.
- **Easy only:** all Z2 (heart rate), whatever the phase. Their `why` says what they are for.
- **The weekly hours don't change:** the runs' time comes out of the main sport's hours. If `sports` already includes
  running, its share counts towards the minimum and is raised to it if smaller.
- **A minimum is never cut by the CTL ramp cap:** the cap scales the rest of the week. An injury or medical event
  with `no:run` still removes the runs while it holds.
- **Placement:** on days without a hard session, as a second session of an easy day if need be, and not on
  consecutive days when the week allows it.
- **Adapt:** a missed key session may now move onto a day that holds an easy session of another sport (the short
  run); the run stays, and the moved session takes the day's other slot if the day has time for both. Before, any
  session of another sport blocked the day, so the minimum runs would have stopped most moves.

## Options considered
- **Strength or jumps instead of running.** Also loads bone, and suits athletes who can't run. The plan has no
  strength sessions yet; when it has, they could count towards the same minimum. Running was asked for, and is
  the one the toolkit can already plan, score and match to activities.
- **A share of the hours (as `sports` does).** Scales with volume, which is the wrong way round: a 6-hour week and a
  15-hour week need the same bone dose. A count of short runs doesn't grow with the plan.
- **Off by default, a key to turn it on.** Most athletes who'd benefit wouldn't know to ask.

## Consequences
- Generated cycling plans now include 1-2 short runs most weeks. Plans built before stay as they are until rebuilt.
- `plan.json` gains `run_minimum` (true by default); `PLAN_VERSION` 1.9; assistant tools 1.0.3.
- The guidance is practice informed by observational evidence, not a trial: the dose and its phases are a starting
  point, labelled as such in the decision the plan prints.
- Tests: `tests/test_run_minimum.py`; the adapt end-to-end test now records runs as runs.
