# 0006 · Connectors fetch, adapters convert, the CLI hosts the interaction

**Status:** Accepted (2026-12-07)

## Context
Refreshing data took six manual steps: get the pull window, fill four dates into `garmin_pull.js`, paste it into a
signed-in Garmin Connect tab, wait for the download, ingest, analyse. In practice an AI agent ran them. The toolkit
also needs to grow new ways of fetching data (a service's API with OAuth, an MCP server called directly) without
each one reinventing the interaction, or bypassing the immutable-extract pipeline.

## Decision
- A **connector** (`trainingload/connectors/<key>.py`) fetches raw data and returns files (`Pulled`). It declares
  `KEY`, `NAME`, `KIND` (`browser`, `folder`, `api`, `mcp`), `SUMMARY` and `pull(ctx)`.
- **Adapters still do all conversion.** A connector writes what the service returned, in a format an adapter reads,
  so the extract keeps the raw response and `rebuild` re-converts it when an adapter improves.
- Everything a connector needs from the outside comes in `ctx`: the pull window (computed by the ingestion service),
  its settings (`config.json → connectors.<key>`) and a **Host** (`say`, `copy`, `open_url`, `wait_for_file`).
  The CLI provides the terminal Host; tests provide a fake one. Connectors never print or read input.
- `connectors` may import only `domain` and `platform`. Orchestration (pull → ingest → analyse → dashboard) lives in
  the composition root, `cli/tl.py`.
- **No credentials on disk.** Garmin stays browser-assisted: the user pastes one script into their own signed-in
  tab. A future API connector keeps tokens in the OS keychain.
- The **inbox** connector is the bridge for anything else, including an agent using an MCP connector: files dropped
  in `01_Raw fitness files/inbox/` are ingested and removed; failures stay with the reason reported.

## Consequences
- A refresh is `tl refresh` plus one paste. An agent runs the same command (`--no-open`, `--print-script`).
- Adding a source is a connector, an adapter, or both, each one module, with the contract tested by the registry test.
- One failing connector doesn't stop the others; `tl refresh` reports it and exits non-zero.
- Not adopted: unattended Garmin pulls (would need stored credentials or session cookies), and scheduled refreshes
  (pointless until a source can be pulled without the user).
- Tests: `tests/test_tl.py`.
