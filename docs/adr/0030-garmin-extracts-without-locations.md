# 0030 · Garmin extracts are stored without locations, and `tl data trim` removes them from older ones

**Status:** Accepted (2026-12-13). Extends [0016](0016-store-only-the-activities-of-an-export.md) (the one sanctioned change to a stored
extract) to the Garmin adapters; amends [0001](0001-immutable-extracts-derived-master.md) and
[0008](0008-extract-lifecycle.md) in the same way 0016 did.

## Context
Garmin's activity list gives each activity `startLatitude`, `startLongitude`, `endLatitude`, `endLongitude`,
`locationName` and `hasPolyline`, and sometimes min/max bounds. Both Garmin pulls used to strip only the owner fields
(`PII_FIELDS`), so every Garmin extract stored before v0.10.2 holds the coordinates and place name of each activity.
Most runs and rides start at home, so taken together they amount to a home address. A standard code review found
this on 2026-12-13 (Major, Security: data minimisation).

The toolkit never reads these fields. The adapters don't map them, so they aren't in the master, the dashboard,
the analysis runs or anything the assistant tools return (ADR 0029). Even so, they break SCHEMA.md's rule ("don't
copy people's names, owner IDs, photos or locations into the file"). Strava pulls drop the same fields (`DROP`), and
`tl data backup` copies every extract to wherever the user points it.

v0.10.2 stops new Garmin pulls keeping them (`garmin_api.private`, and the browser script `garmin_pull.js`). Extracts
already stored are unchanged, because extracts are immutable (0001). Only one change to a stored extract is sanctioned:
`tl data trim` (0016), which cuts a whole Strava or WHOOP export down to what its adapter reads. It records the change
in the manifest and refuses to proceed if the converted data would differ.

Options considered:
- **Leave them.** They are local, and nothing reads them. But every backup carries them, and the rule stays broken
  for as long as the data is kept.
- **Re-pull in full and retire the old extracts.** Retiring keeps the file on disk, so the locations remain. A fresh
  pull also reaches only what Garmin offers today: browser-pulled history and activities since deleted at Garmin
  would be lost from the active set.
- **Delete and re-pull.** This loses history and changes the store with no record in the manifest, which is what
  0001 exists to prevent.
- **Trim in place, the way 0016 does** (chosen). It uses a mechanism that already exists, has been tested, and keeps
  a record.

## Decision
- **The Garmin adapters (`garmin`, `garmin_api`) define `trim(src, dest)`.** It writes the bundle with every key
  matching `latitude|longitude|polyline|^locationname$` (case-insensitive) removed from each activity, the same
  pattern the connectors use, and nothing else changed. `sources.trimmer()` looks up the JSON adapters as well as the
  file adapters.
- **Deterministic, as 0016 requires.**
  - JSON keeps the source's key order and is written in one fixed form (`separators=(',', ':')`,
    `ensure_ascii=False`). A `.gz` extract is recompressed with `mtime=0` and a fixed compression level.
  - `content_sha256` is the hash of the uncompressed JSON written, so a different zlib build can't change it.
  - The same original therefore always gives the same trimmed bytes.
- **At ingest**, a Garmin bundle goes through `trim` like an export does: whatever produced it (an old copy of the
  pull script, a bundle someone made by hand), the stored extract has no locations. Repeats are still recognised
  before parsing: by the input's hash, the trimmed copy's hash, then `content_sha256`.
- **`tl data trim <id>` accepts Garmin extracts, and `tl data trim --garmin` trims every one that needs it.**
  - Each trim runs as `service.trim` does today. It runs under the store lock; the stored file must match its
    manifest hash; and the original is renamed aside on the same disk and put back if anything fails, Ctrl-C included.
  - The manifest records `trimmed`, `trimmed_at`, `source_sha256`, `source_bytes` and `content_sha256`, so the
    original file is still recognised if it is ingested again.
  - **The check is stricter than for exports:** the trimmed copy must convert to exactly the same whole bundle
    (activities, HRV, resting HR, sleep, thresholds and samples), not just the same activities. Garmin bundles carry
    daily data too, and this trim must change none of it.
  - An extract with no location keys (one pulled with v0.10.2 or later) is left untouched, and marked
    `location_free: true` so it isn't looked at again.
- **`tl status`** has an `info` item for Garmin extracts that are neither `trimmed` nor `location_free`, pointing to
  `tl data trim --garmin`. It is worked out from the manifest alone, never by opening the extracts, so status stays
  fast.
- **Backups made earlier are the user's to replace.** After a trim, `tl data trim --garmin` says that backups made
  before it still hold the locations, and suggests `tl data backup` to a folder they choose, then deleting the older
  backups themselves. The toolkit never touches a backup folder. CLAUDE.md asks an agent to get the user's yes before
  writing a backup anywhere but a folder they named; the same applies here, and an agent never deletes backups.
- **Out of scope:** device activity files (FIT, TCX, GPX) and the activity files inside a Strava export. Their GPS
  track *is* the activity (0016, Consequences), and the toolkit already never reads position from them
  (`platform/fit.py`).

## Consequences
- After `tl data trim --garmin`, the store holds no Garmin location data, and new pulls and ingests never add any.
  The trimmed extracts convert to the same bundle, so the master, every analysis and the golden outputs are unchanged.
- A trimmed Garmin extract is no longer byte-identical to what was pulled, but it can be reproduced from the
  original, and the manifest says what was removed and when. 0001's promise becomes: an extract changes only through
  `tl data trim`, which is recorded, and never in what it means.
- Trimming rewrites each Garmin extract once. The conversion cache gets a new key for each (the hash changes); the
  old entries are pruned at the next rebuild.
- The originals are gone after a trim. That's the point, but it also means the user should know that older backups
  still hold them.
- Garmin extracts stored before the manifest recorded an adapter are Garmin pulls by their source
  (`service.is_garmin`), so they are found and trimmed too.
- Tests: `tests/test_garmin_api.py` (the connectors strip locations) and `tests/test_garmin_trim.py` (ingest trims; a
  trimmed extract converts to the same bundle; a trim is deterministic for `.json` and `.json.gz`; the original is
  still recognised; an interrupted trim puts it back; an extract with no locations is marked and left alone; an
  older extract with no adapter recorded is found; the status item comes from the manifest).
- Docs: RUNBOOK (data → trim), SCHEMA.md (what a Garmin extract holds), README (privacy).
