# 0063 · One plan at a time, and a rebuild from where you are

**Status:** Accepted (2026-12-21). Builds on [0061](0061-a-plan-builder-and-a-plan-page.md) and
[0062](0062-a-later-plan-holds-its-own-days.md): the plan in force is still the newest whose folder date has come.

## Context
A plan made to start while another ran left both plans holding the same weeks. Only the newer one counted from its
date (ADR 0062), but the older still had sessions beyond it, so its files said one thing and the page another, and an
undo or a rebuild of the older plan could bring those weeks back. Training apps hold one active plan, and a new plan
replaces the old one from its start date.

A generated plan, once under way, was built from the fitness of the run before its start. Settings and availability
rebuilt it with the weeks already planned as given, so a missed fortnight or a trip didn't change what came next.
*Adapt* only eases sessions off (it never adds load), so it can't put a plan back on course after a block that went
better or worse than planned.

## Decision
- **One plan holds each day.** `tl plan new` (and the dashboard's *+ New plan*) ends the plan running at its start the
  day before: the preview says how many sessions are taken out, and on apply they leave its `sessions.csv`,
  `plan_schedule.csv` and `plan_targets.csv`. `plan.json` records `ended` (its last day) and `replaced_by`, and the
  previous files are kept as a revision. A plan can't be made to start on or before a plan that is already made, and
  an undo is refused when it would bring back days a later plan holds. `tl plan end [--on DATE]` ends a plan by
  itself: by default the first plan that runs into a later one, the day before that one starts. A plan with `ended`
  isn't rebuilt (`tl plan` only projects its schedule again).
- **`tl plan rebuild`** builds a generated plan again from the Monday of this week (`plan.json → rebuilt_from`). Its
  targets start from the fitness (CTL, ATL) the latest analysis has for the day before that Monday and its last four
  weeks' hours and longest session, and are laid out to the goal's date with the plan's settings, availability, events
  and pinned sessions. The plan is laid out from its own start as before, so its phases, recovery weeks, strength
  stages and one-off sessions (a test already done isn't set again) stay where they were, and its key sessions carry
  on from the levels the weeks kept reached. The weeks before
  keep their targets and sessions, and the days before today their sessions as planned. A plan that hasn't started is
  built afresh from the latest analysis. The preview shows each week's hours and TSS before and after, and the fitness
  on the goal's day, carried on from today's by each version (`fitness`). Apply keeps a revision (now with
  `plan_targets.csv` and `plan_decisions.json`), so *Undo* puts it back. A hand-written plan is refused.
- **The Plan page.** Each phase on the timeline is a button: it opens what is in the phase (its dates, what it is for,
  a bar for each week's hours, each opening that week in the calendar, and its hard sessions), and fades the others.
  A generated plan has *Rebuild*. A note offers a rebuild when today's fitness is 5 or more CTL off what the plan
  expected (as written), and *End it* when a plan still runs into the next.
- Plan builder 1.17, dashboard 1.46. The operations `plan.rebuild` and `plan.end` are also proposals an assistant can
  make (`propose_plan_rebuild`, `propose_plan_end`).

## Consequences
- What a plan's files say is what the page shows: no plan has sessions under another.
- A rebuild can add load (unlike *Adapt*); it is still only previewed until the athlete applies it.
- To redo a plan that hasn't started, its folder is moved out of `plans/` first; there is no command to delete one.
