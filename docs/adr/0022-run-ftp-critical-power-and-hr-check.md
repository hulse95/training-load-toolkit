# 0022 · Run FTP is estimated as critical power, cross-checked against heart rate

**Status:** Accepted (2026-12-08). Amends [0019](0019-estimates-ahead-of-sources.md) (how `run_ftp_w` is estimated).

## Context
ADR 0019 estimated running FTP as 95% of the best 20-minute run power. That rule is a cycling convention: even in
cycling, 20-minute and 60-minute power relate only approximately and vary between riders (MacInnis, Thomas & Phillips
2019, *IJSPP* 14(1):38–45, n = 8 trained cyclists). There is no running-specific evidence for 95%. The rule also
rests on a single effort, so it only moves when a hard 20-minute run lands in the window, and after a break from
running it can't tell lost fitness from efforts that simply weren't all-out. Fitness does fall after training stops
(Coyle, Martin & Holloszy 1984, *J Appl Physiol* 57(6):1857–64: VO2max and muscle oxidative enzymes declined over
weeks of inactivity; secondary sources quote the exact percentages differently, so none are relied on here).

## Decision
- **Critical power (`estimate_method` `cp`, the default for `run_ftp_w`).** Each week, the best power at 2, 5, 10 and
  20 minutes in the window (from every run's power curve, so several runs can contribute) is fitted with the
  two-parameter critical-power model, work = W′ + CP × t, by least squares. CP is the asymptote of the
  power-duration hyperbola and separates the intensities at which physiological responses can stabilise from those at
  which they can't (Poole, Burnley, Vanhatalo, Rossiter & Jones 2016, *Med Sci Sports Exerc* 48(11):2320–34). For
  running power, Stryd-derived CP has been found closest to the second ventilatory threshold / onset of blood lactate
  accumulation and predictive of race performance (Dearing & Paton, *Biology of Sport*). It is used as the FTP.
- **A fit is used only if it's plausible:** at least 3 durations, from 5 minutes or less up to 20 minutes, a W′ of 2
  to 50 kJ and a CP below the 20-minute power. Otherwise the efforts weren't all-out (e.g. short bests easier than
  long ones), and the estimate falls back to 95% of the best 20 minutes, saying so in its rule.
- **A heart-rate check, which needs no all-out effort.** From steady runs in the last 90 days (20 minutes or more,
  NP within 5% of average power), a line through (average HR, average power) is read at the run LTHR in force. It
  needs 4 such runs spanning at least 8 bpm; until then it says why not. It is reported beside the estimate
  (`metrics.json → thresholds.compared.run_ftp_w.hr_check`, `summary.md`, the dashboard tile), and when the two are
  more than 8% apart the estimate is marked `uncertain`. The check doesn't replace the estimate: average HR drifts
  with heat, fatigue and duration, and LTHR itself may be stale.
- Cycling keeps `20min` by default (it agreed with Garmin's value); `thresholds.estimate_method` switches either
  field (`{"ftp_w": "cp"}`, `{"run_ftp_w": "20min"}`).

## Consequences
- The estimate calibrates from ordinary training: any hard effort of 2 to 20 minutes moves the fit, and the check
  follows every steady run. It still falls only as old efforts leave the 150-day window.
- Easy runs alone keep CP where it is; the check is what reflects them.
- Tests: `tests/test_thresholds.py`.
