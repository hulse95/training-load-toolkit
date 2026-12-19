# 0040 · A source's TSS isn't used when it rests on a wrong FTP

**Status:** Accepted (2026-12-16). Amends [0013](0013-sport-specific-scoring.md) (scoring per sport).
Amended by [0052](0052-source-tss-against-an-ftp-you-set.md): against an FTP you set, the margin is 3%.

## Context
A source's power-based TSS was used as given. It rests on the FTP the source held that day, which can be wrong for
weeks: a bad automatic detection or a typo. TSS goes with 1 / FTP squared, so an FTP three times too high scores a ride
at a ninth of its load, and fitness (CTL) is then wrong for months. The source's FTP can be read back as NP / IF.

## Decision
- When the source's FTP is more than a third from the one in force here (ratio above 4/3 or below 3/4), the session is
  scored from NP and the athlete's FTP (method `np`), and its IF is shown on that FTP too.
- The source's TSS stands when there is nothing better: no NP or IF, no FTP here, one that is only back-filled, or one
  that would put the session above IF 1.05, which means ours is the doubtful one.
- A third is wide on purpose. Estimates and sources commonly differ by 5 to 20%, and neither is clearly right there.
- The count and dates are reported. The source's value stays in the master.

## Consequences
- `tss_from_np: false` turns this off along with NP scoring.
- A correction (ADR 0036) still comes first.
