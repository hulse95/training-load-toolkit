# 0070 · A manifest that can be put back together

**Status:** Accepted (2026-12-22). Builds on [0001](0001-immutable-extracts-derived-master.md) and
[0008](0008-extract-lifecycle.md).

## Context
`manifest.json` was the only list of the extracts: their hashes, adapters, options and dates, what was retired and what was
forgotten. A review on a copy of real data found that without it `tl data rebuild` read "no manifest" as "no extracts", left a
master with no activities and reported success. Cut short, it stopped every command with a Python error.

## Decision
- **Missing or damaged is an error, not empty.** `load_manifest` returns a new manifest only when `extracts/` holds nothing.
- **Each extract says what it is.** Its manifest entry is also `extract.json` in its folder, and the forgotten activities are
  also in `forgotten.json`. `save_manifest` writes those first, then keeps the manifest it replaces as `manifest.prev.json`, then writes the new one. The stored source file stays
  read-only and untouched.
- **A rebuild refuses to leave something out.** If an extract describes itself but the manifest doesn't list it, `tl data
  rebuild` stops, and `tl status` and `tl data verify` say so. A folder without `extract.json` is an ingest that stopped
  before it finished, as before.
- **`tl data recover`** puts the manifest together from what can be read: the manifest, else the previous one, else nothing, then
  each extract's own entry where its file still has the hash it gives. It previews; `--apply` writes it, keeps a damaged
  file as `manifest.damaged-<time>.json` and rebuilds the master. Files that don't match are left out, named and never deleted.

## Consequences
- An existing data folder gets its `extract.json` files at the next pull, ingest or rebuild.
- With the manifests and `forgotten.json` all gone, forgotten activities count again, and `recover` says so.
