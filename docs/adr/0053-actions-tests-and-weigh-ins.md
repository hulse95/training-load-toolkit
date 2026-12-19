# 0053 · Actions: threshold tests and weigh-ins when the goal needs them

**Status:** Accepted (2026-12-19).

## Context
Every score, zone and plan rests on thresholds, and they go stale as fitness moves. The toolkit estimates FTP and run
power from all-out efforts, but without one an old estimate just stays in force, and LTHR, run threshold pace and swim
CSS are never estimated at all. A generated plan put one test in its first Build week and none after. A goal of an FTP
by a date, or a weight, needs measuring along the way, at the right moments: rested, the same way each time.

What coaches advise is consistent, though not evidence-graded: retest FTP every 4 to 8 weeks (about 8 in Base, 6 in
Build, when fitness moves fastest), at the end of a recovery week, not mid-block, where fatigue understates it, and
after a long break (TrainerRoad; Roadman Cycling; TrainRight; TrainingPeaks; Wattbike; 4iiii). Run threshold pace 6 to
8 weeks for training by pace; LTHR moves a few beats a year, so 12 to 16 weeks (Garmin forum, RunnersConnect, COROS,
Athletica); CSS about 12 weeks. Weight moves a kilo or two a day with water, so a few morning weigh-ins read as a
weekly average; body-composition guidance warns frequent checks feed dissatisfaction (Mathisen et al., BJSM 2023), so
weigh-ins are suggested only for a goal that needs them.

## Decision
- **Measured** (`metrics.json → measured`, Analysis 3.36): per threshold, the last day it was measured and how: a value
  set by the athlete (`thresholds.history`; the same value set again counts from its last setting), a test event's
  session, an all-out effort an estimate in use rests on, or a new value from a source. `sport_gaps` lists stretches of
  14 days or more without each sport. `weight` gains the last 7 days' weigh-ins and average and the 4 weeks before.
- **Due** (`domain/actions`): a threshold in play is due an interval after it was measured: FTP 8 weeks (6 when the
  plan is in Build or Specific six weeks on), run threshold 8, LTHR and run LTHR 12, CSS 12. After 14 days or more
  without the sport (a trip or illness in `events.csv`, or the record), FTP, run threshold and CSS are due a week after
  the return, if sooner; LTHR isn't. Never measured: due now.
- **In play**: the sports with two sessions or more in the plans from 15 to 56 days ahead (so two weeks of running on a
  trip don't count), else those with 10% of the last 90 days' hours; FTP and LTHR for riding, the run threshold in use
  (pace, or run FTP when that is all there is; run LTHR when set) for running, CSS for swimming, and FTP whenever
  `goal.ftp_w` is set. A plan whose goal is a test event lists that test.
- **The day**: the end (last three days) of a recovery week from 14 days before to 7 after the due day, preferring a day
  with an easy session of the sport; else the first open day from then. Never in a taper, the 10 days before an A race,
  or a day an event rules the sport out. A test already planned near the due day (a plan session with "test" in its
  name, or a test event) covers it; once due, one in the next three weeks does.
- **Weigh-in**: only with `goal.weight_kg`: due 7 days after the last weigh-in, showing the week's average against the
  goal and the change on the 4 weeks before.
- **Where**: `tl actions`, `tl status` (an `actions` list, and `next` names the most urgent when the data is up to date),
  an *Actions* card on the dashboard after Readiness, and the assistant tool `get_actions`.
- **Into the plan**: `tl plan tests` (operation `plan.tests`, approved like any change; on the dashboard under
  `tl serve`, and `propose_plan_tests` for an assistant) follows the tests from the last measurement to the plan's end:
  on each day the sport's easy session (else its key one) becomes the test, or one is added; a test planned closer to
  another than the rules allow becomes threshold work of about its time; the last before the goal test is left out
  when it would fall within 4 weeks of it. The protocol is `test_protocol` in `config.json` (`{"bike": "ramp"}` or the
  default `20min`), so tests compare.

## Consequences
- An estimate kept fresh by all-out rides needs no test, and the actions say so by not asking for one.
- A hand-written plan has no recovery weeks: tests go on the due day or the first open one after.
- The intervals are constants, not settings, until someone needs them otherwise.
