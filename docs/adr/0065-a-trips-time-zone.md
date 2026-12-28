# 0065 · A trip's time zone: today and file times follow the athlete

**Status:** Accepted (2026-12-22). Builds on [0032](0032-seams-for-other-hosts.md) (one clock in the athlete's time
zone) and [0064](0064-your-time-days-you-cant-train.md).

## Context
`config.json → timezone` fixes which day it is, wherever the toolkit runs. On a trip that is the wrong day for half of
it: in Los Angeles on a London setting, every command is a day ahead from 16:00, so `tl plan skip today` skips
tomorrow's session and today's counts as missed; in Tokyo, the morning's ride is after "today" and left out of the
analysis. Files without a zone (GPX, TCX, some FIT files, a Strava export) were dated in home time while Garmin and the
Strava API dated the same ride where it was, so the day a trip's ride counted on depended on which source won. An
Apple Health export dated every night in the zone the phone was in when exported. And the dashboard took today from
the browser, which on a trip is neither.

Changing `timezone` for the trip and back works, but is easy to forget, and the whole history is read in the trip's
zone meanwhile.

## Decision
- A travel, holiday, camp or block row in `events.csv` may have a `timezone`: where the athlete is on those days.
  `clock.today` is that place's date on them (a day is the trip's when it is one of the trip's dates there), and the
  configured zone's otherwise. The clock reads the trips itself (the architecture lets it, as it reads the one setting),
  never raising: a bad row is `tl events`' problem to report.
- Adapters reading files without a zone get a "tz" of home and trips (`Europe/London;2026-12-26..2027-01-08=America/
  Los_Angeles`), kept in the manifest as before, so a rebuild reads each file as it was read. Each moment is dated in
  the zone that applied then. Apple Health's times are read in that zone too, unless a workout gives its own.
- *Since 2026-12-28* a race may have one too; within a trip, the race's counts on its days.
- The dashboard is given the home zone and the trips, and works out today the same way in the browser, so a page
  opened days later still agrees with `tl`.
- `tl status` warns when this computer's clock is in another zone than the one `tl` dates today in: the sign of a trip
  without a zone (or a move).
- Dedupe compares two records of one session over 27 h of local time, not 14: on a trip one source may give the ride's
  local time where it was and another at home, up to 26 h apart.

## Consequences
- Adding a zone to a trip changes "today" from then on, and the files ingested after it; files already stored keep
  the "tz" they were read with (a rebuild reads them as before).
- Records of when something happened (`clock.now`: an ingest, a run) stay in this computer's time.
- A moment belongs to the trip when its date there is one of the trip's dates. Flying out and back, the day a
  flight lands can be shorter or longer than 24 h: that is the calendar, not a mistake.
