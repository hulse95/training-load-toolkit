# 0042 · Security by design: the athlete applies an assistant's changes, and input is limited at the edge

**Status:** Accepted (2026-12-16). Amends [0029](0029-assistant-tools.md): `apply_change` is no longer offered by default.

## Context
A review against the controls of an agent platform built for hostile input (ARTEX: approval gates, untrusted tool
output, confined files, fail-closed start) found that most of them have a counterpart here. Four did not:
- An assistant could propose a change and apply it itself. Only its instructions told it to ask, and text in the data
  (an activity's name) can work against instructions.
- The check for XML entities searched the file's bytes, so a UTF-16 file passed it.
- Compressed files were unpacked without a limit.
- A key was saved to the macOS keychain as a command argument, which every account on the computer can list.

## Decision
- **The athlete applies.** Assistants get the read and propose tools. Changes wait (ADR 0034) until the athlete applies
  them on the `tl serve` dashboard (*Waiting for your yes*) or with `tl changes apply`. Calling `apply_change` anyway
  returns `needs_approval`. `config.json → assistant.may_apply: true` restores the old way; anything but `true`,
  or a config that can't be read, means no.
- **Text in results is data.** The server's instructions and every MCP result say so.
- **The XML parser finds the document type,** whatever the encoding, before anything is expanded.
- **One place unpacks** (`platform/unpack.py`), with a limit, counting what comes out and not what the file claims.
- **Keys reach `security` on stdin,** and are read back to confirm they were kept.
- **The dashboard has a Content Security Policy.** `tl serve` marks its own scripts with a nonce made for each reply;
  the file copy, which has no server to make one, blocks outside content only. Data in the page has every `<` escaped.
- `SECURITY.md` holds the threat model, with what is left open.

## Consequences
- Approving takes one more step than saying yes in the chat.
- An assistant with a shell can still run `tl ... --apply`; its own permission prompts are the control.
- A single activity file over 256 MB unpacked is refused. The largest real ones are a few MB.
- The adapters changed, so `tl data rebuild` converts every extract again, with the same result.
