# 0051 · FIT file tools: a separate toolkit inside the package

**Status:** Accepted (2026-12-18). Phases 1 (the codec, `tl fit info`, `tl fit validate`), 2 (the edits that keep
the structure), 3 (the edits that change it) and 4 (converters, the tools on the `tl serve` dashboard and for assistants) are
built.

## Context
Athletes fix their own activity files with web tools such as fitfiletools.com: a ride split in two by a crash or a
flat battery, a drive home recorded by mistake, a power meter reading 8% high, a clock that jumped to 2089, a Zwift
ride that Garmin Connect won't count towards training status. Those tools upload the file to someone else's server.
This toolkit already reads FIT, TCX and GPX, and runs on the athlete's own machine, so it can do the same work
without the file leaving it.

Today the toolkit only reads activity files, and on purpose never changes a measurement:
- `platform/fit.py` decodes four messages (file_id, session, record, activity) from a field whitelist, and never
  reads position or the serial number (ADR 0020, 0043). It checks the CRC and salvages truncated or unclosed files.
- Corrections (ADR 0036) are an overlay of sport, TSS, race and name. Times, distance, HR and power can't be
  corrected: they are measurements, and extracts are immutable (ADR 0001, 0008).
- The only FIT writer is a test helper (`tests/helpers.fit_file`).

An editor is a different job: it must keep everything in a file, GPS and serial number included, and change only
what the athlete asks. Its rules and the analysis's rules should not be mixed.

## What other tools offer, and what we take
From fitfiletools.com (described by third parties; the site itself renders only in a browser) and comparable tools
(the5krunner, FIT File Editor, Fit-File-Faker):

| Tool there | Here | Phase | Notes |
|---|---|---|---|
| FIT Inspector, file checker | `tl fit info`, `tl fit validate` | 1 | Messages, devices, laps, sessions, problems. GPS shown as a count, never as coordinates. |
| Device Changer | `tl fit device` | 2 | file_id and the creator's device_info. Warns that Garmin's metrics will then credit a device that didn't record it, and that Connect may still refuse an unknown serial number. |
| Sport Changer | `tl fit sport` | 2 | session, laps and the sport message. Reverse of `fit.SPORT`/`SUB_SPORT`. |
| Time Adjuster | `tl fit shift --by/--start` | 2 | Every date_time field; `--utc-offset` changes only `local_timestamp`. |
| Power Booster | `tl fit power --scale 0.92` or `--percent -8` | 2 | Records and every summary that depends on power. |
| Field Stripper | `tl fit strip --what power,heart_rate,cadence,temperature,gps,serial,developer` | 2 | Records and summaries. `--gps` also clears start, end and bounding-box positions. |
| Peak Remover | `tl fit spikes --power-max/--hr-max` | 2 | Values blanked, not records deleted; summaries recomputed. |
| Elevation Setter | `tl fit elevation --gain [--height]`, `--offset` | 2 | A linear ramp for indoor rides. Fixing GPS elevation from a terrain model is deferred: an online lookup would send the route away. |
| Section Remover, trim | `tl fit trim --from/--to`, `tl fit cut --from/--to` | 3 | By time or distance. Laps, session, events and timer time recomputed. |
| (asked for) add laps | `tl fit laps --every 5km/10min/--at …` | 3 | Replaces the laps, keeps the session. |
| File Combiner, join | `tl fit join a.fit b.fit` | 3 | One session, distance continued; a gap becomes a pause. |
| Field Merger | `tl fit merge base.fit --take hr,power from.fit` | 3 | Channels from a second device by timestamp (within 5 s); summaries recomputed. |
| Break Remover | `tl fit fill-gaps` | 3 | Rest records in gaps over 5 s. |
| Corrupt Time Fixer | `tl fit repair` | 3 | Timestamps that jump; a truncated tail; a missing lap, session or activity rebuilt from the records; header and CRC rewritten. |
| Converter | `tl fit convert --format tcx/gpx/csv` | 4 | GPX keeps HR, power and cadence in Garmin's extensions. |
| Start Extender | not planned | – | Needs a map to trace the missing route on. |
| Upload to Strava | not planned | – | Strava's API terms (ADR 0048), and replacing an activity there deletes its kudos and comments. The athlete uploads the file. |
| A file library, bulk upload, presets | already ours | – | The data folder is the library. |

## Proposed design
**A package of its own, `trainingload/fittools/`, that only the command line may import.** It is inside
`trainingload/` so that the architecture check, packaging and coverage cover it.
- `profile.py`: message and field numbers, base types and their invalid values, and the enums we need. Written by
  hand from the published protocol, not copied from Garmin's SDK (its licence doesn't allow it here).
- `model.py`: a file, its definitions and messages, with accessors for records, laps, sessions and devices.
- `codec.py`: `decode(bytes)` and `encode(file)`, **lossless**. Every message, including unknown, developer and
  manufacturer messages, is kept as raw bytes with its definition, and only edited fields are re-encoded. Chained
  files and compressed timestamps are read; an edited file is written with full timestamps. Shares `crc16`, the base
  types and the FIT epoch with `platform/fit.py`.
- `summary.py`: lap and session totals, averages and maxima from the records after an edit. NP, TSS and IF are
  recomputed where the toolkit already knows how (`domain/metrics`), else cleared rather than left stale.
- `validate.py`: structure, order, timestamps that only increase, totals that add up, CRC; and `repair`.
- `edits/`: one module per tool (`device`, `sport`, `shift`, `power` with spikes, `strip`, `elevation`; then `trim`,
  `laps`, `join`, `merge`, `gaps`, `repair`). `edit.py` holds what they share, and `tools.py` names them with their options. Each takes a file and options and returns a new file and a list of
  what changed. Pure: no clock, no I/O.
- `formats/`: TCX, GPX and CSV writers (`tl fit convert --format`).
- `run.py`: the only module with I/O. Reads the inputs, runs an edit, and writes the result.

**Import rules (tools/check_architecture.py):** `fittools` may import `platform` and `domain` only; `cli` may import
`fittools`; nothing else may. Every module but `run.py` is added to the pure list (rule 4). The rule on function
length (15) applies from the start, so the codec, merge and repair are built as named steps.

**The ingest reader is not changed and doesn't use `fittools`.** Two reasons: it is lossy on purpose (no position,
no serial number), which is a promise about what the data folder holds; and an adapter's code is hashed into its
cache key (ADR 0032), so tying ingest to the editor would re-convert every FIT extract whenever the editor changed.
A parity test keeps the two decoders in step on the fields both read; joining them is a later decision.

**What moves:** nothing from ingest. The tests gain `FitBuilder` and `fit_activity` (tests/helpers.py) for files with
everything a device writes; `fit_file`, which ingest's tests use, stays as it is. `domain/devices.py` gains the reverse
lookup the device picker needs (phase 2).

## Command line
`tl fit <tool> <file>… [-o <out>] [options] [--apply] [--json] [--ingest]`, and the same as a command of its own,
`fittools`, for use without a data folder.
- Without `--apply` it shows what would change (before and after: time, distance, laps, averages, devices,
  warnings) and writes nothing; `info`, `validate` and `convert --dry-run` only read.
- The output is a new file: `<name>.<tool>.fit` beside the first input unless `-o` names one. It never overwrites a
  file (a new `platform.files` write that fails if the target exists), and never writes inside the data folder's
  `raw/` or `analysis/`.
- It needs no data folder, takes no lock and is not in `tl changes`: it changes a file the athlete chose, not the
  data folder. `tl.main()` gains a per-command switch so `tl fit` runs without one.
- `--ingest` hands the result to `tl ingest`, which takes its lock and records the change. If the edited file stands
  in for an activity already in the data folder (same start, or overlapping), it says so and proposes
  `tl data forget <uid>` for the original, on the athlete's yes. The original extract stays (ADR 0008).
- GPS stays in the file and in memory; output and `--json` give counts, never coordinates or serial numbers. Before
  `--ingest` or `convert --to gpx` of a file with a track, it suggests `strip --gps`.

## Two kinds of fix, kept apart
| | A correction (ADR 0036) | A file edit (this ADR) |
|---|---|---|
| Changes | how the toolkit counts an activity | the file itself |
| Fields | sport, TSS, race, name | any |
| Where | `activity_corrections.csv` | a new file beside the old |
| Undo | `tl activities uncorrect` | keep the original |
| Garmin, Strava | unchanged | the athlete re-uploads (delete the original there first: both refuse the same start time) |

Docs say which to use: a correction when only the analysis is wrong, a file edit when the file is.

## Phases
1. Codec and `info`/`validate`: byte-for-byte round trip on synthetic files of every kind the toolkit reads
   (multisport, chained, developer fields, compressed timestamps, truncated).
2. Edits that keep the structure: device, sport, shift, power, strip, spikes, elevation.
3. Edits that change it: trim, cut, laps, join, merge, fill gaps, repair. `summary.py` and `validate.py` do most
   of the work here.
4. Converters, then the tools on the `tl serve` dashboard (open a file, preview, save) and as assistant proposals.

## Consequences
- ADR 0020's "never GPS" and ADR 0043's "never the serial number" are scoped to what the toolkit stores. The editor
  reads both so as to keep them in the file, and never stores or prints them.
- Standard library only, as now (`dependencies = []`). fit-tool (BSD-3) was considered as an optional extra and
  set aside: it rebuilds files from the fields it knows, so developer and unknown messages are at risk.
- Tests use synthetic files only, never a real track. Golden TCX, GPX and CSV outputs go in `tests/golden_fit/`
  (`tests/golden/` is the analysis's, which its test clears when it regenerates).
- Docs: a README section, a RUNBOOK section on fixing a file before ingest, a CLAUDE.md row, the architecture tree
  and dependency table.

## Decided while building
- **Device change is in, with a warning** (phase 2): it is the athlete's own file and account, and the warning says
  what Garmin Connect will then do. Only a change to a Garmin device warns.
- **An edit adds no new layout of its own:** a field a layout lacks is added to that layout and to every message in
  it, so the file keeps one definition per local type where it had one (`edit.widen`).
- **An edit is checked before it is written:** decoded again, it must have no error the original hadn't.
- **The edits that change structure add a layout only where one is needed** (phase 3): `structure.settle` defines a
  message's layout again where another is in force for its local type, and writes a compressed timestamp in full
  where its base was taken away. New messages (a session repair builds) go in local type 15. A file nothing was done
  to comes back byte for byte.
- **Laps meet end to end** (phase 3): each ends where the next begins, so they add up to the session; a pause inside
  a lap counts in its elapsed time and not its timer time, as a device counts it.
- **One session only** (phase 3): trim, cut, laps, join, merge and fill gaps refuse a multisport file; splitting one
  into its sports is a later tool. Join refuses files that overlap (that is merge) or are more than a day apart.
- **Converting is `--format`, not `--to`** (phase 4): `--to` is where a trim ends. A converted file is written beside
  the original like an edit, after a preview; a file with errors is refused, to be repaired first.
- **Namespaces as Garmin writes them**: plain names with the namespaces declared on the root (`ns3` for the TCX
  extension), set per document rather than registered in ElementTree, so each writer's output is the same whatever
  else was imported.
- **On the dashboard, the browser holds the file** (phase 4): the page reads the file the athlete picks and sends it
  to `tl serve` (base64 in JSON, up to 32 MB a file, a larger body for these requests only); the reply has the
  preview, and on *Save* the new file, which the browser downloads. `tl serve` writes nothing, so no path is chosen
  on the server, nothing can land over a file or in `raw/`, and no change is logged (the data folder is untouched).
  The tools work on bytes (`fittools/service`) for both front-ends, and `web` may import `fittools`.
- **An assistant works on files in `fit/` only** (phase 4): a model names a file, so the name is checked to be a
  .fit or .fit.gz really inside `fit/` in the data folder (not hidden, not a link), as `documents/` is. Its edits are
  operations (`ops/fit.py`: `fit.edit`, `fit.convert`) and wait in `ops/pending` for the athlete's yes like any change;
  approved, the new file goes beside the original in `fit/` and the change log records it. The preview names each
  file's contents by a short hash, so a file changed before the yes gives a new preview instead of a write. Nothing
  is ingested: that stays the athlete's `tl ingest`. `ops` may import `fittools` for this.
- **Places are unambiguous**: `+10m` is a time and a distance is in km or mi, so a bare `10m` is refused.

## Open questions
- Should `--ingest` replace the original automatically, through a preview, or not at all in phase 1?
- A local terrain model for GPS elevation (about 25 MB a degree square): worth it later?
