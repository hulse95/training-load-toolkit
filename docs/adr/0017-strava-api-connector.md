# 0017 · Strava API connector: OAuth on this machine, tokens in the keychain

**Status:** Accepted (2026-12-07); which streams are fetched amended by [0020](0020-richest-samples-never-gps.md). Builds on [0006](0006-connectors.md) (connectors) and [0010](0010-connector-state-and-health.md) (connector state).

## Context
Strava data reached the toolkit two ways: a bulk account export (hours to arrive, the whole history each time) or an
agent saving Strava JSON from an MCP connector into the inbox (only when asked in chat). Neither keeps Strava up to
date on its own. Strava has a public API for a person's own data, behind OAuth with an app the person registers.

## Decision
- **A `strava` connector of kind `api`** (`connectors/strava.py`). `tl refresh` runs it between the inbox and Garmin.
  It requests the same pull window as any source (`service.window`), writes one Strava API JSON file, and the
  existing `strava_api` adapter converts it. Its uids are the export's, so API pulls update the export's records
  field by field (master.merge), never replacing power data with a summary.
- **Set up once, by the person, in their own terminal:** `tl connect strava` asks for the app's client ID and secret
  (the secret read without echo), opens Strava's approval page, and catches the redirect on a one-shot server on
  `127.0.0.1` (`cli/oauth.py`), checking the `state` it sent. It refuses to run without a terminal, so an agent never
  handles these values. `tl connect strava --disconnect` removes them.
- **Credentials only in the OS keychain** (`platform/secrets.py`: macOS `security`, else the `keyring` package): client
  ID, client secret and refresh token. Strava rotates the refresh token; the new one replaces the old. The test suite
  switches the keychain off (`TRAININGLOAD_KEYCHAIN=off`).
- **Only training data is written:** maps, start and end points, the athlete object, descriptions, photos, segment
  efforts and laps are removed before the file is written; from the profile, only FTP and weight.
- **Rate limits are respected:** streams (time, power, heart rate) are fetched newest first, up to a tranche per pull (ADR 0021)
  (default 80), stopping on a 429 or when the read allowance is nearly used. Activities whose streams were fetched
  are remembered in the connector state, so overlapping windows don't ask again. Skipped streams are a note on the run.
- **Not connected is not a failure:** `tl refresh` skips a connector whose `ready()` is false, unless asked for it by
  name (`--source strava` or `connectors.refresh`).

## Consequences
- Strava requires a paid subscription to create an API app (since June 2026). Without one, the connector can't be set
  up; a periodic account export (ADR 0016) remains the free route, and `tl refresh` simply skips Strava.
- After one setup, `tl refresh` keeps Strava current with no export and no browser.
- A `--full` Strava pull fetches every summary but only `max_streams` streams; history's streams come from the export.
- The client secret is passed to `security` as an argument for the moment it runs (visible to the person's own
  processes, never written to disk or logs).
- Tests: `tests/test_strava_connector.py` (a fake Strava and keychain).
