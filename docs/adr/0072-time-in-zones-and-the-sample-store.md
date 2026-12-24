# 0072 · Time in zones, and the sample store it needs

**Status:** Accepted (2026-12-22). Builds and replaces [0011](0011-stream-store.md).

## Context
A plan is made of minutes in zones ("5x8 at threshold" is 40), but only hours and TSS were compared with it: a ride an
hour long with the right TSS counted as done whether or not the intervals were. The samples that would tell are in the
extracts, reduced to averages at ingest. ADR 0011 designed a store for them, to be built with its first use. This is it.

## Decision
- **Zones have one definition** (`domain/zones.py`): their bounds, a planned workout's minutes in each and a recording's.
  The plan builder and the analysis both use it.
- **The sample store** (`store/streams.py`): `raw/master/streams/<source>/<id>.json.gz`, one activity's time, power, heart
  rate, speed, cadence, distance, altitude and temperature; never position, nor power a source only estimated. Derived, so
  deleting it loses nothing.
- **Its index holds each activity's spread**: the seconds at each watt, speed and heart rate. Seconds standing still are left
  out; when that is most of the recording they are kept apart (`still`) and count only if the session's moving time has room
  for them (a trainer that sends no speed, not a watch left running). That depends on no threshold,
  so every analysis zones all of history without opening a sample file, and a new FTP needs nothing read again.
- **The analysis brings the store up to date first** (`ingestion/samples.py`), reading only new imports; ingest and rebuild
  don't touch it. A retired import or a forgotten activity's return makes the store again from the start. If it can't be
  written, the analysis goes on without time in zones and says so.
- **From a Strava export only the activities no other source has samples of** are read.
- **What counts:** rides by power; runs by speed where pace is used for TSS (flat, not trail); either by heart rate
  otherwise, against the thresholds in force that day. Power and speed are averaged over 5 seconds, gaps over 10 seconds
  are pauses, and time standing still is left out. Power from a calibrated meter (ADR 0054) is judged on the trusted scale.
- **Planned against done:** a session's work is the zone from Z3 up it has most minutes in, counted with everything harder.
  The calendar and `tl plan adapt` say "Threshold or harder: 38 of 40 min". It changes no session's status and no
  proposal yet: those rules should follow once there are weeks of real comparisons to set them by.
- **Other sports** (added 2026-12-24) go by heart rate, against the LTHR that isn't running's; a session without heart
  rate has no zones. The card has them together as *Other*.

## Consequences
- Differs from ADR 0011: no `has_streams` on activities (the index says), and on for every source rather than chosen per
  source, since only one copy of each session is kept. About 40 KB an activity: some 110 MB for 2,900. The first analysis
  after this reads everything, a minute or two; later ones add under a second.
- Heart rate follows effort by a minute or so, so sessions zoned by it show less of short intervals, and say so.
- Sessions planned without steps (written by hand) have nothing to compare.
- Next uses of the store: heart rate drift on long rides, finding intervals, core temperature.
