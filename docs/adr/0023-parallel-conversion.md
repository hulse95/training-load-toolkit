# 0023 · Conversions run in worker processes; caches are versioned per adapter

**Status:** Accepted (2026-12-09). Amends [0001](0001-immutable-extracts-derived-master.md) (how the master is
re-derived); fetching is unchanged ([0021](0021-api-downloads-in-tranches.md)).

## Context
A rebuild that can't use the cache converts every extract again. Most of that time is reading per-second samples:
a Strava export's thousands of FIT files, and the samples in Garmin API extracts. It is pure Python, so it ran on
one core, and the cache was keyed by one hash of all the conversion code, so changing any adapter re-read every
extract, a large export included.

Fetching is not the bottleneck to parallelise: the services' rate limits (0021) make concurrent requests fail sooner,
not finish sooner.

## Decision
- **The cache is versioned per adapter.** `sources.code_version(adapter)` hashes the adapter, every toolkit module it
  imports (found by reading the imports, so a new dependency is covered without a list to keep), the registry, and
  the schema and stream metrics that every conversion runs. An extract recorded without an adapter, or an unknown
  one, uses a version covering every adapter.
- **`platform/parallel.py` runs independent work in worker processes** (`map_ordered`): results in input order, so
  whatever is built from them is the same as a serial run. Processes, not threads (the GIL); started by spawn, as on
  macOS and Windows. Small inputs, one worker, or a call already inside a worker run serially.
  `TRAININGLOAD_WORKERS` sets the count (1: serial); the default is the CPUs, at most 8.
- **A Strava export reads its activity files in workers** (`READS_IN_PARALLEL`), each worker opening the zip once.
  A file that can't be read fails alone, as before.
- **`rebuild` converts the extracts missing from the cache in workers**, except an adapter that reads in parallel
  itself (a worker can't start a pool), which runs next in the main process. The merge then runs in manifest order,
  exactly as before: only conversion is parallel, never the merge.
- `ToolkitError` pickles with its details, so a rejected bundle in a worker reports the same as in the main process.

## Consequences
- A rebuild with a cold cache scales with the cores, up to the serial parts: the merge, and reducing a Strava
  export's samples to summaries.
- Changing one adapter re-reads only its own extracts; the first rebuild after this change converts everything once.
- Memory: a Strava export's samples are sent back from the workers before they are reduced, as they were held before.
- Tests: `tests/test_pipeline_speed.py` checks that a parallel read and rebuild equal a serial one.
