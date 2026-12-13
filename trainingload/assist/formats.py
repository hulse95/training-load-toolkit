"""The catalogue as tool definitions for each kind of client (ADR 0029). The catalogue is the source; these are
views of it.

  mcp        Model Context Protocol tools/list entries, with annotations (readOnlyHint, ...)
  anthropic  the Anthropic Messages API "tools" list
  openai     OpenAI-style function tools ({"type": "function", "function": {...}}), which most other APIs and
             local runtimes (Gemini's OpenAI-compatible endpoint, Ollama, vLLM, ...) and agent frameworks accept
"""
from trainingload.assist.catalogue import TOOLS

FORMATS = ('mcp', 'anthropic', 'openai')


def annotations(t):
    return {'title': t.title, 'readOnlyHint': t.kind != 'apply', 'destructiveHint': False,
            'idempotentHint': t.kind != 'apply', 'openWorldHint': False}


def mcp(t):
    return {'name': t.name, 'title': t.title, 'description': t.description, 'inputSchema': t.input_schema,
            'annotations': annotations(t)}


def anthropic(t):
    return {'name': t.name, 'description': t.description, 'input_schema': t.input_schema}


def openai(t):
    return {'type': 'function', 'function': {'name': t.name, 'description': t.description, 'parameters': t.input_schema}}


def tools(fmt='mcp'):
    if fmt not in FORMATS:
        raise ValueError(f"format: one of {', '.join(FORMATS)}")
    return [globals()[fmt](t) for t in TOOLS]
