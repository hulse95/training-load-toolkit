# 0059 · Name each power meter, by a code made from its serial number

**Status:** Accepted (2026-12-21). Amends [0056](0056-where-the-power-came-from.md) and, for the power sensor only, the
rule of [0043](0043-what-a-recording-holds.md) that a serial number is never read.

## Context
Over Bluetooth, and sometimes over ANT+, a file gives a power meter's serial number but not its make, so the activity
log could only say "Bluetooth power meter". The same meter gives its make on other rides, under the same number.

## Decision
- A power sensor's serial number is read, and only the first 4 characters of its hash kept (`power_meter_id`). That
  tells a person's few meters apart; tens of thousands of serial numbers share each code, so it doesn't give one away.
  The number itself is never stored, shown or exported. Every other device's stays unread.
- The analysis names each meter: the athlete's name for it (`config.json → power_meter_names`, by code), else the
  make it gave on any recording, whichever radio it used. One that never gave a make shows its
  kind and code. The master keeps what each file says.
- Garmin files of the last 90 days in the next pull's window are fetched once more for the code.

## Consequences
- Two meters of one make show the same name until the athlete names them.
- A file can list several: a bike computer looking for its meter briefly logs another sensor's number as one (seen with
  a speed sensor's). Numbers that are another kind of sensor's in that file are passed over, and the meter listed most
  often is taken.
