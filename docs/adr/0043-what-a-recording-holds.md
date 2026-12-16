# 0043 · Keep what each recording holds, and use it

**Status:** Accepted (2026-12-16). Amends [0041](0041-one-ride-two-devices.md).

## Context
Samples are reduced at ingest, so the master couldn't say what an activity had recorded, nor on what device. Two faults
came from that:
- **Load far too low.** When a speed sensor drops out, Garmin's moving time stops too. A ride with speed in a tenth of
  its samples scored a tenth of its load, as load uses moving time.
- **Copies that drift.** Some speed sensors save rides on their own and sync them later: speed and distance, nothing
  else, with a clock that can be 20 minutes off. ADR 0041 compares times, so it misses a copy once its clock is off by
  more than half the ride.

## Decision
- Activities carry `recorded` (the data types with real samples), `device` (the model) and `signal_gap_s`.
- **Device:** the manufacturer and product numbers from the FIT file, named by `domain/devices.py`. The serial number
  identifies one person's device and is never read. Position stays unread too (ADR 0030).
- **`signal_gap_s`:** riding the moving time leaves out. `load.moving_seconds` adds it, up to the session's duration,
  wherever moving time is used. Missing speed alone proves nothing, as a stop looks the same. It counts when:
  - distance stands still for a minute or more, then jumps ahead at once by what riding would have covered; or
  - speed is missing from the very start for five minutes or more while heart rate is already at the ride's level.
- **Speed-sensor copies:** an outdoor ride with only speed and distance is a copy of a fuller ride from the same source
  that contains it give or take 30 minutes, and isn't shorter. If they don't overlap at all, the distances must agree
  within 5% and the ride must have no other copy. Indoor rides and ones the athlete corrected are left alone.
- These fields describe one file. They aren't counted as data when records compete, and aren't lent, except that two
  sources' records starting within 2 seconds are the same file and share `recorded` and `device`.

## Rejected
- **Full duration whenever speed has gaps:** it would count real stops, in which speed is often missing too.
- **Dropping every ride with only speed and distance:** some are the only record of a ride.

## Consequences
- `tl data rebuild` fills these in for activities already imported, from stored samples and files. Garmin downloads made
  before this kept no device; a Strava export's files name it.
- A late-waking sensor on a ride without heart rate stays undetected.
- Strava's moving time isn't corrected: no such fault has been seen there.
