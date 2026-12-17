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

- **Each connector says where it may be used:** `CLOUD = True` only if a hosted service could offer it, and `TERMS`, shown
  by `tl sources` and `tl connect`. Saying nothing means personal use. The personal connectors stay as they are.

## Two repositories: the public one is the base
- **This repository stays public and complete:** the engine, the importers, the personal connectors, `tl`, `tl serve` and
  local files. It is the desktop version, not a cut-down copy of something else.
- **A hosted service would be a second, private repository** that installs this one as a package, at a pinned version, and
  adds only what hosting needs: sign-in, accounts, billing, a database, background jobs, business connectors. It is
  created when there is code to put in it, not before.
- **What both need goes here first.** The private repository never holds a changed copy of a file from this one; where it
  needs different behaviour, this one gains a seam. Its tests run against each new version of this one.
- **Seams still missing here:** secrets kept per athlete, storage behind interfaces (step 2), and a way for another
  package to register connectors.
- **Tried (2026-12-17):** a throwaway package installed this one unchanged and changed two made-up athletes' events from two
  threads at once. Nothing mixed, and each had the date of their own time zone. Only events and dates were tried.

Considered instead:
- *A private full version, with a public copy made by removing parts* (PostHog, Dagster): needs tooling to sync, and a
  mistake in it publishes private code.
- *Two full repositories kept in step:* GitLab did this, and proposed a single codebase because of the duplicated work and
  merge conflicts.
- *One public codebase for both* (Plausible): the simplest, if the hosting code may be public too.
- *A private fork:* not possible, since a fork of a public GitHub repository is public.

## What the services' terms allow (read 2026-12-17; not legal advice)
- **Files the athlete exports** (the inbox): any use. Strava's policy (6.6) leaves the athlete's right to export alone. A
  hosted service would start here.
- **Garmin, personal key or browser:** one person's own data and tools (the key's terms read second-hand). A service needs
  Garmin's business programme, as a connector of its own: Starter is push only with no history, Enterprise is paid.
  The published agreement (the version for China; the international one could not be read) bars competing with Garmin
  and needs permission to earn from the API.
- **Strava's API:** not for a service. Its policy of June 2026 limits storage to 7 days (6.2) and bars analytics (5.4), AI
  use (5.3) and any MCP server but Strava's (5.16). It makes no exception for personal use, so `tl connect strava` says so
  before connecting.

## Open, before step 5
- Which agreement Garmin would offer, and its rules on AI and on competing products.
- Consent, deletion, breach handling and where the data is kept: health data has stricter rules.
- Who would use it?
- The licence. MIT lets anyone host this commercially. Versions already published stay MIT whatever is decided later.

## Not now
Accounts, a database, containers and a job queue. They depend on the answers above.

## Consequences
- Backups and exports may be written to neither the data folder nor the toolkit's, which is a git repository.
