# 0092 · The athlete's ratings come from Garmin, and are shown, not scored

**Status:** Accepted (2026-12-25).

## Context
How hard a session felt says what power, pace and heart rate can't. Garmin asks for it after a session (Self Evaluation: perceived
effort and how you felt) or later in Garmin Connect. The toolkit has an `rpe` of its own, but that one replaces the load
(ADR 0036), so a rating read into it would rescore every rated session.

## Decision
- **The rating is read from Garmin,** where the athlete gives it: `rated_effort` (0 to 10) and `rated_feel` (1 to 5), fields apart
  from `rpe`. They never change TSS.
- **It has a call of its own.** The activity list doesn't have it, and the original file doesn't have a rating given later in
  Garmin Connect. Each pull with an API key asks for the last 7 days' sessions, so one given or changed within the week arrives.
  Nothing else of that reply is kept.
- **Shown beside the load:** *Effort* and *Feel* in the activity log, the plan calendar's session pop-up, `tl activities --json`, the
  export and the assistant's `get_activities`. The columns appear once there is a rating.

## Consequences
- About a dozen more calls a pull in a full week.
- Sessions rated more than a week before the first pull aren't read, nor is a rating taken off again in Garmin. The browser pull
  has no ratings.
- Setting effort against load ("harder than the numbers say") waits until there are ratings enough to know what is usual.
