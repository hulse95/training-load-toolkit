# 0104 · A refresh waits for a browser pull only for those who use it

**Status:** Accepted (2026-12-26). Follows [0102](0102-no-platform-is-special.md).

## Context
Without an API key, Garmin is pulled through the athlete's own browser, and `tl refresh` waits up to 15 minutes for that download.
It did so for everyone, those with no Garmin included, unless they knew to list their connectors in `config.json`.

## Decision
- A connector pulled through the browser is skipped by default when there is data and none of it is from that source. The
  line it prints says how to start.
- It is pulled as before when the folder is still empty (the first hour starts with `tl refresh`), when asked for with
  `--source` or in `connectors.refresh`, and when it has settings under `connectors`.
- Sessions typed in by hand don't count as data here.

## Consequences
- Someone whose first import is another service's export has to run `tl pull garmin` or `tl connect garmin` once.
