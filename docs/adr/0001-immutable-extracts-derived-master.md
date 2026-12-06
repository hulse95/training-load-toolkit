# 0001 · Raw extracts are immutable; the master is derived

**Status:** Accepted (recorded 2026-12-06; in practice since the first release)

## Context
Data arrives as exports and pulls from vendor services. Their formats change, our understanding of them improves,
and mapping bugs happen. If ingest rewrote or discarded the raw data, every such fix would need a hand migration,
or the data would be lost.

## Decision
Store each received file byte for byte as an extract: read-only, with its SHA-256 recorded in `manifest.json`,
along with the adapter and adapter options used. The master (`master/`) is derived from the extracts and can
always be rebuilt from them with `ingest.py rebuild`, which re-runs each adapter. Analysis runs are derived again
from the master and record its hash.

## Consequences
- A change to an adapter or a schema needs a `rebuild`, never a data migration.
- Refactors can be verified by output: rebuild, re-run an analysis, and compare the files byte for byte.
- Disk use grows with each pull. That is acceptable at this scale (megabytes).
- `verify` detects tampering or corruption, and `rebuild` refuses to run on a hash mismatch.
