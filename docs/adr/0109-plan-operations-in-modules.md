# 0109: The plan operations in modules of their own kind

**Status:** accepted. Builds on [0028](0028-operations-layer.md) and [0108](0108-one-table-of-plan-operations.md).

## Context
`ops/plan.py` had grown to 1,500 lines with every operation on a plan in it, from moving a session to building a new plan.

## Decision
- One module for each kind: `plan_sessions` (move, skip, add, edit, tests), `plan_new`, `plan_settings` (settings, availability, single
  weeks, rebuild) and `plan_revisions` (adapt, undo, end). What they share is in `plan_base`.
- `ops/plan.py` stays as the one place front-ends import from, and only names what is public. Code in `ops` that needs a shared
  helper imports the module that has it.
- The functions were moved as they were, not rewritten.

## Consequences
No operation behaves differently. A test that replaces a helper has to replace it in the module that uses it, not in `ops/plan.py`.
