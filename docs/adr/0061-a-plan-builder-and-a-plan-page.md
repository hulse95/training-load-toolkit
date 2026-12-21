# 0061 · Plans are made step by step, and have a page of their own

**Status:** Accepted (2026-12-21). Builds on [0024](0024-event-anchored-plan-generation.md) (the generator) and
[0028](0028-changes-from-the-dashboard.md) (changes from the dashboard).

## Context
The generator could already plan to a goal with weekly hours, availability, strength and an approach, but the only
way to ask for one was a form with a race, an hours range and a long day. Plans built in apps such as TrainerRoad's
Plan Builder, Garmin Coach and Runna go step by step: the goal, the dates, the schedule (which days, how long), then a
review of the phases before anything is written. The plan itself sat inside the Training page, between the charts.

## Decision
- **A goal need not be a race.** `tl plan new` (and `plan.new`) takes an event (`--event`, a race or test), or a goal
  it adds to `events.csv` when the plan is made: an FTP (`--goal ftp=320`), a threshold pace (`--goal pace=4:05`) or
  general fitness (`--goal fitness`), each reached by `--end`. FTP and pace are a test on that day, planned as tests
  are (threshold work); general fitness is a test with the discipline of a few hours' steady event (`road_race`, or
  `half` for running). The dashboard can also add a new race with its target time. A preview counts the goal as if it
  were in `events.csv` (`build.build(..., extra_events)`) and writes nothing; a plan that fails to build takes its
  goal back out.
- **The schedule is said in days.** Hours on a weekday, hours on a weekend day and rest days (`--weekday-hours`,
  `--weekend-hours`, `--rest-days`; the dashboard also changes single days) become the plan's `availability.csv`. The
  hours a week default to the days' sum. `--max-key` (hard sessions a week) and `--name` are new for a new plan; the
  folder is `<start> <name>` and `plan.json` keeps `name`.
- **The plan builder** (dashboard, under `tl serve`): Goal, Dates, Sports (and the thresholds the sessions are
  written for), Schedule, Strength (sessions a week and equipment: gym, dumbbells or bodyweight), Approach (suggested
  from the last 4 weeks' hours against the hours given), then Review: the phases on a timeline, hours each week, the
  projected fitness on the goal day, the first two weeks and every warning. *Create plan* writes exactly the preview
  shown (ADR 0042's `expect`). Answers stay in the browser until a plan is made.
- **A Plan page**: the plan in force (or the next one) with its phases on a timeline, today and the goal marked; this
  week; the plan calendar; every plan in `plans/` with its status (in force, starts later, past). A hand-written
  plan's week names are grouped by kind (base, build, specific, taper, recovery) on the timeline.
- `PLAN_VERSION` 1.16 (`plan.json → name`), dashboard 1.43 (`DATA.plans`).

## Rejected
- **Target times setting race pace in sessions:** a race's target is kept and shown; using it for paces (as Runna
  sets every pace from a current race time) is a separate change to the session library.
- **A plan builder in the terminal menu:** the same answers are options of `tl plan new`, and the dashboard shows
  the review far better than a terminal can.

## Consequences
- An FTP or fitness goal appears in Races and events as a test, like any other, and can be edited or removed there.
- Weekday and weekend hours are the most a day can hold, not what every week asks for: the plan rises to them, and
  recovery weeks and the taper ask for less.
