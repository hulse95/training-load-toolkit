# 0046 · Advice tested against a real history

**Status:** Accepted (2026-12-17). Amends 0013 (the flat rate) and 0026 (matching, readiness, extra load).

## Context
Reviews had checked that each rule does what it says, not whether it makes sense. Replaying several years of one
athlete's history day by day, with the readiness rules as they are, found three places where it doesn't:
- A short ride on the day of a planned long one was taken for it, so the long ride done a day early counted as
  unplanned load, and was then a reason to cancel a key session.
- "Train, cap intensity" says to keep quality at tempo or sweet spot, but `tl plan adapt` removed all quality. On the
  days it applied, hard rides were no measurably worse than on green ones.
- A ride without power or heart rate scores 50 TSS an hour whatever its length. Rides of 10 hours and more that have
  power score about 37.

## Decision
- **Matching:** an activity under a third of a session's planned time is matched to it only after better ones, on the
  day or a day either side, have been. Sessions and the rides a day either side are paired as a set: as many sessions
  as can have a ride of their own get one, then the closest durations. Today's session stays to do unless a ride the day before
  was at least 85% of it.
- **Unplanned load** counts against a key session only above 15% of the week's planned TSS: a few commutes don't. The
  15% is a judgement, not a measurement.
- **Cap intensity:** threshold, VO2max and test sessions become sweet spot (a run: tempo) in the same time; tempo and
  sweet spot stay as planned. If that doesn't fit, would add load, or a hand-written session doesn't say what it is,
  endurance as before. Unplanned load with the same readiness does the same to the next key session; form below -30
  and "Recovery first" still mean endurance.
- **Flat rate:** a ride's eases from 50 to 37 TSS an hour between 6 and 12 hours (`load.fallback_rate`). Eased, not
  stepped, so a longer ride never scores less than a shorter one.

## Consequences
- Past fitness changes for anyone with long rides scored on the flat rate (analysis 3.33).
- The 37 comes from one athlete's rides, and pacing differs: it is still a guess, and `tl check` still says so.
  `tl activities correct --tss` replaces it. Runs keep their rate: there were no long runs to judge by.
- Not changed: heart-rate scores of shorter rides read about a quarter lower than power did. That depends on the
  athlete's LTHR and resting HR, so one history isn't enough to change the formula.
