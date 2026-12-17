# 0048 · The athlete's data in a folder of its own, and where each connector may be used

**Status:** Accepted (2026-12-17). Builds on [0006](0006-connectors.md) and [0032](0032-seams-for-other-hosts.md).

## Context
The athlete's files sat beside the code, so the two were hard to tell apart, and only `.gitignore` kept health data out of
the repository. And a connector said how it fetches, but not what its service's terms allow.

## Decision
- **The data is in `data/`** in the toolkit's folder, which git ignores, or wherever `TRAININGLOAD_ROOT` says. Data kept
  beside the code, as before, is still found and used there. Data in both places is an error, never a choice made for the
  athlete.
- **Settings are `config.json`** at the top of the data folder. `scripts/config.json`, where they were, is used if there is
  no other, so older folders and backups work as they are. The templates are in `examples/`.
- **Each connector says where it may be used:** `CLOUD = True` only if a service for other people could use it too, and
  `TERMS`, what the service's terms mean, shown by `tl sources` and `tl connect strava`. Saying nothing means personal use,
  on one's own computer.

## What the terms allow (read 2026-12-17; not legal advice)
- **Files the athlete exports** (the inbox): any use. Strava's API policy (6.6) leaves the right to export one's own data
  alone.
- **Garmin, with a personal key or the athlete's own browser:** their own data and tools only. The key's terms were read
  second-hand.
- **Strava's API:** its policy of June 2026 limits storage to 7 days (6.2) and bars analytics (5.4), AI use (5.3) and any
  MCP server but Strava's (5.16), with no exception for personal use. The connector stays, for the athlete to decide, and
  `tl connect strava` says this before connecting. A Strava export has none of these limits.

## Consequences
- Backups and exports may be written to neither the data folder nor the toolkit's, which is a git repository.
- Terms change: a connector's `TERMS` is checked again when the connector is.
