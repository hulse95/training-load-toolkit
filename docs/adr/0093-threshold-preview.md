# 0093 · A threshold's preview says which past sessions change

**Status:** Accepted (2026-12-25). Builds on [0009](0009-dated-thresholds-and-run-format.md), [0028](0028-operations-layer.md) and
[0077](0077-old-data-reviewed-on-the-page.md).

## Context
A threshold recorded from a date scores the sessions from that date on. It can also reach back: before the first value known,
sessions use the earliest one (`backfill`). A value recorded on the day of that earliest one replaces it for them all, so one
line in a preview could rescore years of sessions without saying so.

## Decision
- **The preview scores every session twice,** with the thresholds as they are and as they would be, by the analysis's own scoring
  (`compute.scored`), from the master and the sample store as they stand. It says how many change, between which days, their TSS
  before and after, and the effect on fitness (`rescored`, `effect`). It writes nothing.
- **Sessions from before the date are a warning,** with the value and day to record first to keep them about as they are. The
  warning is part of what is approved: if it changes before the yes, the new preview is shown instead.
- **Reaching back stays.** With one value known, it is still the best guess for the days before it.
- **A problem elsewhere doesn't stop the change:** if the sessions can't be scored, the preview says so.

## Consequences
- A preview takes a second or two longer with a long history. Writing doesn't score them again: the analysis that follows does.
- "About as they are": a recorded FTP is trusted over the source's score where a borrowed one is not (ADR 0052), so some rides
  could still move. The next preview says how many.
