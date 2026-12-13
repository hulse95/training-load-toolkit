# 0033 · Private, all-or-nothing writes; error codes; a data-folder format version; one command

**Status:** Accepted (2026-12-13). Follows [0032](0032-seams-for-other-hosts.md).

## Context
- **Privacy on a shared computer.** The extracts were owner-only, but everything derived from them (the master,
  analysis runs, the dashboard, `events.csv`, `config.json`) was created readable by every account on the computer,
  and the project folder could be browsed by them.
- **Writes.** "Write a temporary file, then swap it in" was written out by hand in about a dozen places, with a
  fixed `.tmp` name (two writers could collide) and nothing flushed to disk before the swap.
- **Errors** were a message and details only, so the web app and the assistant tools had to read English to tell
  "try again shortly" from "connect the service".
- **Format changes** to the data folder were one-off commands (`tl data relabel`), with nothing to say which layout a
  folder is in.
- **Six entry scripts** (`ingest.py`, `garmin.py`, `analyse.py`, `dashboard.py`, `plan.py` beside `tl.py`), all
  covered by `tl` commands.

## Decision
1. **Owner-only by default.** The CLI entry point sets the process umask to 077, so every file and folder the
   toolkit creates (charts and zips included) is readable by its owner only. `tl data private` takes group and other
   access off what is already there (keeping each file's own read/write/run bits); `tl status` warns while the
   project folder is open to others.
2. **One way to write** (`platform/files.py`): `atomic_write` (a unique temporary file, flushed to disk, swapped in
   whole, owner-only), and `write_json`, `write_csv`, `write_text`, `append_line` on it. Only `platform/files` opens a
   file to write: architecture rule 13. Exempt: the adapters' `trim()`, which writes into ingest's private scratch
   folder, moved into place whole (changing adapter code also changes its code hash, so every extract would be
   converted again on the next rebuild).
3. **Error codes.** Every `ToolkitError` has a `code` from `platform/errors.CODES` (`not_found`, `busy`,
   `needs_connect`, `rate_limited`, `unreachable`, `invalid_config`, `invalid_data`, `error`). `--json`, `tl serve`
   and the assistant tools return it beside the message.
4. **A data-folder format version** (`store/layout.py`): `01_Raw fitness files/layout.json`. A change to what is
   stored bumps `LAYOUT_VERSION` and adds a migration; `tl data migrate` runs the ones a folder needs, in order, and
   records each in the change log. The store refuses an older folder until it is migrated, and a newer one outright.
   A folder without the file is layout 1 (today's); the first write stamps it, and backups keep it.
5. **One command.** `scripts/tl.py` is the only entry script: `tl data` (was `ingest.py`/`garmin.py`), `tl analyse`,
   `tl open [run] [--no-open]` (rebuilds the dashboard; was `dashboard.py`) and `tl plan <folder>`. `cli/tl.py` is
   split by command group (`pull`, `status`, `serve`, `events`), and the command line has end-to-end tests.

## Consequences
- Files from before this version keep their permissions until `tl data private` is run (`tl status` says so).
- The analysis summary names `tl analyse` (analysis 3.20); the adapters' help text names `tl ingest`, so their code
  hash changed and the next `tl data rebuild` converts every extract once instead of reusing the cache.
- Anyone running the old scripts gets "No such file"; the `tl` equivalents are listed above and in the changelog.
