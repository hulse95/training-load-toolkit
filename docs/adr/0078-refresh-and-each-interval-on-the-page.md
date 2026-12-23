# 0078 · Refreshing from the page, and each interval of a planned session

**Status:** Accepted (2026-12-23). Builds on [0028](0028-operations-layer.md),
[0072](0072-time-in-zones-and-the-sample-store.md) and [0074](0074-how-closely-a-session-was-kept-to.md).

## Context
Two everyday questions still needed a terminal or an assistant. New data came in only with `tl refresh`. And a session's
pop-up gave its hard minutes against the plan as one total, so three intervals of which the last was given up looked much
like three held a little too easy.

## Decision
- **Refresh is a background job of `tl serve`** (`web/refresh.py`), one at a time, whose messages the page asks for each
  second. A pull can take minutes, longer than a request should. It holds the same lock as a change, so nothing is
  written while the numbers are being replaced; starting it again joins the one running.
- **It does what `tl refresh` does**, with the same code (`cli/pull.py`), handed to the server as a function: `web` knows
  nothing of connectors. With nobody at a terminal it opens no browser and waits for no download, so a source fetched
  through the athlete's own browser is skipped, saying what to do instead.
- **The page isn't reloaded by itself.** The result says what came in, and a button shows the new numbers.
- **Intervals are placed, not detected** (`domain/intervals.py`). The plan says how many there are, how long, and how far
  apart. The recording is searched for the windows of those lengths, in order, that fit best. Looking for changes in power
  instead finds hills and traffic lights, and needs settings for each kind of session. Lap marks aren't used: many
  sessions have none, or one a kilometre.
- **The target is the plan's**, on the FTP or threshold pace the activity's zones were worked out with, and on the same
  signal: power, else speed, else heart rate, which lags and says so.
- **Read when asked for.** The pop-up asks `tl serve`, which reads that one recording. Nothing is added to the runs or the
  page, and a saved copy keeps the totals.

## Consequences
- An interval is on target within 3% of its range. Stopped early, broken up and not done are told apart.
- Where a session was ridden quite differently from the plan the closest matches are shown, with a note when they don't
  stand out from the rest.
