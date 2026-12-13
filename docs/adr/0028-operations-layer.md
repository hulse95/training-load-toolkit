# 0028 · One operations layer for every change; the CLI, a local web app and an MCP server are thin front-ends

**Status:** Accepted (2026-12-13). Builds on [0026](0026-plan-adaptation.md) (propose, then apply, keeping the
previous version) and [0014](0014-events-csv.md) (events.csv).

## Context
The toolkit can plan without help: it generates a plan from a race and the hours available (0024, 0025) and adapts
it to what was done and to readiness (0026). What it couldn't do was let the athlete change anything. Adding a trip,
moving a session, recording a new threshold or starting a plan meant editing `events.csv`, `config.json`,
`plan.json` or `sessions.csv` by hand, then remembering what to re-run. In practice an AI agent did those edits, so
the toolkit depended on one: the rules for doing them safely (never change an event id, re-analyse after an event,
keep the previous plan) lived in an agent's instructions, not in code.

Two directions were considered: run without any AI, changing the plan from the toolkit itself; or connect an AI
assistant (an MCP server) so plans and activities can be queried and changed from a chat. They need the same thing
underneath: operations that change the athlete's data safely, which any front-end can call.

## Decision
- **A new package, `trainingload/ops/`: the operations layer.** It holds every operation that changes the athlete's
  files (events, thresholds, the plan), as functions taking plain values and returning a plain dict. It never prints
  or prompts. Front-ends call it; it calls the plan, analysis and dashboard contexts and the platform's file owners
  (`platform/events` for `events.csv`, `platform/config` for `config.json`), which stay the only modules that write
  those files.
- **Every change is proposed, then applied.** An operation called without `apply` validates and returns what it
  would do: the change, any warnings (a key session moved next to another, a bike ride moved into a running-only
  trip), and nothing written. With `apply`, it writes, and a plan change keeps the previous version in the plan's
  `revisions/` as `tl plan adapt` does. The result lists `follow_up`: `analyse` after an event or threshold change
  (the analysis reads both), `dashboard` after a plan change. The front-end runs them, so none is forgotten.
- **Operations in this step:** `events.add` and `events.edit` (an event's id never changes; its links depend on
  it), `thresholds.set` (a dated entry in `thresholds.history`), `plan.new` (a generated plan from a race and weekly
  hours), `plan.move` and `plan.skip` (one session; the changed rows are pinned with why).
- **Front-ends are thin.** They parse input, call an operation, show the proposal, ask (or take an explicit
  `--apply`), and run the follow-ups. Step 1 is the CLI: `tl events add|edit`, `tl thresholds set`,
  `tl plan new|move|skip`, each with `--json`. Later steps add `tl serve` (a local web app on 127.0.0.1: the
  dashboard with forms and buttons, standard library only) and `tl mcp` (a local MCP server for AI assistants; built
  in step 3 with the standard library, see [0029](0029-assistant-tools.md)). Both call the same operations.
- **The engine plans; an AI is a client.** An assistant reads through query operations and changes through the same
  propose/apply operations, with the athlete confirming. It doesn't write files or generate plans itself, so results
  stay reproducible and testable, and the safety rules hold whoever asks.
- **Dates can be written as words.** `today`, `tomorrow` and a weekday (`thu`: the next one, today included) are
  read by `ops/dates.py`, so every front-end accepts the same input.

## Consequences
- The athlete can run the toolkit without an agent for everything an agent did by hand.
- `config.json` is rewritten by `tl thresholds set`: keys, comments (`_comment`) and order are kept, the layout is
  normalised (short lists and objects on one line), and the previous file is kept as `config.json.bak`.
- A hosted, multi-user service isn't part of this. Accounts, hosting and other people's health data are a different
  product; if it comes, the operations layer is what a hosted API would call.
- Step 2, `tl serve` (2026-12-13): `trainingload/web/` holds the server and the JSON-to-operation mapping. Security
  for a server on the athlete's machine: it binds 127.0.0.1, rejects a Host that isn't 127.0.0.1 or localhost on its
  port (DNS rebinding), rejects a foreign Origin, and needs a per-launch token, written into the page it serves, on
  every POST. Follow-ups run before the reply, one change at a time.
- The architecture check gains the `ops` package: it may import plan, analysis, dashboard, domain and platform, and
  only `cli` (and later front-ends) may import it.
