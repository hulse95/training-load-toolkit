# 0018 · Garmin through the Personal API, with the browser pull as fallback

**Status:** Accepted (2026-12-07). Builds on [0006](0006-connectors.md) (connectors), [0010](0010-connector-state-and-health.md)
(connector state) and [0017](0017-strava-api-connector.md) (API credentials in the keychain).

## Context
Garmin data came only through the browser: `tl` copied a script for the person (or an agent with Claude in Chrome) to
run in a signed-in Garmin Connect tab, then waited up to 15 minutes for the download. It works, but it needs a person or
a browser agent every time, and it relies on Garmin Connect's undocumented web endpoints.

In October 2026 Garmin opened a **Personal API** to individuals: a personal API key, created in Garmin Connect web
(Settings → Personal API Key), valid for 30, 90, 180 or 365 days and shown once. The key is exchanged at
`personal.connectapi.garmin.com` for an access token valid 24 hours (no refresh token), which is sent as a bearer token
to read-only endpoints. Garmin publishes the paths (its Apache-2.0 Python client) but not the response shapes or rate
limits.

## Decision
- **One `garmin` connector, two methods.** With a key connected, `tl pull garmin` and `tl refresh` use the API
  (`connectors/garmin_api.py`); without one, the browser pull as before. `connectors.garmin.method` (`auto`, `api`,
  `browser`) overrides the choice. Same source key, same pull window, same connector state.
- **Same bundle, same uids.** The API pull writes the browser pull's schema-1 bundle. A new adapter, `garmin_api`
  (method `api`), recognises it by `meta.source` and delegates to the `garmin` adapter, so activities keep their uids
  (`garmin:<activity id>`) and daily rows their source (`garmin`) whichever way they arrived. Only the extract's name
  says how: `<YYYY-MM-DD-HH-MM>_garmin_api_<mode>`.
- **The key only in the OS keychain** (`platform/secrets.py`, service `trainingload-garmin`), with the expiry date the
  person chose. Set up by the person in their own terminal: `tl connect garmin` reads the key without echo, checks it
  with Garmin (it must yield a token), and only then stores it. Access tokens are never stored: each pull asks for one.
  `tl connect garmin --disconnect` removes the key from the keychain (it stays valid at Garmin until deleted there).
- **Unknown shapes are handled, not guessed silently.** Each daily dataset has an ordered list of path variants: the
  web app's paths, whose responses the browser pull already reads, then the paths Garmin's client documents, read
  tolerantly. A path Garmin doesn't offer the key (403/404) moves to the next; the first that answers is remembered in
  the connector state. A response with items that yields no rows is recorded as a failed window ("response not
  recognised"), which `tl status` reports. `tl connect garmin --check` lists which paths answer, with field names and
  types only, never values, so a mismatch can be fixed without sharing data.
- **Gentle on an undocumented limit:** every call is paced; 429 and 5xx are retried with back-off (honouring
  `Retry-After`, at most 60 s); a 401 renews the token once, then asks for a new key.
- **Expiry is visible:** `tl status` warns 10 days before the key expires, and after.

## Consequences
- With a key, a Garmin refresh needs no browser, no clipboard and no agent in Chrome; `tl refresh` runs unattended.
- The person renews the key at most yearly (`tl connect garmin` again).
- Garmin's own personal client is not a dependency: the toolkit keeps its stdlib-only HTTP and its keychain rule (the
  client caches tokens in a file).
- Data a personal key isn't offered is listed in the bundle (`meta.unavailable`) and named once in the pull's note;
  the browser pull remains available for it (`connectors.garmin.method: "browser"`).
- Checked against a real key: activities, HRV, resting HR (`heartRate.restingValue`), sleep, HR zones and weight are
  read; FTP and the running threshold pace are not offered, so they come from earlier snapshots or config.
- **Samples from FIT files:** the connector downloads each activity's original file once and keeps its per-second
  samples, never the file nor its GPS track; ingest computes the power curve from them where Garmin gives none.
  Which activities and channels: ADR 0020. The FIT reader moved to `platform/fit.py` so the connector can use it.
  Feeds the run FTP estimate (ADR 0019).
- Tests: `tests/test_garmin_api.py` (a fake Garmin and keychain, both path variants, retries, expiry, `--check`).
