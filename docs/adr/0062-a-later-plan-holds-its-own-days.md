# 0062 · A plan that starts later holds its own days, in the calendar and in changes

**Status:** Accepted (2026-12-21). Builds on [0061](0061-a-plan-builder-and-a-plan-page.md); the rule for which plan is
in force (the newest whose folder date has come, `platform/plan_folders.py`) is unchanged.

## Context
A plan made for a later start (`tl plan new --start`) takes over on its folder's date, but until that day the
dashboard showed only the plan in force: the calendar went on with the old plan's sessions, which would never be done.
The changes made from the calendar (*Move*, *Skip*, *Edit*, *Add*) went to the plan in force too, so a session shown
in January could be changed in the wrong plan.

## Decision
- The dashboard carries each later plan's schedule and sessions (`DATA.plan_next`, with `from`: its folder's date).
  The calendar reads each day from the plan that holds it: the latest to have taken over by then. A week names the
  later plan and its own week numbers; the month view says when each plan holds.
- `tl plan move|skip|edit|add` without `--plan` change the plan that holds the day (for a day before today, the plan
  in force). Days in two plans in one edit are refused, and so is a move from one plan into another's days (skip it,
  then add it there).
- The Plan page says until when a plan is in force when a later one takes over before its end (`DATA.plans → until`).
- Dashboard 1.44.

## Consequences
- The fitness chart's projected plan, the what-if and the plan tiles still follow the plan in force only, until the
  later one takes over.
