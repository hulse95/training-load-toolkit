# 0058 · Keep each session's temperature, as context only

**Status:** Accepted (2026-12-21); the 10 minutes became as long as it takes in [0103](0103-until-the-temperature-settles.md). Builds on [0043](0043-what-a-recording-holds.md) and [0057](0057-choose-the-activity-columns.md).

## Context
Bike computers and some watches record temperature. The toolkit noted that they had (`recorded`) but kept no value.
Heat raises heart rate at a given power, so it can explain a poor efficiency figure.

## Decision
- Activities carry `avg_temp_c` and `max_temp_c`, from the samples. The first 10 minutes are left out when at least as
  much follows, as a device brought from a warm room takes that long to settle.
- It is the air around the device: higher in the sun, blind to humidity and airflow, and never the body's temperature.
  Like `device`, it describes one recording and is only shared between two sources' records of the same file.
- It changes no score: not TSS, FTP, efficiency or readiness. The activity log can show it (*Columns*).

## Rejected
- **Adjusting efficiency or load for heat:** the size differs per person and depends on what the device can't see.

## Consequences
- `tl data rebuild` fills it in from stored samples and files.
- A body temperature sensor's values would be fields of their own, never these.
