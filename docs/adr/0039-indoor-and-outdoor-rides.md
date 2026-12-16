# 0039 · Indoor and outdoor rides: one load, separate efficiency baselines, a named FTP source

**Status:** Accepted (2026-12-16). Follows [0013](0013-sport-specific-scoring.md) (scoring per sport) and
[0019](0019-estimates-ahead-of-sources.md) (estimated thresholds).

## Context
Indoor and outdoor road rides were treated alike everywhere. Small studies find a difference, but no standard size:
- Mieras et al. 2014 (12 recreational riders, 40 km at the same perceived effort): more power outdoors (208 W against
  163 W) and a higher heart rate.
- Jeffries et al. 2019 (20 competitive riders, maximal 20 minutes, same power meter): no significant difference in
  mean power (284 W and 280 W), with power about twice as variable outdoors.
- Lipski et al. 2022 (14 professionals, 1 to 14 minutes): critical power about 19 W higher outdoors, and a gap that
  varied a lot between riders.

Variability matters to EF: it is NP over heart rate, and NP rises with variability. A winter moved indoors could
therefore read as a change in fitness.

## Decision
- **TSS is unchanged.** It measures work against FTP; no study gives a correction that holds for one rider.
- **Cycling EF is split by setting**, `outdoor` and `indoor`, each with its own baseline median and ride count
  (`ef.csv → setting`, `metrics.json → ef.bike.by_setting`). The combined figures stay for existing readers.
- **One FTP, with its source named.** A cycling FTP estimate says which ride it rests on and whether it was indoors
  (`thresholds.compared.ftp_w.effort`). When all-out efforts in both settings within the estimate's window imply FTPs
  more than 8% apart, it says that too (`settings_apart`). Only all-out efforts count, as ordinary training differs
  between settings for other reasons, and after a break (ADR 0027) only efforts since it. Nothing is applied.
- `virtual_ride` and `indoor_ride` are indoor; every other cycling sport is outdoor. The rule lives in
  `analysis/compute.py`, not `domain/schema.py`, which is in every adapter's `code_version`.

## Consequences
- A Strava export has no trainer flag, so a plain ride whose activity file says indoor or virtual takes the file's
  sport. Any other trainer ride its source calls a plain ride counts as outdoor; `tl activities correct <uid> --sport indoor_ride`
  moves it.
- A setting with no qualifying ride in the baseline window has no baseline, and one with few shows how few.
- Critical power is fitted to several efforts, so such an estimate names no ride.
- Running isn't split: treadmill runs are already left out of running EF.
