# 0048 · One engine, two shells: how the code would grow into a hosted service

**Status:** Proposed (2026-12-17). Step 1 is done. Builds on [0028](0028-operations-layer.md) and
[0032](0032-seams-for-other-hosts.md).

## Context
The toolkit may one day also run as a hosted service for many athletes. Whether it will is open: it depends on the
data services allowing it, the legal duties that come with other people's health data, and demand. The structure
should keep that possible without making the local tool heavier.

What is ready: `domain` and most of `plan` touch no files, and every change goes through `ops`. What isn't: most other
packages work with file paths, there is one secrets store per process with no athlete in its keys, the dashboard has
its data built in, and pulls and analyses run while the person waits.

## Decision
- **The shape to aim for:** an engine (training maths, plans, analysis, file adapters) that knows nothing of files,
  accounts or hosting; an application layer (operations, queries, and interfaces for storage and secrets); and thin
  shells on top, the local one (`tl`, `tl serve`, MCP, plain files, the OS keychain) and a hosted one.
- **An athlete is a tenant.** Hosted, every stored row and file belongs to one athlete, enforced by the storage and not
  only by the code. Sharing with a coach would be an explicit permission.
- **In this order, each step useful to the local tool by itself:**
  1. The athlete's data in a folder of its own, apart from the code.
  2. Storage behind interfaces, starting with events and settings. Plain files stay the local implementation.
  3. Two athletes in one process, with tests that nothing passes between them (secrets and caches included).
  4. Folders that match the shape (`packages/`, `apps/`), only once the interfaces exist.
  5. The hosted shell, only once the open questions below are answered.
- **Step 1:** the data is in `data/` in the toolkit's folder, which git ignores, or wherever `TRAININGLOAD_ROOT` says.
  Data kept beside the code, as before, is still found and used there. Data in both places is an error, never a choice
  made for the athlete. Settings are `config.json` at the top of the data folder; `scripts/config.json`, where they were,
  is used if there is no other, so older folders and backups work as they are.

## Open, before step 5
- Do Garmin's and Strava's current terms allow it? A personal API key or the athlete's own browser session doesn't suit
  a service.
- Consent, deletion, breach handling and where the data is kept: health data has stricter rules.
- Who would use it?

## Not now
Accounts, a database, containers and a job queue. They depend on the answers above.

## Consequences
- Backups and exports may be written to neither the data folder nor the toolkit's, which is a git repository.
