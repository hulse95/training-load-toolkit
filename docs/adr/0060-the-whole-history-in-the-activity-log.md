# 0060 · The activity log holds every session

**Status:** Accepted (2026-12-21). Extends [0057](0057-choose-the-activity-columns.md) from the last 90 days to all sessions.

## Context
The activity log held the last 90 days, so a date filter had little to filter, and a week picked further back in the
weekly chart listed nothing.

## Decision
- The page carries every session of the run, from `activities.csv`, which now has the same fields as
  `recent_activities.csv`, so every column works for old sessions too.
- The last 90 days stay as they were (`DATA.recent`), as other parts of the page mean exactly those. Older sessions
  are rows of values without field names or links, and `data.js` joins both into `LOG`.
- The table shows 25 sessions a page. It and the events list each have a filter bar of their own (`filters.js`: search,
  type or sport, dates), separate from the other pages' date range. A week picked in the weekly chart filters the log
  only when its link is followed.

## Rejected
- **Fetching old sessions when asked:** a page opened from disk has nothing to fetch from.

## Consequences
- The page grows by roughly 0.3 KB a session: about 1 MB for 3,000.
- The plan calendar and the fitness chart's day view list sessions from any date.
