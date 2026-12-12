# 0027 · Thresholds after a break: FTP estimates restart, and an all-out effort flags an FTP that's too high

**Status:** Accepted (2026-12-12). Refines [0019](0019-estimates-ahead-of-sources.md) and [0022](0022-run-ftp-critical-power-and-hr-check.md).

## Context
FTP estimates take the best effort in a long window (90 days for rides, 150 for runs). After weeks off for an
illness, injury or surgery, that window still holds efforts from before the break, so the estimate, and any source
value set before it, stays at the pre-break level while fitness has dropped. Every session is then scored at too low
an IF: TSS, and so ATL and CTL, are understated, and form (TSB) looks better than it is. The existing check only
caught the opposite case (`likely_low`: a long session scoring above IF 1.05).

A race-like effort is direct evidence: a 5 km run or a 20-minute test that closes at or above LTHR was as hard as
could be held. If it implies a lower FTP than the one in force, the one in force is too high.

## Decision
- **An all-out effort** is 15 to 60 minutes long with a closing 10-minute heart rate of at least 98% of the
  sport's LTHR in force that day (`ALL_OUT_S`, `ALL_OUT_HR`). Its implied FTP is read from its power curve as the
  estimate would (the 20-minute best, or the Riegel 20-minute equivalent for runs, times 0.95).
- **Breaks restart estimates.** An illness, injury or medical event in `events.csv` of 14 days or more
  (`BREAK_MIN_DAYS`) is a break. After one, once an all-out effort follows it, the weekly estimate uses only efforts
  since the break (the rule says "since <event> ended <date>"). Until then no new weekly entry is made, so the
  estimate from before the break is held, and `compared[f].held` (`name`, `ended`, and `effort` if one is due to
  restart it next Monday) says so in `summary.md` and `tl status` (info). Holding the old value rather than
  estimating from easy post-break rides avoids the opposite error: an estimate from sub-maximal efforts is too low.
- **`likely_high`.** For `ftp_w` and `run_ftp_w`, whatever their basis (config, estimate, source), an all-out
  effort in the last 42 days implying an FTP more than 3% below the one in force on its day is reported in
  `metrics.json → thresholds.likely_high` (`value`, `date`, `minutes`, `if`, `suggest`), in `summary.md`, and as a
  `tl status` warning whose fix is a dated `thresholds.history` entry. It is never applied automatically: a dated
  entry, which the user checks, applies it.
- `ANALYSIS_VERSION` 3.19.

## Consequences
- After a break, the athlete is told the FTP is stale and asked for a test instead of being scored silently against
  the old one; a parkrun or race counts as one.
- Heart rate decides what counts as all-out, so a wrong LTHR (too low) could flag efforts that weren't maximal; the
  flag names the effort and suggests a value, and nothing changes until the user adds it.
- Breaks recorded only as gaps in the data (no event) don't restart estimates; `tl plan adapt` already treats a
  7-day gap as a return, but thresholds rely on the event.
