# 0057 · The activity log's columns are chosen in the browser

**Status:** Accepted (2026-12-21). Changes which columns [0056](0056-where-the-power-came-from.md) shows: they are now the defaults.

## Context
The activity log had fixed columns. Showing a field already stored meant changing the analysis, the page and their
tests, then a new run. Which columns matter differs per person and changes with what they are looking at.

## Decision
- `recent_activities.csv` carries every text or number an activity stores (`runs.SESSION_FIELDS`, derived from
  `schema.ACTIVITY_FIELDS`) and its best 5 s, 1, 5 and 20 minute power. All of it is in the page.
- `activity_columns.js` lists the columns: label, group, cell, sort value, and whether shown by default. A field
  without a line there gets a column by itself, off until ticked, from the data dictionary's type, unit and text.
- *Columns* above the table ticks them on and off. The choice is kept in the browser like units and theme, as the
  differences from the defaults, so a column added to the defaults later still appears.
- A column with no value in the last 90 days isn't shown, and its tick is greyed out.

## Rejected
- **A setting in `config.json`:** a saved page can't write it, and each change would need a rebuild.

## Consequences
- A new stored field needs its schema line and dictionary entry; nothing in the page.
- The choice is per browser, and a page opened from disk and one from `tl serve` each keep their own.
