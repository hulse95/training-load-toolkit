# 0045 · One export of everything, described by the toolkit's own definitions

**Status:** Accepted (2026-12-16).

## Context
The athlete could back the toolkit up (ADR 0012), but a backup is for the toolkit: raw extracts and a manifest that only
this code reads. There was nothing to open, hand to a coach, or take to another platform. Strava, Garmin, WHOOP and Google
each offer an account export; what they get right and wrong shaped this one:

- The EU's guidelines on data portability (WP242) ask for commonly used open formats (they name XML, JSON and CSV) "along
  with useful metadata at the best possible level of granularity". Garmin's export is JSON files with no dictionary, and
  its forum shows people asking for one.
- The Library of Congress prefers platform-independent, character-based formats for datasets, and names CSV.
- Strava keeps the original activity files, often FIT: what other platforms import.
- Google Takeout puts a page in the archive that says what is in it.

## Decision
`tl export <folder>` writes one zip:

| Folder | What | Format |
|---|---|---|
| `README.html` | every folder, table and column, for a person | HTML, no scripts |
| `datapackage.json` | the same for software: types, units, keys, hashes | Data Package v2 |
| `training/` | the latest analysis: sessions once each, load, fitness, sleep | CSV |
| `sources/` | each source's records before merging | CSV |
| `your-files/` | all that the athlete wrote (the same list a backup uses) | as they are |
| `samples/` | second by second, one file per activity, with an index | CSV |
| `originals/` | every import as stored; an imported zip laid out as its files | FIT, GPX, TCX, JSON, CSV |

- **It grows by itself.** The tables come from `runs.TABLES`, `domain/schema.py` and the records themselves, so a new field
  or dataset is exported without a change here. Tests fail until a new table, folder or file is placed or left out on
  purpose, and until every new column has a meaning and a unit in `domain/dictionary.py`.
- **The layout has a version** (`ops/export.VERSION`): minor when something is added, major when something is renamed,
  removed or redefined. `tests/export_layout.json` holds the names, so neither happens unnoticed.
- **Everything by default, less on request.** `--tables-only` leaves out the samples and the originals, which can hold GPS
  tracks. Forgotten activities are in no table, only in the original files. Derived data is included, though the law
  doesn't require it: it is what the athlete comes here for.
- **Private.** Owner-only, refused inside the toolkit folder, checked after writing, nothing left after a failure. It
  isn't encrypted: Python's standard library can't write an encrypted zip. The command and the README say so.

## Rejected
- **Parquet, for the samples:** smaller and typed, but it needs a library to write and can't be opened by hand.
- **SQLite:** one file and preservable, but not something to open in a spreadsheet. Anyone can load the CSVs into it.
- **Excel:** a sheet stops at 1,048,576 rows, and it changes ids and dates.
- **FIT files built from samples:** a file no device wrote, passing for a recording. The originals are there.
- **The backup with a README:** restoring needs exact stored files; reading needs tables. Each does its own job.

## Consequences
- With per-second samples and original files, an export is larger than the data folder and takes a minute or two.
- `samples/` holds what came as JSON from a connector. Samples that exist only in a FIT, TCX or GPX file are in that file.
- An export can't be restored from. `README.html` points to `tl data backup`.
