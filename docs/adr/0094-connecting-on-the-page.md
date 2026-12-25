# 0094 · Services are connected on the page, and keys go only to the keychain

**Status:** Accepted (2026-12-25). Builds on [0006](0006-connectors.md), [0018](0018-garmin-personal-api.md),
[0028](0028-operations-layer.md) and [0078](0078-refresh-and-each-interval-on-the-page.md).

## Context
Connecting a service needed a terminal (`tl connect`), the last everyday step that did. Typing a key into a web page is only
as safe as where it goes next.

## Decision
- **A *Connections* tile under `tl serve`** lists the services that need connecting, and connects, tests and disconnects them.
  `tl connect` stays.
- **A key goes from the form to the keychain and nowhere else.** The page sends it once, to this computer's own server, and
  empties the field. The service checks it before it is kept. No reply holds it, an error has it taken out
  (`secrets.redacted`), and a bug is told and logged by its type only. It isn't a change, so it isn't in the change log or an
  undo. Without a keychain nothing can be connected.
- **The server is the one that was there** (ADR 0028): this computer only, with the page's token, host and origin checked, and a
  page that may talk to nothing else.
- **An app is approved in the browser,** as with `tl connect`: a one-shot server waits up to five minutes for the service to
  send the browser back, and the request's own state must match. Closing the dialog ends the wait.
- **Not while a refresh or a change runs:** it may be using the credentials being replaced.
- **The web layer still doesn't know the connectors.** `cli/connections.py` is handed to it, as the refresh is. It isn't an
  operation (`ops`), so no assistant tool can reach it.

## Consequences
- A program that already runs as you could read what you type, as it could in a terminal.
- The dashboard file on its own only gives the commands.
