# 0083 · Undo covers which activities count, and a write cut short can be undone

**Status:** Accepted (2026-12-23). Builds on [0071](0071-undo-any-change.md); replaces its second consequence.

## Context
Leaving an activity out, bringing it back and adding a session by hand were not in *Undo a change*. Someone who left out
the wrong ride and pressed Undo would undo some earlier, unrelated change. Plan files were copied over in place, so a computer
that went off at that moment could leave half a `plan.json`, which `tl plan undo` then refused to read. An undo cut short
could not be run again.

## Decision
- These changes live in the manifest, which can't be put back whole: it also lists the imports since. `change.json` keeps
  their opposite instead (`reverse`: which activities, and whether undoing makes them count or leaves them out).
  `tl data forget` and `unforget` go through the same operations.
- A change with nothing left to undo is passed over. A file an undo cut short had already put back is accepted as it is.
- Files are copied with `files.copy`, which replaces the file whole or not at all; the architecture check refuses
  `shutil.copy2` and the like. A plan's kept version is filled under a hidden name and named last, so half of one is never offered.
- `tl plan undo` works when the plan's own files can't be read, and `tl status` says when they can't.

## Consequences
- Each file is whole, but a plan is several files: cut short between two of them, some are new and some old. The version
  before is complete, and `tl plan undo` puts it back.
- A pull, a refresh and an extract retired are still not undone from here; the preview names those that are newer.
