# 0069 · Saying whether a goal is likely

**Status:** Accepted (2026-12-22). Builds on [0061](0061-a-plan-builder-and-a-plan-page.md).

## Context
The builder took any FTP or pace as a goal and planned for its date without comment, so an unlikely number looked as
sound as a likely one.

## Decision
- `domain/realism.py` compares a test's target with today's threshold and the weeks left. *Likely* is a gain of 0.5% a week, up to
  8%; a *stretch* is 1% a week, up to 16%; beyond is *very ambitious*. Running pace: half of that. A value held in the last three
  years, from `thresholds.history`, is judged one step kinder.
- These are rules of thumb. In 12 trained cyclists, six weeks raised power at lactate threshold by 9 ± 3% polarised and 2 ± 4%
  threshold-based ([Neal et al. 2013](https://pubmed.ncbi.nlm.nih.gov/23264537/)): short, few riders, and gains slow down. We
  found no study that gives a rate for a season, so the text calls it a rule of thumb and gives both numbers.
- It is shown first in the builder's review, and as a warning in `tl plan new` and `tl plan rebuild`. It never stops a plan or
  changes one: hours, phases and load don't depend on the target watts (ADR 0025).
- Races aren't judged: a finish time depends on the course, the weather and the bunch.

## Consequences
- New riders can gain faster than this and highly trained ones slower; the text says what is assumed.
