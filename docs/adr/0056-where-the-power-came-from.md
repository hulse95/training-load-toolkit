# 0056 · Say which sensor a session's power came from

**Status:** Accepted (2026-12-21). Builds on [0043](0043-what-a-recording-holds.md) and [0054](0054-two-power-meters-on-one-ride.md).

## Context
`device` is what recorded a session (a bike computer, a watch, Zwift), not what measured its power. Two rides on one
bike computer can have power from different meters, which don't read alike.

## Decision
- Activities carry `power_meter`, from the FIT file's device_info: a bike power sensor over ANT+ or Bluetooth, else an
  ANT+ trainer. It is the make ("Stages"), or "Bluetooth power meter" where the file gives none, as bike computers
  often don't over Bluetooth. Only set when the recording has power. The serial number is never read.
- Like `device` it describes one file, so it is shared only between two sources' records of the same file. When a
  session without power takes it from another device's recording, `power_meter` says whose (its meter, else its device).
- The dashboard's activity log shows *Power source* in place of *Recorded*: the meter, else the recording device, with
  a note that the file doesn't name one (Zwift never names the trainer). `recorded` stays in the data.
- Garmin files fetched before this kept no sensor. The next pull fetches those of the last 90 days in its window once
  more; `tl data rebuild` fills in what a Strava export's files name.

## Rejected
- **Fetching all of Garmin's history again:** thousands of downloads for sessions the activity log doesn't show.
- **Guessing the meter** from the bike or from other rides: wrong as soon as a meter is swapped.

## Consequences
- Two Bluetooth meters of different makes look the same here.
