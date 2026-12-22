"""A Model Context Protocol server over stdio (ADR 0029): newline-delimited JSON-RPC 2.0 on stdin and stdout, the
standard library only, no SDK. It offers the catalogue's tools (tools/list, tools/call) and the server's
instructions. Protocol versions 2025-06-18, 2025-03-26 and 2024-11-05 are spoken; the client's is used when it is
one of them, else the newest.

stdout carries only protocol messages: the caller points everything else (logs, analysis progress) at stderr.
"""
import json

from trainingload.assist import VERSION, formats
from trainingload.assist.catalogue import BY_NAME, UNTRUSTED, instructions

PROTOCOLS = ('2025-06-18', '2025-03-26', '2024-11-05')
PARSE, INVALID, NO_METHOD, BAD_PARAMS, INTERNAL = -32700, -32600, -32601, -32602, -32603


class Server:
    def __init__(self, assistant, log=lambda msg: None, name='training-load', title='Training-load toolkit'):
        self.ai, self.log, self.name, self.title = assistant, log, name, title
        self.protocol = PROTOCOLS[0]

    # -------------------------------------------------------------- one message
    def handle(self, msg):
        """A response dict, or None for a notification."""
        if isinstance(msg, dict) and 'method' not in msg and ('result' in msg or 'error' in msg):
            return None   # an answer, and this server asks nothing
        if not isinstance(msg, dict) or msg.get('jsonrpc') != '2.0' or not isinstance(msg.get('method'), str):
            return _error(msg.get('id') if isinstance(msg, dict) else None, INVALID, 'Not a JSON-RPC 2.0 request.')
        mid, method, params = msg.get('id'), msg['method'], msg.get('params') or {}
        if 'id' not in msg:   # a notification: never answered
            return None
        if not isinstance(params, dict):
            return _error(mid, BAD_PARAMS, 'params: expected an object')
        try:
            if method == 'initialize':
                return _ok(mid, self.initialize(params))
            if method == 'ping':
                return _ok(mid, {})
            if method == 'tools/list':
                return _ok(mid, {'tools': formats.tools('mcp', self.ai.may_apply, self.ai.read_documents)})
            if method == 'tools/call':
                return self.call(mid, params)
            if method in ('resources/list', 'prompts/list'):
                return _ok(mid, {method.split('/')[0]: []})
            return _error(mid, NO_METHOD, f'Method not found: {method}')
        except Exception as e:   # noqa: BLE001 - a bug: reported to the client, logged with its type
            self.log(f'mcp: {method} failed: {type(e).__name__}: {e}')
            return _error(mid, INTERNAL, f'{type(e).__name__}: {e}')

    def initialize(self, params):
        asked = params.get('protocolVersion')
        self.protocol = asked if asked in PROTOCOLS else PROTOCOLS[0]
        info = params.get('clientInfo')
        client = info.get('name', 'a client') if isinstance(info, dict) else 'a client'
        self.log(f'mcp: {client} connected (protocol {self.protocol})')
        return {'protocolVersion': self.protocol, 'capabilities': {'tools': {'listChanged': False}},
                'serverInfo': {'name': self.name, 'title': self.title, 'version': VERSION},
                'instructions': instructions(self.ai.may_apply, self.ai.read_documents)}

    def call(self, mid, params):
        name, args = params.get('name'), params.get('arguments') or {}
        if not isinstance(name, str) or name not in BY_NAME:
            return _error(mid, BAD_PARAMS, f'Unknown tool: {name}')
        if not isinstance(args, dict):
            return _error(mid, BAD_PARAMS, 'arguments: expected an object')
        result, is_error = self.ai.call(name, args)
        self.log(f"mcp: {name}{' (error)' if is_error else ''}")
        image = result.get('image') if name == 'read_document' else None
        if image:   # a picture is a content block of its own, so the model sees it; the text says what it is
            result = {k: v for k, v in result.items() if k != 'image'}
        out = {'content': [{'type': 'text', 'text': json.dumps(result, indent=1, default=str)},
                           {'type': 'text', 'text': UNTRUSTED}], 'isError': is_error}
        if image:
            out['content'].insert(1, {'type': 'image', 'data': image['data'], 'mimeType': image['mime_type']})
        if self.protocol >= '2025-06-18':
            out['structuredContent'] = json.loads(json.dumps(result, default=str))
        return _ok(mid, out)

    # -------------------------------------------------------------- the stream
    def serve(self, stdin, stdout):
        if hasattr(stdin, 'reconfigure'):   # MCP is UTF-8 whatever the system's encoding; a stray byte spoils its line only
            stdin.reconfigure(encoding='utf-8', errors='replace')
        for line in stdin:
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line, parse_constant=_no_constant)
            except (ValueError, RecursionError):   # RecursionError: nested thousands deep
                self._send(stdout, _error(None, PARSE, 'Parse error'))
                continue
            if msg == []:
                self._send(stdout, _error(None, INVALID, 'An empty batch.'))
            elif isinstance(msg, list):   # a batch (2025-03-26)
                replies = [r for r in (self.handle(m) for m in msg) if r is not None]
                if replies:
                    self._send(stdout, replies)
            else:
                reply = self.handle(msg)
                if reply is not None:
                    self._send(stdout, reply)

    @staticmethod
    def _send(stdout, obj):
        stdout.write(json.dumps(obj, default=str) + '\n')
        stdout.flush()


def _ok(mid, result):
    return {'jsonrpc': '2.0', 'id': mid, 'result': result}



def _no_constant(name):
    """NaN, Infinity and -Infinity are not JSON: Python reads them, and a number check passes them through."""
    raise ValueError(f'{name} is not a JSON number')

def _error(mid, code, message):
    return {'jsonrpc': '2.0', 'id': mid, 'error': {'code': code, 'message': message}}
