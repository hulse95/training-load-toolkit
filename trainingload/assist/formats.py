"""The catalogue as tool definitions for each kind of client (ADR 0029). The catalogue is the source; these are
views of it.

  mcp        Model Context Protocol tools/list entries, with annotations (readOnlyHint, ...)
  anthropic  the Anthropic Messages API "tools" list
  openai     OpenAI-style function tools ({"type": "function", "function": {...}}), which most other APIs and
             local runtimes (Gemini's OpenAI-compatible endpoint, Ollama, vLLM, ...) and agent frameworks accept
"""
from trainingload import ops
from trainingload.assist import catalogue

FORMATS = ('mcp', 'anthropic', 'openai')


ERROR_SCHEMA = {'type': 'object', 'properties': {'error': {'type': 'string'}, 'code': {'type': 'string'},
                                                'details': {'type': 'array'}}, 'required': ['error']}
OUTPUT_SCHEMA = {'type': 'object', 'anyOf': [ops.RESULT_SCHEMA, ERROR_SCHEMA]}

def annotations(t):
    return {'title': t.title, 'readOnlyHint': t.kind != 'apply', 'destructiveHint': False,
            'idempotentHint': t.kind != 'apply', 'openWorldHint': False}


def mcp(t):
    out = {'name': t.name, 'title': t.title, 'description': t.description, 'inputSchema': t.input_schema,
           'annotations': annotations(t)}
    if t.kind != 'read':   # a change's preview or result: the operations' result contract, or an error
        out['outputSchema'] = OUTPUT_SCHEMA
    return out


def anthropic(t):
    return {'name': t.name, 'description': t.description, 'input_schema': t.input_schema}


def openai(t):
    return {'type': 'function', 'function': {'name': t.name, 'description': t.description, 'parameters': t.input_schema}}


def tools(fmt='mcp', may_apply=False, read_documents=False):
    if fmt not in FORMATS:
        raise ValueError(f"format: one of {', '.join(FORMATS)}")
    return [globals()[fmt](t) for t in catalogue.tools(may_apply, read_documents)]
