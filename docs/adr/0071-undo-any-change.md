# 0071 · Undo any change to your own files

**Status:** Accepted (2026-12-22). Builds on [0028](0028-operations-layer.md).

## Context
Only a plan had earlier versions. `config.json` kept one (`.bak`), events, corrections, reviews and your time none, and
the change log has a sentence, not the values. A change made on a yes to the wrong preview could only be typed back.

## Decision
- `ops.changes`, which every operation that writes goes through, takes the athlete's own files before the operation and
  keeps those it changed, byte for byte, in `history/<id>/` with the hash of each before and after (`ops/history.py`). The files
  are those a backup calls the athlete's own, plans included. The last 200 changes are kept.
- `tl undo` (`changes.undo`; *Tools → Undo a change*; `propose_undo_change`) puts them back, the last change or one by its id.
  It previews first, like any change, and all the files go back or none do.
- **Nothing written since is lost.** A file that is no longer as the change left it stops the undo: a later change is named
  to undo first; an edit by hand is left alone. Plan changes are undone in order, since plans share the days between them.
- An undo is kept as a change too, so undoing it by its id redoes what it undid.
- `tl plan undo` stays: it knows a plan's sessions and reaches further back.

## Consequences
- Deleting an archived plan isn't kept: it was asked to be gone. Earlier changes to it may still be in `history/` until they age
  out.
- Activities added or removed and extracts retired or forgotten live in the raw data and have their own commands. When one
  is newer than what `tl undo` would undo, the preview says so.
- A backup holds `history/`; an export doesn't.
