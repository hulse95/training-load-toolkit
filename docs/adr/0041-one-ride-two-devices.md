# 0041 · Recordings from one source that cover the same time are one session

**Status:** Accepted (2026-12-16). Amends [0005](0005-dedupe-keeps-separate-activities.md).

## Context
ADR 0005 keeps every activity of one source, because a watch can save one ride as two files. It didn't consider a watch
and a bike computer on the same ride, both synced to Garmin Connect: the ride, its hours and its load counted twice.
Parts of a split recording follow each other; two devices' recordings cover the same time, which nobody can ride twice.

## Decision
- After the cross-source step, recordings **from one source** that overlap by half of the shorter or more are one
  session (`combine.one_recording`).
- **Kept:** the longest, or among those at least 70% as long, the one with power, then heart rate, then most data. A
  similar-length recording of the same sport lends it the fields it lacks; a part lends nothing but a race tag.
- **Times:** UTC, as a device without a time zone stores the wrong local time. Stops count: Garmin's `duration` leaves
  them out, so activities carry `elapsed_s`.
- Half, not the 80% used across sources: a device's clock can be minutes off, which matters on a short ride.
- An overlap of 20 to 50% is listed and both count. Recordings of different sports must start within 10 minutes.
- Left alone: sessions added by hand, whose times are rough, and multisport recordings, which contain their legs.

## Consequences
- The master keeps every recording; `merged_from` carries the links, corrections and event matches of those left out.
- A clock off by more than half the ride isn't recognised: the recordings look like separate rides.
- Activities imported before this have no `elapsed_s` until `tl data rebuild`; until then a piece after a long stop can
  still count twice.
