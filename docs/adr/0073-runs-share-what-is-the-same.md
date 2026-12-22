# 0073 · Runs share the files that are the same

**Status:** Accepted (2026-12-22). Builds on [0012](0012-backup-and-pruning.md).

## Context
Each analysis is a complete folder that can be read by itself (ADR 0009), and most of what it holds is the history the
run before held too. With 81 runs, 112 of 264 MB were copies of tables and charts another run had byte for byte.

## Decision
- After each analysis, a table or chart that another run holds with the same bytes becomes a second name for that file
  (a hard link; `runs.share`, `files.share`). Every run keeps all its files; the disk holds the bytes once.
- Only what the analysis writes and nobody edits: tables and charts. Never the summary, the dashboard, or your own files.
- The bytes are compared, not trusted from a hash or a date. A disk without hard links keeps its copies.

## Consequences
- Older runs are shared too, the first time. No setting and no command.
- Deleting a run leaves the others' files alone. `tl prune` counts only what a deletion would free.
- The toolkit replaces files and never writes into one, so a new file never changes an old run. A program that writes into
  a run's CSV in place would change it in the runs that share it: copy it out first.
- A copy of the folder by a tool that doesn't keep hard links, and `tl data backup --with-runs`, hold every file whole.

## Rejected
- **A store of tables with runs that point to it:** a run could no longer be read, copied or sent by itself.
- **Compressing old runs:** saves more, but the dashboard and a spreadsheet could no longer open them.
