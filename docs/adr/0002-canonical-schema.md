# 0002 · One canonical schema; sources plug in as adapters

**Status:** Accepted (recorded 2026-12-06; introduced in the data-agnostic work, master schema 3)

## Context
The toolkit started Garmin-only, and the analysis read Garmin field names. Supporting Strava, FIT/TCX/GPX files
and agents pulling through MCP connectors would have scattered per-vendor branches through the analysis.

## Decision
- Define one source-neutral bundle format, `domain/schema.py`, documented in SCHEMA.md.
- Each source is an adapter in `sources/` that converts its raw export into this format. A canonical bundle
  needs no adapter.
- The toolkit computes NP, mean-max power, power TSS and HRV baselines itself, so every source is analysed the
  same way.
- Cross-source duplicates are resolved at analysis time (`domain/combine.py`, config `source_priority`), so the
  master keeps every source side by side.

## Consequences
- The analysis, dashboard and plan builder know nothing about vendors.
- A new source is one module plus one line in the registry.
- A breaking change to the canonical format bumps `CANONICAL_SCHEMA` or `MASTER_SCHEMA` and needs a rebuild.
