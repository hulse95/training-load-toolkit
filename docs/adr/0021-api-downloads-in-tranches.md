# 0021 · API connectors download history in tranches

**Status:** Accepted (2026-12-07). Amends [0017](0017-strava-api-connector.md) and [0020](0020-richest-samples-never-gps.md)
(how many samples a pull fetches).

## Context
Fetching every activity's per-second data is thousands of calls (about 3,000 FIT files for one Garmin history).
In one pull that takes hours, risks the services' rate limits (Garmin's are unpublished; Strava allows 100 reads per
15 minutes, 1,000 a day), and loses everything if it fails: a pull's bundle is only written at the end. The first
version took 400 per pull, which also made every everyday `tl refresh` take about 9 minutes until history was done.

## Decision
- **Everyday pulls take a small tranche** (`tranche`: Garmin 50, Strava 80): new activities first, then older ones.
  Each pull's bundle is one extract, so a tranche is stored, and counted by the analysis, as soon as it arrives.
- **`tl pull <key> --backfill`** repeats larger tranches (`backfill_tranche`: Garmin 400, Strava 90), each ingested on
  its own, until the connector reports nothing more (`Pulled.more`). It waits when the service asks
  (`Pulled.wait_s`: Garmin's `Retry-After`, Strava's next 15-minute window), and stops on Ctrl-C, on a wait over an
  hour (Strava's daily allowance), or when a tranche stops early for another reason. A Garmin backfill tranche
  skips the daily data and profile, which don't change between tranches.
- **A tranche that stops part-way keeps what it fetched:** a 429 that outlasts the retries, or a key refused
  mid-pull, ends the tranche; the bundle is still written (`meta.partial`, `meta.error`) and the ids fetched are
  remembered. Garmin's pause between calls doubles after a 429 (up to 5 s) for the rest of the pull.
- **Progress is visible:** the connector's run log records `more`, `left`, `wait_s` and `stopped`; `tl status` says
  history is still being fetched (info) or that the last pull stopped early (warn), and `tl refresh --json` reports
  `more` and `left` per connector.
- Older activities a tranche carries along are listed in `meta.backfilled`, so the "start before since" check
  doesn't flag them.
- A connector opts in with `tranches(settings)`: Garmin through the API, Strava. Browser and file connectors don't.

## Consequences
- Everyday refreshes stay quick (about a minute more while history is being fetched).
- A full history takes ~8 Garmin backfill tranches, or for Strava ~10 per 15-minute window and at most 1,000 a day.
- The extracts are more and smaller; nothing is lost if a tranche fails.
- Settings `max_fit` (Garmin) and `max_streams` (Strava) are replaced by `tranche`; `max_streams` is still read.
- Tests: `tests/test_garmin_api.py`, `tests/test_strava_connector.py`.
