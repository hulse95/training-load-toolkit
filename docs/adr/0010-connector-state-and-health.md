# 0010 · Connectors keep state between pulls; `tl status` reports pipeline health

**Status:** Accepted (2026-12-07)

## Context
The pull window was the only memory a connector had, and it is derived from the master (what a source already
holds), which suits Garmin. API connectors usually need their own: a sync cursor or token from the service, the
last id seen, back-off after rate limiting. Separately, problems the pipeline already recorded (failed date
windows, partial pulls, files skipped, deletions at the source, flat-rate TSS, back-filled thresholds) were spread
over the manifest and run files, and nothing brought them to the user's attention.

## Decision
- `ctx.state` is a dict the connector reads and updates in place. `store/connector_state.py` keeps it in
  `01_Raw fitness files/connectors/<key>.json` next to a log of the connector's last 20 runs (when, ok, files,
  skipped files, notes, error), written by the CLI.
- State is saved **only if everything the pull returned was ingested** (no error, no skipped file), so a cursor
  never moves past data that didn't land. The run is logged either way.
- Keys that look like credentials (token, secret, password, cookie, api key, auth) are refused anywhere in the
  state. Tokens belong in the OS keychain (ADR 0006).
- `tl status` (and `--json → health`) lists what needs attention, each with its fix:
  - `warn`: a failed, partial or file-skipping last run; the newest extract of a source incomplete; the latest
    analysis not reflecting the current active extracts (compared by extract id, not by time); a run the toolkit
    can't read.
  - `info`: activities deleted at the source, retired extracts or forgotten activities, 25%+ of sessions on
    flat-rate TSS, half or more of FTP/LTHR-scored sessions on back-filled thresholds.
- The connector state folder is not needed by rebuild; deleting it only makes the next pull start afresh.

## Consequences
- A Strava API or MCP connector can sync incrementally from a cursor without changing the CLI or the store.
- Silent degradation (a pull that keeps half-failing, an analysis that missed new data) shows up in `tl status`,
  for the user and for agents (CLAUDE.md tells them to mention warnings).
- Thresholds for the `info` notes are constants in `cli/tl.py`; they are prompts, not errors.
- Tests: `tests/test_connector_state.py`.
