# 0091 · Flat runs are scored by graded pace, not a watch's power

**Status:** Accepted (2026-12-25). Amends [0013](0013-sport-specific-scoring.md) (the order of scoring for runs).

## Context
0013 scored a run from power whenever the watch gave one, as average pace hides hills and fast blocks. But a watch without a
power meter estimates power from pace, weight and more, and on a real history the estimate for the same level speed differed
by 10% and more between runs with the same settings. A running FTP taken on a day it read low made every easy run after it look
close to threshold. Heart rate followed pace better than it followed that power, in runs up to 45 days apart.

## Decision
- **A flat run is scored by its normalised graded pace** against `run_threshold_pace`: each second's speed times the cost of its
  gradient (Minetti et al. 2002), averaged as normalised power is, so intervals keep their load. It is measured once
  from the samples (`domain/graded.py`) and kept in the sample store's index. The method is `pace`.
- **Flat** is as before: up to 20 m of climbing per km, and not a trail run. Others keep power, where a gradient costs more
  than the formula can be trusted with.
- **A run recorded by a power meter keeps its power.** So does one without samples or without a threshold pace.
- **Hills a flat run can't have are not believed.** Where the gradients add over 5%, the altitude is wrong (GPS without a
  barometer) and the run counts as level.
- **Standing isn't running.** The time scored is the distance over the speed while moving: some watches count rests as moving.

## Consequences
- TSS, CTL and IF of past runs change. The athlete's own TSS or RPE still comes first.
- The load now rests on the threshold pace, so that is the figure to keep up to date.
- Running FTP and best powers are still shown, on the watch's scale, and are as unsteady as it is.
- Wind isn't allowed for.
