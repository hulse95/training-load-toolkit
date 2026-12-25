# 0087 · An injury history that reminds and never limits

**Status:** Accepted (2026-12-25). Builds on [0028](0028-operations-layer.md) and [0071](0071-undo-any-change.md).

## Context
An injury that restricts training is an event with limits, and the plan obeys it. An old one that no longer does had no
place: as an event it would need dates, shade the charts and, if long enough, restart the FTP estimate.

## Decision
- **A list of its own, `injuries.csv`**, owned by `athlete/injuries.py`: where, which side, what, roughly when (free text),
  whether it is resolved, comes back or is being managed, what helps, and notes. Changed on the *Health* page or with
  `tl injuries`, previewed and undone like any change.
- **It reminds, and only of what the athlete ticks.** An entry can name kinds of session that set it off; a planned one gets a
  line on the day's card and in the list. The plan, readiness and load don't read it. What a plan can't show (descents,
  cold) goes in the notes: a reminder that guessed would soon be ignored.
- **Health notes stay where they were put.** No assistant tool reads the list. Its summaries, which go into the change log, and
  the preview of an undo, which an assistant may ask for, don't say what an entry is. `tl export --tables-only`, the copy to
  share, leaves it out; a backup and a full export have it.

## Consequences
- `dashboard.html` holds the list, like the athlete's other health data: it isn't a file to share.
- An injury that flares up is still entered as an event; the two aren't linked.
