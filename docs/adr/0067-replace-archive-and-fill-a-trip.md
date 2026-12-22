# 0067 · A plan replaced, archived or built around what you kept, and trips filled with the sport they allow

**Status:** Accepted (2026-12-22). Builds on [0031](0031-minimum-running-dose.md),
[0061](0061-a-plan-builder-and-a-plan-page.md), [0063](0063-one-plan-at-a-time-and-a-rebuild-from-now.md) and
[0066](0066-weeks-you-set-and-skips-that-stay.md).

## Context
Making one plan out of two took hand work: a new plan was refused when one started after it, nothing took a plan out of
`plans/`, and a new plan lost the sessions the athlete had added to the one before. The builder's review showed the first two
weeks only, and nothing about the plan it would replace. And a trip that allowed only running left a cyclist's weeks
nearly empty: the bike's hours went to nothing.

## Decision
- **Archive.** `tl plan archive <plan>` moves the folder, whole, to `plans/archive/`. Only `tl plan list`, `restore` and
  `delete`, backups and the run pruner look there. `tl plan restore` is refused when another plan holds some of its days.
  `tl plan delete` takes an archived plan only, so deleting for good is always a second step; an assistant can propose
  archiving and restoring, not deleting.
- **Replace.** `tl plan new --replace` archives a plan that starts on a day of the new one; without it that is still
  refused. A plan that started earlier is ended the day before, as before (ADR 0063). A plan that starts after the new
  one's goal is no longer in the way. If the build fails, what was archived goes back.
- **Keep mine.** `--keep-mine` carries over the athlete's own sessions (added, moved or edited; all of a hand-written plan's)
  and the weeks they set, from the plans it takes over from, and builds around them. Races come from `events.csv`.
  Skipped sessions aren't carried over: they were taken out of another plan's weeks.
- **The review** (`plan.new` with `full`) has every session, and for each week its hours, load, fitness and what the plan
  it takes over from had. A week can be made easier or given other hours there (`weeks`, as ADR 0066). The builder
  sends `replace` always and shows what that archives or ends; *Keep the sessions* is ticked to start with.
- **Another sport stands in.** When a trip, holiday, camp or block has `only:run` (or `only:bike`) and rules out the
  event's sport for the week, easy sessions of the allowed sport take its place: never more hours than were lost. Runs: 3
  a week for an athlete running up to 1 h a week lately, 4 up to 2.5 h, else 5; each up to 110% of the longest (Frandsen
  2025), an hour at most; the week up to 1.3 times the recent hours, or 1.5 h. These counts are practice, not
  evidence. Rides: 3 or 4, up to 1.5 h. Not for illness, injury or a medical limit, where less is the point, nor
  for swimming, which needs a pool and practice.

## Consequences
- A trip's weeks keep some load, though less than the riding they replace: running builds up slowly.
- A generated plan rebuilt over a coming `only:run` trip gains runs there. Runs the athlete already put in count.
- Plan builder 1.22, dashboard 1.55, assistant tools 1.14.0.
