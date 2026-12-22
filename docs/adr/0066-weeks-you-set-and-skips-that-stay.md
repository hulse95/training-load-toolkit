# 0066 · Work inside the long ride, weeks you set, and skips that stay skipped

**Status:** Accepted (2026-12-22). Builds on [0025](0025-session-library-and-computed-load.md),
[0063](0063-one-plan-at-a-time-and-a-rebuild-from-now.md) and [0064](0064-your-time-days-you-cant-train.md).

## Context
A plan made by hand, or with an assistant, differed from one the builder made in three ways that mattered:

- With a long ride at the weekend and no hard sessions on consecutive days, only two weekdays can take a key session.
  A week whose targets called for three lost the third, so the plan's load fell short of its own targets.
- A single week couldn't be eased or filled (the first week home from a trip): settings are for the whole plan.
- A rebuild, for any setting, put back what had been skipped: only sessions *in* the plan were kept (pinned), not the
  places the athlete had emptied.

## Decision
- **Work inside the long ride.** When there are more key sessions than days that keep the spacing, the lowest zone's
  (tempo or sweet spot, else threshold) goes inside the long ride: at least 30 min of endurance first, the intervals,
  then at least 15 min of endurance, in the same length of ride. At most 60 min of it, 30 for threshold. The ride was
  a hard day already, so no day is added; it counts as a key session and as one of `max_key_sessions`. Not in a
  recovery week, the taper, a ride under 2 h, or a long ride that already has work or a rehearsal in it. Cycling only:
  a long run with intervals raises injury risk more than it is worth by default (the marathon's is as before).
- **`plan.json → weeks`**: `{"2027-01-04": {"hours": 7, "easy": true}}`, by its Monday. `hours` are what the week holds
  (strength included), within the days free, limits and the ramp cap; `easy` true makes it a recovery week, false a
  load week where a recovery one was due. The weeks after are sized as if it weren't set, though the ramp cap counts
  from the fitness it leaves. `tl plan week 2027-01-04=7:easy` (`=clear`), *Set this week* in the plan calendar,
  `plan.week` and `propose_plan_week` write it and preview the rebuild.
- **`plan.json → skipped`**: what the athlete took out, written with the change by a skip, a move to another week, or an
  edit (or a test put in) that makes a session shorter, easier or not the long one. A rebuild leaves the place empty:
  nothing of that sport goes on that day, its hours and work aren't put elsewhere (unless the week's hours are set),
  and it still counts for the spacing, so the days around it stay as they were. Adding a session that day, an undo, or
  `tl plan week <day>=clear` lets it back in. What *Adapt* drops isn't kept: it is for today's readiness, and a rebuild
  starts from the fitness that followed.
- The builder's own benchmark test is left out within 28 days of a test the athlete put in.
- Plan builder 1.21, dashboard 1.54, assistant tools 1.13.0.

## Consequences
- Load is nearer the weekly targets, so a plan rebuilt for any reason may gain work in its long rides; `max_key_sessions`
  2 keeps them easy.
- Sessions skipped before this version aren't recorded, and a rebuild may put them back once more.
- `skipped` grows with the plan; it isn't shown as a setting that changed in an undo, as the session is.
