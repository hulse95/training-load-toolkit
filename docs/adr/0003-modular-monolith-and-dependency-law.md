# 0003 · A `trainingload` package with an enforced dependency law

**Status:** Accepted (2026-12-06)

## Context
The code had grown into a flat `scripts/` folder of modules that imported each other through `sys.path` changes.
`analyse.py` (490 lines) mixed loading, maths, file writing, a summary and charts in one function. Library code
printed and called `sys.exit`, and there were no tests. Changing one piece meant reading all of it, and nothing
stopped new coupling.

## Decision
- Move the code into one package, `trainingload/`, with contexts `ingestion`, `analysis`, `dashboard` and `plan`.
- Under those sit `sources` (adapters), `store` (repositories), `domain` (the pure core) and `platform`
  (infrastructure). `cli` is the composition root.
- Imports point inward and the graph is acyclic.
- Enforce this, plus purity, output and file-ownership rules, with `tools/check_architecture.py` (standard library
  `ast`) and a unittest suite, both run in CI.
- Keep `scripts/*.py` as thin entry points so the command line doesn't change.

## Alternatives considered
- **Leave it flat and add tests only.** Rejected: tests don't stop coupling from growing.
- **import-linter or pydeps.** Rejected for now: they add a dependency, and the rules needed fit in about 150 lines.
- **Separate installable packages per context.** Rejected: too much ceremony for one maintainer and one machine.

## Consequences
- The refactor was verified byte for byte: every analysis output on the reference data is identical, and a
  rebuild reproduces the master exactly. The only difference is in `run_meta.json`, which records provenance.
- The code hash in `run_meta.json` now covers the whole package rather than one script.
- New code has an obvious home. The checker rejects code in the wrong layer, and a waiver must carry an expiry.
