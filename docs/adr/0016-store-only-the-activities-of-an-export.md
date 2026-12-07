# 0016 · A Strava export is stored cut down to its activities

**Status:** Accepted (2026-12-07). Amends [0008](0008-extract-lifecycle.md) (extracts are the raw file exactly as received).

## Context
An extract has been the input file exactly as received. For a Strava account export that is the whole account:
besides `activities.csv` and the activity files, it holds messages, contacts, login history, followers, photos and
routes, none of which the toolkit reads. A first real export was 363 MB, 60 MB of it photos, and every
`tl data backup` carried all of it. Each later export is the whole history again. Repeats were only recognised
after the whole export had been parsed (minutes), and an unzipped export (Safari unzips downloads) wasn't read.

## Decision
- **File adapters may define `trim(src, dest)`.** Ingest stores what it writes instead of the input. The Strava
  export adapter keeps `activities.csv` without its free-text and gear columns (description, private note, gear,
  bike, media) and the activity files its `Filename` column names; nothing else. It accepts the zip or the folder
  it unzips to. The WHOOP export adapter keeps `physiological_cycles.csv` and `workouts.csv`; journal answers and
  the duplicate sleep list are left out.
- **Trimming is deterministic** (entries sorted, fixed timestamps, fixed compression), so one export always gives the
  same bytes, zipped or unzipped. The manifest records the stored file's hash as `sha256` (verify and rebuild use
  it, as before) and the input's as `source_sha256` and `source_bytes`, with `trimmed` saying what was kept.
  `content_sha256` fingerprints the trimmed contents (each entry's name and uncompressed bytes), which a different
  zlib build can't change. An activity file that can't be read (a damaged zip member) is left out and listed in
  `source_files_unreadable`; its activity keeps its summary from `activities.csv`.
- **Repeats are found before parsing:** by the input's hash, then by the trimmed copy's hash, then by its contents.
  `AlreadyIngested` says which extract holds it. The inbox removes such a file, since `extracts/` has it, unless
  that extract is retired: then the file stays, with the `tl data restore` hint. The inbox only takes folders that
  are an unzipped export; other folders in it are left alone.
- **`tl data trim <id>`** cuts down an export stored whole before this. It must convert to exactly the same
  activities, or nothing changes; the original's hash stays in the manifest, so the original is still recognised.
  An export with a damaged activity file is not trimmed. If the swap is interrupted, the original is put back.
  This is the one sanctioned change to a stored extract, done by the toolkit and recorded in the manifest.
- **`tl status` notes** an export stored whole (`tl data trim`) and exports a newer full one supersedes
  (`tl data retire`): each export is the whole history. A newer export read without its activity files
  (`files=no`) doesn't supersede one read with them.

## Consequences
- `extracts/` holds the training data the toolkit uses and no account data it doesn't. The activity files still
  contain GPS tracks; they are the activities.
- An extract of a Strava export is no longer byte-identical to the download, but is reproducible from it.
- Tests: `tests/test_strava_export.py`.
