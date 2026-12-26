# 0102 · No platform is special: each device judged against itself

**Status:** Accepted (2026-12-26). Amends [0081](0081-readiness-against-recent-weeks.md); follows [0101](0101-ratings-from-any-platform.md).

## Context
Adapters turn every source into one schema, but some of what came after still assumed one platform. The averages behind the
readiness verdict took each night's preferred row whichever device it was from. WHOOP takes HRV in deep sleep and Garmin over the
whole night, and each maker's sleep score is its own sum, so a change of device looked like a change in the athlete. Names,
advice and hints also spoke of Garmin to everyone.

## Decision
- **A reading is averaged and compared only with others from its own device.** For HRV, the night's device. For resting HR and
  sleep score, the one most of the last 7 days' readings are from (`platforms.of_the_week`).
- **Too few readings of its own: no verdict from them**, rather than one against another device's.
- **A baseline window another device measured** is still shown for resting HR, with that device's name, and never judged by. For
  a sleep score it is left out.
- **Hours of sleep and weight stay mixed:** minutes and kilograms mean the same everywhere, near enough.
- **One list of names,** `domain/platforms.py`. A source not in it works all the same.
- **Text for everyone names no platform,** unless it is about that platform's own connector or files.

## Consequences
- For some weeks after a change of device, readiness says less.
- Still particular to a platform: its connector and adapter, `vendor_tss` (power-based only, ADR 0052), the `body_battery_change`
  column, and the browser pull that `tl refresh` waits for. Apple Health's HRV is still not read: it is another measure (SDNN),
  taken now and then, not overnight.
- Only Garmin's and Strava's activities link to a page of their own.
