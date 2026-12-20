# 0054 · Two power meters on one ride: compared, calibrated, and the athlete chooses whose counts

**Status:** Accepted (2026-12-20). Builds on [0041](0041-one-ride-two-devices.md).

## Context
Athletes record an indoor ride on two devices to check that the trainer's power (what Zwift records) and their power
meter's (what the bike computer records) agree, so that an FTP tested on one and rides scored on the other mean the
same. ADR 0041 already counts such a ride once, but keeps whichever recording is longer, which is chance, and says
nothing about the power. Two meters commonly differ by a few percent; each claims 1 to 2%.

## Decision
- Where both recordings of a session (ADR 0041) are rides with power, the analysis compares them
  (`domain/power_meters`): the median, over the best efforts of 5 minutes and longer that both have, of the second
  device's power against the first's. Those efforts happen at the same moment on both, so a device started early or
  stopped late doesn't skew them, as it does a whole-ride average. Without them, the work each recorded.
- A session is comparable when its recordings are within 10% in length and overlap by 90%. Per pair of devices the
  median of the last 10 comparable sessions: within 2% they agree; beyond 5% one needs a zero offset or calibration;
  in between, the TSS of one isn't quite the TSS of the other.
- `power_preference` in `config.json`, device names in order (a part of the model name matches), picks whose
  recording counts among those of similar length, where it has power. Without it, the rule of ADR 0041.
- **Calibration:** `tl power calibrate [<device>] [--against <device>] [--from <date>]` (operation
  `power.calibrate`, previewed, applied on the athlete's yes) writes `power_calibration` in `config.json`: the device's
  scale onto the trusted one's (the summary's median, inverted as needed; the trusted one defaults to the first of
  `power_preference`) from a date (default: the first ride the median rests on). The analysis then multiplies every
  recording of that model from that date (its own rides too, not only those on both) by the scale: average power, NP
  and power curve; the source's TSS and IF are dropped, so the ride is scored from the new NP and the athlete's FTP,
  and estimates and benchmarks read it on the trusted scale. The comparison always uses the recordings as made, so a
  calibration never feeds itself. Fewer than 3 rides, or rides more than 3 points apart, are warned about; a scale
  outside 0.8 to 1.25 is refused (a set-up fault, not calibration). The preview gives the FTP on the trusted scale,
  in case it was tested on the other. `tl power uncalibrate <device> [--from <date>]` takes it out.
- Shown in `metrics.json → power_meters` (Analysis 3.38), `summary.md`, and a dashboard card in *Power & efficiency*
  (dashboard 1.34), only once there is such a ride.

## Consequences
- A calibration is the athlete's: the toolkit suggests it and never applies one on its own, as it changes the TSS of
  every ride on that meter. A meter that drifts (a new trainer, a firmware update) needs a new calibration from that
  date, from rides recorded on both since.
- The FTP itself isn't converted: one tested on the scaled meter is set again on the trusted scale, as the preview
  says.
- Recordings from two sources (Zwift's own upload to Strava and Garmin's, say) are matched by ADR 0005's rules and
  not compared; one source holding both is the usual case.
