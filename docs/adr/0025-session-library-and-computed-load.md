# 0025 · A generated plan's sessions come from a library, are placed on days, and their load is computed from their structure

**Status:** Accepted (2026-12-11). Builds on [0024](0024-event-anchored-plan-generation.md) (weekly targets) and
[0013](0013-sport-specific-scoring.md) (each sport scored by its own thresholds). The projection stays as
[0004](0004-single-training-load-model.md) has it: TSS in, CTL/ATL out, sport-neutral.

## Context
0024 gave each week targets (hours, a long session, minutes per zone) but no sessions, so a generated plan could not
be followed, projected from what it actually asks for, or shown on the dashboard. A hand-written `sessions.csv` states
a planned TSS the athlete guessed; nothing checked it against the session. Vendors differ in how they pick sessions
(TrainerRoad's progression levels, Runna's paces, Xert's focus), but converge on the same steps: long session first,
a few key sessions spaced apart, easy volume around them, and scaling one template rather than swapping it for
another. The research found no evidence for one interval format over another at equal time in zone, so the library is
coaching practice, labelled as such.

## Decision
- **`plan/library.py` (pure): templates as data.** A session is steps of (minutes, target) where target is a zone or
  a fraction of the sport's anchor (FTP for cycling, threshold speed for running), with repeats. Key templates per
  sport and zone (tempo, sweet spot, threshold, VO2max, 30/15s; tempo, marathon pace, threshold, intervals, hills),
  chosen by discipline, are **scaled** to the week's minutes in that zone: an interval length from a 10-level ladder,
  repeats within bounds. Long-session variants carry the event's specifics: tempo or marathon pace late in the long
  session, a durability test, an overnight ride, a kit rehearsal, back-to-back days. Benchmark tests (20-min FTP,
  30-min run threshold) and race-eve openers complete it.
- **Planned TSS is computed from the structure:** each step's hours x IF² x 100, through `domain/load.power_tss`, IF
  being the step's fraction of the anchor (running scored by speed, as the analysis scores runs). The structure is
  rendered in the athlete's units from the plan's `working` thresholds (else the run's): watts, pace, or %LTHR.
- **`plan/place.py` (pure): one week at a time.** Races (the goal, B and C) and pinned rows are fixed first; then the
  long session on `long_day`; then key sessions (at most `max_key_sessions`, fewer in short or recovery weeks; the
  zones with most minutes left first), on days not next to another hard day, preferring Tue/Thu; then easy sessions
  over the remaining days, a recovery session after a hard day; leftover time lengthens the key sessions. Other sports
  are easy sessions on a free day or as a second session (`availability.csv → slots`). Nothing after the goal race;
  openers the day before. Progression: each key family's level rises one step per load week it is used.
- **`plan/guard.py` (pure)** checks the placed plan: clamps runs to 110% of the longest in the prior 30 days and a
  clinician's limits; flags consecutive hard days, weekly hours over `weekly_hours.max`, a taper cutting volume by
  less than 41% or more than 60%, and weeks whose computed CTL rise exceeds the approach's cap.
- **`sessions.csv` stays the contract**, widened compatibly: `slot` (two sessions a day; the schedule keeps one row
  per day, names joined), and `date`, `key`, `template`, `structure`, `pinned`, `why`, which the projection ignores.
  Generate mode writes it, then projects it exactly as a manual plan, so `plan_schedule.csv`, `plan_meta.json` and
  the dashboard work unchanged. Rows with `pinned=1` survive a rebuild; a hand-written `sessions.csv` (no `template`
  column) is refused rather than overwritten. `PLAN_VERSION` 1.4.

## Consequences
- A generated plan is followable session by session, and its CTL line is what the sessions add up to rather than an
  estimate from zone minutes; weekly targets remain in `plan_targets.csv` to compare against.
- Templates, IF per zone, interval ladders and the placement preferences are constants in the plan modules: change
  them in one place, with the tests' properties (110% runs, no consecutive hard days, hours within the cap, taper cut)
  as the safety net.
- Indoor-only days are recorded but not yet used; exporting workouts (FIT, ZWO, intervals.icu) and adapting the plan to
  what was done come next (Phases 3-4).
