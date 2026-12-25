# 0099 · A break puts a threshold in doubt; the first sessions back and a test settle it

**Status:** Accepted (2026-12-25). Extends [0027](0027-thresholds-after-a-break.md) (estimates only) to thresholds recorded or from a source; uses
[0098](0098-suggested-thresholds.md).

## Context
A threshold from before a break may be too high after it. New sessions then score too little (5% too high an FTP costs about 10% of
the TSS) and their targets are too hard, until a test a week or more later, which itself holds only from its own day.

## Decision
- **In doubt** is a threshold last measured before 14 days or more without its sport, or before a month at half its usual load
  (the 12 weeks before) or less. Not while still away, not where there was hardly any load to lose, and not longer than 12 weeks.
  It is said among the actions and beside each session scored with it. Nothing is rescored for it.
- **Settled** by a new value, a test, or a stretch of 20 minutes or more held near it (0098).
- **The first sessions back are compared** with those of the 8 weeks before at much the same heart rate, indoors and out apart, hot
  ones left out: power or graded speed for each beat above resting. On a real history that swings by 10% and more from one week to the next
  without any break, so only a drop beyond the athlete's own swings (19 in 20 of them) counts.
- **Then a temporary value is offered,** from the first day back: half of the drop, 10% at most. Heart rate overstates the loss at first, as blood volume
  falls within days and comes back as fast. Half is a judgement, not a measurement. It is marked `temporary` in `thresholds.history`,
  doesn't count as measured, and so leaves the test due.
- **A test after a break can be dated back** to the first day back: its preview offers it when the value is lower than the one from before, or
  replaces a temporary one. Sessions before the break keep theirs.
- **No loss by the calendar.** How much is lost in a week off differs too much between people, and with what else they did.

## Consequences
- Most returns only say that the threshold isn't confirmed.
- A loss smaller than the usual swings shows only in a test.
