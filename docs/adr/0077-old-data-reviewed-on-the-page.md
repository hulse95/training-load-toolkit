# 0077 · Old data reviewed on the page, and rides scored on an FTP the source had wrong

**Status:** Accepted (2026-12-23). Builds on [0036](0036-activity-corrections.md), [0040](0040-source-tss-from-a-wrong-ftp.md),
[0044](0044-data-checks.md) and [0052](0052-source-tss-against-an-ftp-you-set.md).

## Context
The Data review page showed the last 90 days. Older findings, and leaving a session out, needed a terminal, and a
finding gave a sentence without the numbers to judge it by. One kind was not found at all: a source whose own FTP was
wrong for some weeks scores every ride of those weeks too high. ADR 0040 sets such a score aside only when that FTP is
more than a quarter off, so a stretch just inside the limit counted in full.

## Decision
- **The limit stays.** Where the athlete's FTP is an estimate, a closer one would replace good scores by poor ones. The
  near misses are raised for the athlete to decide instead (`checks.source_ftp`): the source's FTP (NP / IF) is over 12%
  off the athlete's that day *and*, the same way, off the median of the rides within 60 days, of which there are at
  least five. The second test is what tells a wrong setting at the source from a poor estimate here. Rides up to three
  weeks apart are one finding.
- **A correction can say "on my FTP"** (`tss: ftp`), not only a number. The load is then worked out at each analysis, so
  it follows a threshold entered later. `activities.rescore` writes it for several rides as one change.
- **A preview says what it does to fitness** (`domain/load.effect`): the same CTL sum as the analysis, on the latest run's
  daily load with the change put in. Where the new load isn't known before the analysis (a new sport, a correction taken
  back), nothing is said.
- **The page shows all of it**, by type and by the load in question, beside the nearest sessions like it. Only the last 90
  days count on the tab, so old findings don't ask for attention every day.
- **Leaving out is `tl data forget`** as an operation, for every recording of the session: with one left, the other
  source's copy would count in its place.

## Consequences
- Rides scored on a wrong FTP are raised once, as that, not also as an impossible load.
- The assistant's tools don't rescore or leave out yet.
