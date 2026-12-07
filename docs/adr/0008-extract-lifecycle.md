# 0008 · Extracts are never deleted; retirement and tombstones are manifest records

**Status:** Accepted (2026-12-07)

## Context
The store could only grow. A bad extract (wrong file, faulty sensor) could only be removed by editing the manifest
by hand, which breaks the guarantees in ADR 0007. A full pull listed activities deleted at the source
(`merge.missing_from_source`), but nothing could act on that, so deleted rides kept counting towards load forever.
A design review also flagged that every pull becomes an extract even when it changes nothing, so the log grows
with the number of pulls rather than the amount of data.

## Decision
- **Extract files are never edited or deleted.** Corrections are records in the manifest, applied by `rebuild`,
  and each can be undone:
  - `retire <extract>` / `restore <extract>`: the entry gets `"retired": {at, reason}` and `rebuild` skips it.
    Earlier values for its activities come back (the observation order of ADR 0007 still holds among the rest).
  - `forget <uid>…` / `unforget <uid>…`: manifest `"tombstones": {uid: {at, reason}}`. Ingest and rebuild leave
    those activities out, whichever extracts hold them, including later pulls; ingest warns when that happens.
  - `deleted` lists what the latest active full pull of each source no longer returned and that isn't already
    forgotten; `forget --deleted` applies it. Deletions at the source are never applied without a person choosing.
- Every lifecycle command runs under the store lock: change the manifest, rebuild, and on a failed rebuild put the
  manifest back. `master_meta.json → built_from` now pins the active extracts and tombstones (a digest), so any
  disagreement between the two is caught by the ADR 0007 check.
- **No compaction of the extract log, for now.** Skipping a pull that changes nothing looks free, but under
  observation ordering it isn't: that pull is the evidence that the values were still current at its time. Without
  it, an older export ingested later could win over values the source had re-confirmed since. The cost of keeping
  them is small (an incremental Garmin pull is a few KB, and `rebuild` reuses cached conversions). If rebuild time
  ever matters, the answer is a periodic master snapshot that rebuild starts from, not dropping extracts.

## Consequences
- A bad import or a deleted ride is one reversible command, and the audit trail (who, when, why) is in the manifest.
- `tl status` mentions activities no longer at their source; agents are told to ask before retiring or forgetting.
- Forgetting is per activity; a "forget everything before date X" or per-source retirement can be built on the same
  records if it is ever needed.
- Tests: `tests/test_lifecycle.py`.
