# 0064 · Your time: the days you can't train, on a calendar, for every plan

**Status:** Accepted (2026-12-21). Builds on [0061](0061-a-plan-builder-and-a-plan-page.md),
[0062](0062-a-later-plan-holds-its-own-days.md) and [0063](0063-one-plan-at-a-time-and-a-rebuild-from-now.md).

## Context
A generated plan's `availability.csv` already took dates as well as weekdays (a day off, the most hours, one sport,
one session), but only one plan held them, the dashboard asked for one date at a time, and nothing showed them beside
the trips and holidays in `events.csv`. A work dinner, a weekend away or a busy evening is a fact about the athlete's
life, not one plan's: it should hold for the plan in force, the next one, and one not made yet.

## Decision
- **Your time** is `availability.csv` in the data folder (only `trainingload/athlete/availability.py` reads or writes
  it): `date, max_h, sport, slots, notes`, one row a date. Every generated plan reads it over its own
  `availability.csv`, whose weekdays stay its usual week; on the same date, your time wins. `tl plan adapt` reads it
  too.
- **`availability.set`** (`tl availability set 2027-01-14=off 2027-01-16..2027-01-17=1.5:run/1 --note …`, the Plan
  page's calendar, and the assistant's `propose_key_dates`) previews the file with the days changed and each
  generated plan holding a changed date rebuilt from today with them (each date goes to the plan that holds it, ADR
  0062). A hand-written plan isn't rebuilt: its sessions those days that the marks rule out are warned about. Every
  plan is previewed before any is written, and on a failure the plans already rebuilt are put back. On apply, each
  plan's revision keeps the dates it holds as they were (`your_time.json`), so `tl plan undo` puts back those days
  with the plan, and never days marked since or another plan's.
- **A rebuild for a setting or a day starts from the run the plan was last built on** (`plan_meta.json → built_on`,
  which moves, skips and edits keep; named in the scratch copy only), so it changes what was changed and not the starting fitness; `tl plan rebuild` alone
  starts from the latest analysis.
- A session moved, added or edited onto a day marked is warned about, as one over the plan's own availability is.
- **The Plan page's *Your time*** is a month calendar: each day shows its mark (and note), the plan's usual hours for
  it, the events that limit it as bands (travel, holidays, camps, illness, injury, races and tests), and a warning
  where a saved mark rules out a planned session. Under `tl serve`, drag across days (or shift-click; Enter on a day
  for the keyboard), choose *Can't train*, *Limited* (hours, one sport, one session) or *As usual* and a note; the
  days wait, dashed, until *Preview and apply*. The plan builder's new *Key dates* step is the same calendar, and
  `plan.new` takes its `dates` (written to your time on apply).
- Plan builder 1.18, dashboard 1.47. `tl availability` lists the days marked and the limiting events from today;
  `get_your_time` gives an assistant the same.

## Consequences
- Marked days outlive any plan; a plan made later plans around them without being told.
- Recurring evenings stay the plan's usual week (`tl plan availability tue=0.75`); one-off ones are dates.
- A plan built before this keeps its own date rows; your time overrides them on the same day.
