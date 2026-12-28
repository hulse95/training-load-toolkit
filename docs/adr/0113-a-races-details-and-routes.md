# 0113: A race's details and routes

**Status:** accepted. Extends [0014](0014-events-csv.md).

## Context
`events.csv` said when a race is and how long, enough for the analysis and the plan. The website, the start and the route were in the
notes, where nothing can link to them or draw them.

## Decision
- **Short facts are columns of `events.csv`:** `website`, `start_time`, `place`.
  `athlete/race_details.py` says what each may hold. Everything else about a race (tactics, kit, deadlines, time limit) stays in `notes`.
- `website` becomes a link on the page, so only `http` and `https` addresses are taken, and the page checks again.
- **Routes are files, `routes/<event id>/<name>.gpx`,** with a summary beside each (`.json`: length, climbing, heights, 240 points of
  profile), worked out once when it is added by the same code as `tl fit from-gpx` (ADR 0111). A race can have several.
- Adding and removing one is a change like any other: previewed, logged, undone with `tl undo`, in backups. Removing an event removes its routes.
- A route can be a paid file, or start at someone's door. It stays in the data folder, and `tl export --tables-only` leaves it out; an assistant gets its length and climbing, not its positions.

## Not done
- The analysis doesn't read any of it, so runs are unchanged; the page and the tools read these as they are now.
- No map: it would need tiles from a server. Stage plans and times for a route come later.
