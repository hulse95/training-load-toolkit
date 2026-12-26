# 0101 · Ratings from any platform, on one scale

**Status:** Accepted (2026-12-26). Widens [0092](0092-ratings-from-garmin.md).

## Context
Garmin was the only source of `rated_effort` and `rated_feel`, and the dashboard said so. Other platforms ask the same two
questions and store the answers differently. TrainingPeaks and Intervals.icu have feel the other way round, so a number copied
as it is would turn "very strong" into "very weak".

## Decision
- **One place converts.** `domain/ratings.py` holds each platform's scale; adapters give it the number as stored. Off its scale,
  it is no rating.
- **Read now:** the rating in a FIT file (session fields 192 and 193, Garmin's scale; Suunto's `feeling`, a developer field, only
  under Suunto's application ID) and *Perceived Exertion* in a Strava export.
- **`rated_source` says where it was given:** the maker of the device in a FIT file, else the source. Shown with the rating.
- **A session keeps one platform's answer.** Effort from one and feel from another are two moments, not one opinion. The
  record the session is counted from comes first; in a Strava export, Strava's own column comes before the file's.
- **A bundle must be on our scale.** Outside it, ingest refuses the activity. `docs/SCHEMA.md` has the conversions.

## Consequences
- Ratings still never change TSS.
- Suunto's page doesn't spell out the field's name in the file; it is taken to be `feeling`, its heading. Not tried with a real Suunto file.
- Not read, for want of a file or account to check with: TrainingPeaks' *Workout Summary* CSV (it has `Rpe` and `Feeling`), COROS
  (effort in five steps, in its website's data; not known to be in its FIT files), Polar, Apple Health (whether its export has
  the effort scores is not known), and `perceived_exertion` in Strava's API, which its documentation doesn't list.
- A reversed 1 to 5 can't be told from ours by its range: whoever writes a bundle must convert it.
