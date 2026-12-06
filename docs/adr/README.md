# Architecture decision records

One file per significant decision: `NNNN-short-title.md`, with sections **Status**, **Context**, **Decision** and
**Consequences**. An accepted ADR is never edited. To change a decision, write a new ADR that supersedes it, and
set the old one's status to "Superseded by NNNN". See `docs/ARCHITECTURE.md → Governance`.

| ADR | Decision | Status |
|---|---|---|
| [0001](0001-immutable-extracts-derived-master.md) | Raw extracts are immutable; the master is derived and rebuildable | Accepted |
| [0002](0002-canonical-schema.md) | One canonical schema; sources plug in as adapters | Accepted |
| [0003](0003-modular-monolith-and-dependency-law.md) | A `trainingload` package of bounded contexts with an enforced dependency law | Accepted |
| [0004](0004-single-training-load-model.md) | One training-load model shared by analysis, plan and dashboard | Accepted |
| [0005](0005-dedupe-keeps-separate-activities.md) | Cross-source dedupe never collapses one source's separate activities | Accepted |
