# 0082: The plan page says how likely the goal is, and what the plan leaves out

**Status:** Accepted (2026-12-23). Builds on [0069](0069-is-the-goal-likely.md) and [0024](0024-event-anchored-plan-generation.md).

## Context
The goal check was shown while building a plan and then never again. A plan could run for weeks without a day off, lose
fitness on its way to the goal, or be built for the wrong kind of race, and nobody was told. The generator also trained
through an illness whose row had no limits.

## Decision
- The Plan page and `tl status` show, for the plan in force: the goal check (`domain/realism.py`), where its fitness peaks
  if that is under the goal CTL, and stretches of over 14 days with a session each day. They inform: nothing in the plan
  changes, and `tl status` lists them as `info`.
- The generator warns about such stretches, about fitness at the goal under 85% of today's, about a slow start when no least
  hours were given, and when it guessed the kind of race. A run race's kind comes from its distance first.
- No training on the days of an illness, whatever its limits say, as `tl plan adapt` has it. Four days or more empty the
  week; fewer leave those days free.
- A ride whose load, at its own intensity, stands for under 75% of its time is raised by `tl check` (`partial`): much of
  its power is probably missing.

## Consequences
The number of days is coaching practice, not evidence, and strength counts as a session. An athlete who wants many days in
a row can leave it so.
