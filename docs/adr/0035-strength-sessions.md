# 0035 · A generated plan's strength sessions come from an exercise library, are tailored to the goal, prescribed against the athlete's maxes, and scored by effort

**Status:** Accepted (2026-12-14). Extends [0025](0025-session-library-and-computed-load.md) (the session library and
placement) and [0034](0034-steps-run-reader-pending-result-contract.md) (a session's structure as steps); works with
[0031](0031-minimum-running-dose.md) (the minimum running dose) and the clinician limits of
[0024](0024-event-anchored-plan-generation.md).

## Context
A generated plan has no strength work, and hand-written plans can only say "Strength + core 45 min": no exercises, no
sets or loads, and a guessed 20 TSS. The athlete does strength (single-leg Romanian deadlifts and Bulgarian split
squats, 4×10; squats at a gym) and wants the plan to prescribe it. The prescription should cover the exercises, the
sets and reps, and a load against the athlete's maxes. It should show on the calendar like a ride's intervals, carry
a believable load, and fit the goal (a higher FTP, a faster marathon, an ultra).

The evidence is reasonably consistent for endurance athletes. Heavy strength work (about 3–4 sets of 4–10 reps, near
80–90% of a one-rep max, 2 sessions a week, then 1 a week to maintain) improves cycling and running economy and late
performance without adding bulk. Explosive and plyometric work helps runners' economy most. Reviews: Rønnestad &
Mujika 2014 (cycling and running), Blagrove et al. 2018 (running). Which exercises to use is coaching practice built
on that evidence, and is labelled as such, as 0025 labels its interval formats.

## Decision
- **`plan/strength.py` (pure): the exercise library as data**, like `library.KEYS`. About 20 exercises, each with:
  - an id;
  - a movement pattern: single-leg, squat, hinge, calf/ankle, plyometric, upper pull, upper push, trunk;
  - equipment: bodyweight, dumbbells/kettlebell, or gym (barbell, trap bar, machines);
  - whether it's done one leg at a time;
  - how it's loaded: % of max, added weight, or bodyweight reps/time;
  - flags the clinician limits read: heavy spinal loading, impact, straining against a closed airway;
  - an easier and a harder version.

  The athlete's own routine is in it: single-leg RDL, Bulgarian split squat, back squat.
- **Tailored by goal.** The goal event's discipline (as 0024's profile already reads it) picks a **strength
  profile**: the patterns each phase emphasises and in what order. Each profile's emphasis is:

  | Goal | Emphasis |
  |---|---|
  | Cycling: FTP, time trial, gran fondo | Heavy squat, hinge and single-leg work for force and economy; trunk |
  | Cycling: ultra and multi-day | As above, plus trunk endurance and back, neck and hip stability for long hours in one position |
  | Running: 5k to marathon | Single-leg and heavy calf/soleus work, plyometrics (pogo jumps, bounds) from Build on, hip stability |
  | Running: ultra, trail | As above, plus eccentric quad work (step-downs, slow lowering) for descents |
  | Swimming, triathlon | The run or bike profile for the legs; upper pull and shoulder stability |

  A goal that isn't a race, such as "raise my FTP", is a `test` event made the plan's goal (`goal.event_id`). Its
  discipline picks the profile the same way; a test without one is planned as a time trial (bike) or a 10k (run),
  threshold work either way.
- **Periodised with the plan's phases**, using the same phase names as the endurance sessions:

  | Phase | Sessions a week | Prescription |
  |---|---|---|
  | First 2–3 weeks: adaptation (3 when Base has 6 weeks or more; none in a plan under 6 weeks) | 2 | 3×10–12 at 3 reps in reserve (RIR: stopping with 3 more possible) |
  | Base: maximum strength | 2 | 3–4×4–6 at about 80–85% of max, 2 RIR |
  | Build: power | 1–2 | Fewer heavy sets, plus explosive and plyometric work |
  | Specific and peak: maintenance | 1 | 2–3×3–5, heavy, little volume |
  | Recovery weeks | as the phase | Half the sets, the same load |
  | Taper | none in the last 7–10 days | |

  Within a phase, loads or reps rise each load week, as the endurance key sessions climb their ladder.
- **Load against the athlete's maxes; effort when no max is known.**
  - Maxes are a dated series like thresholds, in `config.json → strength.history`: `tl strength set back_squat=100`
    (kg, from today or `--from`). They can also be estimated from a set of up to 12 reps, e.g. `tl strength set
    back_squat=8x80` gives about 101 kg (Epley). `tl strength` lists the library and the maxes in force.
  - A prescription is reps in reserve, plus kilograms from % of max where a max is known: "Back squat 4×5 @ 82% (≈ 80
    kg), 2 RIR". RIR is the default because it needs no max test, adjusts for tired days, and is the safer way back
    from injury.
  - A max older than 12 weeks is shown as "about", and the plan suggests re-estimating it.
- **The structure is steps, as in 0034, with an exercise step.** It is stored in `steps` as
  `{"e": "back_squat", "sets": 4, "reps": 5, "pct": 0.82, "rir": 2}` (or `"sec"` for a hold, `"side": true` for one
  leg at a time). It is rendered into `structure` in the athlete's units, so the calendar shows what the session
  comprises without a dashboard change:

  > Back squat 4×5 @ ≈80 kg (2 RIR) · Single-leg RDL 3×6/leg @ 16 kg DB · Bulgarian split squat 3×6/leg · Side plank 3×30 s/side

  The calendar's tooltip and day panel already show `structure`.
- **Planned TSS from effort (session RPE).** Strength has no power or pace to score. Its load comes from its working
  time and how hard it is, on the same hours × IF² × 100 scale as every other session:
  - **Working time:** each set's time (reps × about 4 s, or the hold time) plus rests by prescription (2–3 min heavy,
    1 min light).
  - **Effort:** each prescription has an RPE, the session's average of the sets' effort on the 0–10 scale. An RPE maps
    to an IF-like intensity (RPE 5 → 0.65, 7 → 0.75, 8 → 0.80, 9 → 0.88), given in `plan/strength.py`.

  A heavy 45-minute session works out at about 35–45 TSS, an adaptation session at about 25. Today every strength
  session is a flat 20.
- **Placement (`place.py`):**
  - **When:** on the same day as a key session, after it ("hard days hard"), or on an easy day. Never the day before
    a key or long session, and never 2 days running.
  - **Its time:** counts in the weekly hours, like 0031's runs.
  - **Its own limits:** the CTL ramp cap does not cut it. A clinician's limit does.
  - **Two sessions in a day:** strength takes the second slot.
- **Equipment and limits.**
  - `plan.json → strength.equipment` (bodyweight, dumbbells or gym; default dumbbells) says what the athlete has.
  - A trip or camp event can set what's available there with `equipment:bodyweight`.
  - A medical event can limit strength with `strength:bodyweight` (no external load) or `no:strength`. This is how
    "bodyweight only until week 3" after surgery is written, so the plan enforces it instead of a note saying it.
  - An exercise the limits rule out is replaced by its easier version.
- **Without weights.** Where only bodyweight is possible (a limit, or a trip's equipment), a lift that would be
  loaded is done for at least 12 reps at a moderate effort instead of 4–6 heavy ones, and a plyometric exercise is
  left out under a clinician's bodyweight limit (but kept on a trip).
- **Switching it on:** on by default for generated plans, as `"strength": {"sessions": "auto", "equipment":
  "dumbbells"}`; `false` turns it off. `tl plan new --strength off|1|2 --equipment gym` sets both. Hand-written plans
  are unchanged. `tl plan add` and `tl plan edit` take `--exercises back_squat,single_leg_rdl [--stage
  adapt|max|power|maintain]` to write a strength session by hand from the library's ids, within that day's limits.

## Options considered
- **A large catalogue of gym exercises.** Most of it would never be picked. Twenty well-chosen movements, each with an
  easier and harder version, cover the patterns the evidence supports, and are easier to keep correct.
- **Load from % of max only.** Most athletes don't know their maxes, and testing one is a risk the plan shouldn't
  require. RIR works from day one; % of max is added where a max is known.
- **Score done strength sessions by heart rate.** Heart rate badly underestimates strength work, which is why the
  analysis falls back to a flat rate. The planned RPE is a better estimate. Scoring done sessions by it (when a
  strength activity matches a planned one) changes the analysis, so it is left to a later decision: see Consequences.
- **Strength on top of the weekly hours.** It is training time. Counting it keeps "8 hours a week" true.
- **Counting strength towards 0031's bone-health dose.** Heavy and impact work loads bone. For now, plyometrics in the
  running profiles and the minimum runs stay separate. Revisit when strength sessions are recorded and matched.

## Consequences
- Generated plans gain 1–2 strength sessions most weeks, with exercises, sets, reps and loads on the calendar, and a
  planned load that reflects them. `PLAN_VERSION` and the assistant tools' version are bumped; plans built before stay
  as they are until rebuilt.
- New: `plan/strength.py` (pure), an exercise step in `workout.py`, the weekly strength target in `periodise.py`,
  placement in `place.py`, `tl strength [set]` (`ops/strength.py`, `strength.set`, the assistant tool
  `propose_strength_max`), the `no:strength`, `strength:` and `equipment:` limits in `platform/events.py`, `strength`
  in `plan.json`, and `strength.history` in `config.json`. README and RUNBOOK document them.
- `tl plan adapt` keeps to the strength limits: `no:strength` drops a session, `strength:bodyweight` or a trip's
  equipment replaces it with the version that fits (fewer sets if it would otherwise take longer), and a return after
  illness leaves strength out of its gradual week.
- **Done strength sessions.** `tl plan adapt` matches them like any other session, but the athlete doesn't record
  strength on their watch today. Unrecorded sessions would count as missed, and a missed strength session is never
  moved (it isn't a key session) or made up. Recording them (a Garmin strength activity), or a plan match marking
  them done, keeps the record right. Scoring a matched strength activity by its planned RPE instead of the flat rate
  is a follow-up for the analysis (a new ADR, `ANALYSIS_VERSION`).
- **The athlete's current plan.** The hand-written return-to-fitness plan keeps its edited strength sessions. The
  library applies when a plan is generated, or through `tl plan edit --exercises`.
- Tests: the library's integrity (every easier or harder version exists, every profile names real patterns). Placement
  properties: never the day before a key session, none in the taper, limits obeyed. The TSS of known prescriptions.
  The rendered structure.
