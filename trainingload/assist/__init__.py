"""Tools for AI assistants (ADR 0029): the athlete's data and plan as a catalogue of tools any model can call.

Provider-neutral by construction:
  catalogue.py   each tool once: name, description, JSON Schema input, whether it reads or changes, and its handler
                 (over ops/queries and ops/commands). Nothing here knows about MCP or any vendor.
                 Changes are two steps: a propose_* tool previews and returns a change_id; the athlete then applies
                 it themselves (tl changes apply, or the tl serve dashboard). Only with config.json ->
                 assistant.may_apply is there an apply_change(change_id) tool to do it for them (ADR 0042). The pending changes are kept by
                 ops/pending.py, shared with tl changes pending (ADR 0034).
                 The document tools are there only with assistant.read_documents (ADR 0049).
                 The FIT tools work on files in fit/ in the data folder, and propose like the rest (ADR 0051).
  schema.py      checks a call's arguments against its tool's schema before it runs.
  formats.py     the catalogue as MCP, Anthropic or OpenAI-style tool definitions (most other APIs and agent
                 frameworks take one of these).
  mcp.py         a Model Context Protocol server over stdio (JSON-RPC 2.0, standard library only), for Claude,
                 ChatGPT desktop, VS Code, Cursor, Gemini CLI and any other MCP client.
"""
VERSION = '1.17.2'
