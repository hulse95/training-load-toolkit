# 0007 · The store orders by observation, checks itself against the manifest, and admits one process at a time

**Status:** Accepted (2026-12-07)

## Context
Three weaknesses in the extracts → master store surfaced in a design review:
1. `merge` replayed extracts in manifest (ingest) order and the later one won. Ingesting an old export after a
   fresh pull overwrote newer values with older ones, and the master depended on the order files arrived in.
2. An ingest writes the extract, up to six master files and the manifest. Each write is atomic and an in-process
   failure rolls back, but a crash between the master and manifest writes left a master holding data the manifest
   didn't list, and nothing noticed. A deleted master was indistinguishable from an empty one, so the next ingest
   would silently build a master from that one file.
3. Nothing stopped two processes ingesting at once. With `tl refresh` run in the background by agents, that is
   realistic.

## Decision
- **Observation time orders values.** Every activity (`_observed`), daily row (`observed_at`) and threshold
  snapshot records when it was observed at the source: `schema.observed_at(meta.pulled_at, ingest time)`, as UTC.
  Per field, the more recently observed value wins; a field only one record holds is kept. A record observed
  earlier than the one held is counted as superseded and can only fill gaps. Ties fall back to manifest order.
- **The master states what it was built from.** `master_meta.json → built_from` holds the manifest's extract count
  and last id. `master.load()` raises "out of step … run `tl data rebuild`" on any mismatch, including a missing
  master with a non-empty manifest. Ingest loads the master first, so it never builds on an inconsistent one.
- **One process at a time.** `store/lock.py` holds an OS file lock (`fcntl.flock`; `msvcrt` on Windows) on
  `01_Raw fitness files/.lock` for a whole ingest or rebuild, and briefly for `master.load()`. Re-entrant within a
  process; waits up to 60 s, then fails with a message naming the holder; released by the OS if the holder dies.
- Master schema 3 → 4. Upgrading is one `tl data rebuild`.

## Consequences
- `rebuild` gives the same master for any manifest order (tested), and an older export can be ingested at any time.
- An interrupted ingest is detected on the next command, with a one-command fix; it is never built upon.
- Readers wait for a writer (up to a minute), so `tl status` during a background ingest is consistent.
- Not adopted: a transaction log or write-ahead journal. The manifest plus immutable extracts already make the
  master re-derivable; detecting the inconsistency and rebuilding is simpler and enough at this scale.
- Tests: `tests/test_store_consistency.py`.
