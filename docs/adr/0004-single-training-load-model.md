# 0004 · One training-load model shared by analysis, plan and dashboard

**Status:** Accepted (2026-12-06)

## Context
Fitness (CTL) and fatigue (ATL) were computed in three places:
- The analysis used the exponential weights `1 − e^(−1/42)` and `1 − e^(−1/7)`.
- The plan builder and the dashboard's what-if calculator used `1/42` and `1/7`.

The plan builder's docstring claimed it used "the same model as analyse.py". It didn't, so a projection drifted
slightly from the history it continued: up to about 0.1 CTL on the example plan.

## Decision
`domain/load.py` is the only definition of the model: the TSS rules, `step()`, `series()` and the constants.
- The analysis and the plan builder call it.
- The dashboard receives the constants in its data (`DATA.model`) instead of hard-coding them.
- The exponential form is kept because it defines the history every existing run reports.

## Consequences
- Projections and what-if results now continue the history exactly.
- Plans rebuilt with `plan.py` may move by about 0.1 CTL. Existing `plan_schedule.csv` files are unchanged
  until they are rebuilt.
- A test checks that the analysis PMC and the plan projection both equal `load.series` / `load.step`.
