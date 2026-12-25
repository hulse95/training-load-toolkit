# 0096 · Lab tests are a record, used only through the usual previews

**Status:** Accepted (2026-12-25). Builds on [0028](0028-operations-layer.md), [0087](0087-injury-history.md) and
[0095](0095-zones-you-choose.md).

## Context
A laboratory test gives several results at once: VO2max, two thresholds with their heart rates, a maximum heart rate, often zones.
Only an FTP, a threshold pace and a threshold heart rate had a place here, and nothing said where they came from.

## Decision
- **A file of their own, `lab_tests.csv`**, owned by `athlete/lab_tests.py`: a row per test and sport, with a date and whatever the
  report has. Labs name and measure different things, so every result is optional, and one is enough.
- **Recording a test changes nothing else.** *Use as thresholds* and *Use its zones* open the usual changes (`thresholds.set`,
  `zones.set`) with the test's values filled in, each with its own preview and undo. There is no second way to set either.
- **The second threshold stands in for FTP** (or threshold pace) where the lab gave none, and the form says so. The two are near each
  other but not the same, so it can be changed before the preview.
- **Thresholds before zones.** Zones are kept as shares of the threshold in force (ADR 0095), so a test's zones hold in watts only
  once its threshold is recorded. The form says that too.
- **VO2max is shown over time**, the lab's as points and Garmin's estimate as a line (`metrics.json → vo2max`, from the profiles
  already pulled). Neither is used to score or plan.
- **As private as the injury list.** No assistant tool reads it; the change log and the preview of an undo don't say a result;
  `tl export --tables-only` leaves it out. A backup and a full export have it.

## Consequences
- Taking a test off the list leaves the thresholds and zones set from it.
- `dashboard.html` holds the tests, like the athlete's other health data: it isn't a file to share.
