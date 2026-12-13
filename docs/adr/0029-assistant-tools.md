# 0029 · Tools for AI assistants: one provider-neutral catalogue, served over MCP; changes are proposed, then applied by id

**Status:** Accepted (2026-12-13). Step 3 of [0028](0028-operations-layer.md); refines its clause that the MCP server
would be an optional dependency.

## Context
The athlete wants to ask about their training and change their plan from a chat with an AI assistant, without the
toolkit depending on any one model or vendor. Assistants differ in how they call tools: MCP clients (Claude
Desktop and Code, ChatGPT's desktop app, VS Code, Cursor, Gemini CLI, ...) speak the Model Context Protocol; code
that calls a model's API directly passes tool definitions in Anthropic's or OpenAI's shape (which most other APIs,
local runtimes and agent frameworks also accept). A model can also misread a preview, or act without being asked.

## Decision
- **One catalogue, no vendor in it.** `trainingload/assist/catalogue.py` defines every tool once: name, title,
  description, JSON Schema input, kind (`read`, `propose` or `apply`) and a handler over the operations layer
  (`ops/queries` for reads, `ops/commands` for changes). Protocols and vendor formats are views of it.
- **Front-ends are adapters.** `assist/mcp.py` is an MCP server over stdio (JSON-RPC 2.0, protocol versions
  2025-06-18, 2025-03-26 and 2024-11-05, standard library only: no SDK, no dependency to keep in step).
  `assist/formats.py` gives the catalogue as MCP, Anthropic or OpenAI-style definitions (`tl tools --format`), and
  `tl tools call <tool>` runs one from a shell, for any other agent. A new protocol or vendor is one more adapter.
- **Reads are summaries.** `ops/queries.py` answers from the latest analysis run and the plan folder: day, week and
  session numbers, never raw samples or GPS, at most 400 days per call. Whatever a tool returns goes to the
  assistant's provider; the athlete chooses that by connecting one.
- **A change is proposed, then applied by id.** A `propose_*` tool runs the operation without writing and keeps it
  under a `change_id` (`.tl-proposals.json` in the project folder, 30 minutes). `apply_change(change_id)` previews
  again and writes only if the preview is unchanged; otherwise it returns the new preview and id. So the model never
  composes the write itself, and what is written is exactly what the athlete was shown. Only `apply_change` is
  marked as writing (`readOnlyHint: false`), so a client can ask the athlete before it runs. The server's
  instructions tell the model to apply only after the athlete's explicit yes.
- **The engine plans.** Tools expose the toolkit's own rules (`propose_adapt_plan`, `propose_new_plan`); there is no
  tool to write arbitrary sessions.
- **Local only.** `tl mcp` runs on the athlete's computer, started by the client. A remote (HTTPS) server, which web
  chat apps need, is not offered.

## Consequences
- Any MCP client, or any model API through `tl tools`, can read the training data and change the plan, with the
  same rules and safety as the CLI and the web app. `tl mcp --print-config` prints the client settings.
- A tool's description is part of the interface: changing one changes how models use it, so it is reviewed like
  code, and `assist.VERSION` is bumped.
- Results carry `structuredContent` for clients on protocol 2025-06-18 and a JSON text block for all.
