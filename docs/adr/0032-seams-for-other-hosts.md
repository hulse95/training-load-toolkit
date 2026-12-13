# 0032 · One clock, the data folder chosen at the edge, a change log, a swappable secrets store

**Status:** Accepted (2026-12-13). Builds on [0028](0028-operations-layer.md) (one operations layer) and
[0006](0006-connectors.md) (connectors, credentials in the keychain).

## Context
The toolkit runs on one computer for one athlete. It may later run as a service for several athletes, or be driven
more by assistants and schedules than by a person at a terminal. Most of what that would need (sign-in, hosting, a
job queue, another storage layer) depends on decisions not yet made, and would make the local tool heavier for
nothing. A few seams cost little now, improve the local tool, and are the parts that would otherwise mean hunting
through the whole code later:

- **Which day is it** was read from the computer's clock in about 25 places, so a laptop abroad or a server in UTC
  gives the wrong "today" (an athlete in the UK at 00:30 in summer is already a day ahead of UTC).
- **Which data folder** was in practice chosen only by the CLI, but nothing kept it so.
- **Who changed what:** plan revisions are kept, but nothing recorded, in one place, what was changed and through
  which front-end (the CLI, `tl serve`, an assistant's tools).
- **Where credentials live** was the OS keychain, chosen inside each function.

## Decision
1. **One clock** (`platform/clock.py`). `today(paths)` is the athlete's date, in `config.json -> timezone` (an IANA
   name such as `Europe/London`) if set, else the computer's zone, as before. `now()` stamps records (ingests, runs,
   backups) in the computer's local time, as before. Nothing else reads the clock: architecture rule 11. Library
   code takes `today` from its caller.
2. **The time zone also reads files.** With `timezone` set, a FIT, TCX or GPX file or a Strava export (whose times
   have no zone) is read in it, and the zone is recorded in the manifest, so a rebuild reads it the same way
   anywhere.
3. **The data folder is chosen at the edge.** Only `trainingload.cli` calls `paths.default()`; everything else is
   given a `Paths`: rule 12. Another front-end, a test or another athlete's folder is one argument away.
4. **A change log.** Every change written (plan, events, thresholds, event links, `tl data retire/restore/forget/
   unforget`) appends one JSON line to `change_log.jsonl` in the project folder: when, the operation, a summary, the
   files, and the front-end (`cli`, `web`, `assistant`). Recorded inside the change lock, after the change; a
   preview records nothing. `tl changes` shows it.
5. **Secrets go through one store** (`platform/secrets.py`): `get`, `put`, `delete` by (service, account), the
   macOS keychain or the `keyring` package by default; `secrets.use(store)` puts another in place.
6. **Connectors say whether they need the athlete.** `connectors.unattended(key)`: an API, folder or MCP pull can run
   with nobody there; a browser pull needs the athlete's own signed-in browser. `tl sources` shows it.

## Not done
- **Adapters reading bytes rather than paths.** They already parse bytes (`activity_files.parse(name, data, …)`;
  JSON adapters take the parsed document); only a thin wrapper opens the file, and an upload can be written to a
  temporary file first. Changing the adapter package would also change its code hash, so every extract would be
  converted again on the next rebuild, for no gain.
- **Anything that depends on how the toolkit would be hosted** (sign-in, a job queue, a database, containers).

## Consequences
- With no `timezone` set, nothing changes: the same dates and the same files.
- The change log is the athlete's data: git-ignored like the rest, only appended to, and readable as plain text.
- A new clock read or a new `paths.default()` call outside the CLI fails the architecture check.
