# 0047 · A package for the athlete's own files

**Status:** Accepted (2026-12-17). Amends 0014, 0015, 0036 and 0044 (where the code that owns these files lives).

## Context
`platform` is meant to be infrastructure that knows nothing about training: folders, files, locks, secrets. It had
also come to hold what `config.json`, `events.csv`, `event_activities.csv`, `activity_corrections.csv` and
`data_reviews.csv` mean: about 1,200 of its 2,200 lines. Because every package may import `platform`, the rules also let a
connector or a file adapter read the athlete's settings and events.

## Decision
- `trainingload/athlete` owns those files, one module each, plus the checks on `config.json` (`config_checks`). It may
  import `platform` only.
- `ingestion`, `analysis`, `dashboard`, `plan`, `ops` and `cli` may import it. `connectors`, `sources`, `store`, `web`
  and `assist` may not: they are given what they need.
- The clock stays in `platform` and reads its one setting, the time zone, itself. Every layer needs the date, so it
  can't depend on a package above it. It is the one exception to "only `athlete.config` reads the config file".
- The FIT reader stays in `platform` too. The Garmin connector and the file adapter both use it, and neither may
  import the other.

## Consequences
- Nothing the toolkit does changes, and no file moves: only where the code is.
- Comments in two modules the adapters depend on changed with it, so the next `tl data rebuild` converts every
  extract once more, with the same result.
