# 0049 · The athlete's own documents, readable by an assistant only where they allow it

**Status:** Accepted (2026-12-17). Extends [0029](0029-assistant-tools.md), whose tools read summaries of training data only.

## Context
Some of what explains training isn't training data: a surgeon's letter, a physio's exercises, notes, photos of a wound
healing. The athlete wants to keep such files with the rest and ask an assistant about them. They can be the most
private files on the computer, and what an assistant opens goes to the company that runs it.

## Decision
- **One folder:** `documents/` in the data folder, with whatever sub-folders suit. Not `docs/`, which is the toolkit's
  own documentation and is published. The analysis never reads it.
- **Two read tools:** `list_documents` (names, kinds, sizes and dates) and `read_document` (one file, a part at a time).
  The assistant does the understanding; the toolkit neither indexes nor summarises. No tool writes there.
- **Off by default.** `config.json → assistant.read_documents: true` offers them. Until then they are neither listed nor
  run, as with `may_apply` (ADR 0042).
- **Confined.** Only a real file inside the folder is opened: no `..`, no absolute path, nothing hidden, no links.
- **Less is sent.** A photo goes as a smaller copy without its metadata (where and when it was taken). A PDF goes as text;
  a page that is only a scan goes as a picture.
- **Two optional dependencies,** the `documents` extra: pypdf for PDFs, Pillow for pictures. Neither has a counterpart in
  the standard library. Text files need nothing.

## Consequences
- Text in a document can try to mislead an assistant. It still can't write anything without the athlete (ADR 0042), and
  every result says its text is data.
- The setting covers the whole folder. A file that no assistant should see belongs outside it.
- Word files and iPhone HEIC photos aren't read: save them as PDF or JPEG.
- `tl data backup` and `tl export` leave the folder out, as they always have personal documents.
