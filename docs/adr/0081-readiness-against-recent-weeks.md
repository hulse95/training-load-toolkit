# 0081: Readiness is judged against recent weeks, and said beside the session it affects

**Status:** Accepted (2026-12-23). Builds on [0026](0026-adaptive-plan.md) and [0046](0046-advice-against-history.md).

## Context
Resting HR was judged against `baseline_window`, usually the athlete's best period, and HRV against a fixed number set
from it. After a break both sit away from their best for months, so every day came out amber: advice that never changes
says nothing. And the verdict stood on its own: a hard session planned for an amber day, or a threshold test, was shown
beside it without a word, and *Adapt* turned the test into another session.

## Decision
- Resting HR this week is judged against the 60 days before it (`rhr.recent_avg`, from 21 readings; with fewer, the
  baseline window as before). More than 3 bpm above is amber. HRV is judged by its band, which moves with recent weeks.
- How far resting HR is from the baseline window is still said, as is an HRV under `hrv_7d_min_ms`; neither sets the verdict. That mark
  counts only while there is no band. The limits the athlete sets for resting HR and form still make a day red.
- A planned session still to do that clashes is marked where it is shown (*Today*, the plan calendar, `tl status`, the
  assistant's `today`): today's, with what the verdict means for it, and any of the next 14 days that an event in
  events.csv rules out. Under `tl serve` *Adapt* is beside it.
- *Adapt* moves a test on an amber or red day to the first free day two to eight days on. Without one, it becomes what
  the verdict asks for, as before.

## Consequences
A slow decline over months moves the comparison with it: the distance from the baseline window, and the athlete's own
limits, are what show that. A test's event in events.csv keeps its date when the session moves; the change says so.
