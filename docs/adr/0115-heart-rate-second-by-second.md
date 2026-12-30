# 0115 · Heart rate scores a session second by second

**Status:** Accepted (2026-12-30). Amends [0013](0013-sport-specific-scoring.md) (how `hr` scores).

## Context
A session without power or a pace to go by was scored from its average heart rate over the whole recording, times its moving
time. Load goes with the square of the heart rate, so the average hides hard parts, and stops lower it while their time is
left out: both make a stop-and-go session (skiing, a hike, a ride with rests) too light.

## Decision
- **Each second is scored by itself** where a recording covers 80% of the moving time (`domain/heart.py`), against the
  thresholds of that day. It is measured once into the sample store's index, as seconds at each heart rate, so a new LTHR needs
  no recording read again. The method is still `hr`.
- **A stop counts for its first minute.** Heart rate follows effort late, so that minute was earned before the stop. After it, it is rest.
- **Seconds without a heart rate** are taken to be like the others.
- Everything else is as before: a session without samples is scored from its average, light activity keeps its cap, and the
  athlete's own TSS or RPE comes first.

## Consequences
- Past sessions scored by heart rate mostly gain a little load, the ones with hard parts and stops most. CTL and ATL follow.
- On rides that have both, the heart-rate score comes closer to the one from power, and is still under it on average.
- A minute is a judgement, not a measurement: `heart.STOP_S`.
