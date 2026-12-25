# 0098 · A hard session suggests a new threshold; the athlete records it

**Status:** Accepted (2026-12-25). Builds on [0027](0027-thresholds-after-a-break.md) and [0053](0053-actions-tests-and-weigh-ins.md).

## Context
Every score, zone and target rests on the thresholds. One the athlete recorded stays until they record another, so it goes
stale without a sign. Following every new value by itself is worse: one downhill run or a bad sensor would move every zone and rescore
sessions.

## Decision
- **A session suggests, the athlete decides.** Among the actions: the new value, what it rests on, a preview, and *Not now*, which is kept
  in `data_reviews.csv` like a data check called fine. Nothing changes without the usual apply.
- **From the recording, not the session's averages.** The best 20, 30 and 60 minutes, by graded pace or power, with the heart rate
  over their last 20 minutes (`domain/threshold_hints.py`), kept in the sample store's index. A stretch never reaches across a pause.
- **Higher** when 95% of 20 minutes, 97% of 30 or all of 60 is 1.5% or more above the threshold in force, at the heart rate of hard work. It
  needn't have been all-out: it was held. More than 15% above is taken for a measuring error.
- **Lower** only when the heart rate was at threshold or above, the stretch was even, it wasn't hot, the pace or power was more than 3% short of threshold, and
  no other recent effort shows more. The suggestion is what was held. The 95% rule would call every threshold workout a loss of fitness.
- **Threshold heart rate** only upwards, from a hard and even 30 minutes, as in Friel's field test. A lower one takes a real test.
- **Only sessions after the value in force began,** within 42 days, and only for a value recorded or from a source: an estimate already
  follows hard efforts. Trail, hilly and treadmill runs are left out.

## Consequences
- Easy weeks suggest nothing, so the tests of 0053 still fall due.
- Where a threshold comes from the device, recording one stops following the device; the suggestion says so.
- The first analysis after the update measures the stored recordings once.
