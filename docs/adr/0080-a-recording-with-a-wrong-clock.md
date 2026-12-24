# 0080: A recording with a wrong clock is left out, not merged

**Status:** Accepted (2026-12-23). Builds on [0041](0041-one-ride-two-devices.md) and [0044](0044-data-checks.md).

## Context
Two sources' records are one session when they overlap by 80% of the shorter. A file whose first point carries its
device's zero date (1980, before a GPS has the time) seems to last decades, so it overlaps every session since by 100%:
one such file replaced them all, and nothing said so.

## Decision
- A recording that starts before 1990, or lasts over 14 days, has a wrong clock (`combine.wrong_clock`). It is stored as
  it came, and the analysis leaves it out: it neither counts nor merges. The import says so, and `tl check` lists it
  (`clock`) until its times are corrected or it is left out for good. Sessions added by hand are not held to this.
- A recording of over three days isn't the same session as one under a quarter of its length: a device left on doesn't
  replace the sessions recorded meanwhile. Shorter ones still take in their parts, as a second device on a long ride does.
- A file dated in the future is named at import. It counts from its day on, as before.

## Consequences
The good part of such a file doesn't count until its times are corrected. A device left on for one to three days can
still take in what was recorded within it.
