"""Tools for AI assistants (ADR 0029): one catalogue, its formats, the MCP protocol, and propose -> apply."""
import io, json, unittest

from tests.helpers import CONFIG, TempRoot
from trainingload.assist import catalogue, formats, mcp, schema
from trainingload.ops import pending
from trainingload.athlete import events as events_mod


class Catalogue(unittest.TestCase):
    def test_every_format_has_every_tool_with_a_valid_schema(self):
        names = [t.name for t in catalogue.TOOLS]
        self.assertEqual(len(names), len(set(names)))
        for fmt in formats.FORMATS:
            defs = formats.tools(fmt, may_apply=True, read_documents=True)
            self.assertEqual(len(defs), len(names))
        for t in catalogue.TOOLS:
            self.assertIn(t.kind, ('read', 'propose', 'apply'))
            self.assertTrue(set(t.required) <= set(t.params), t.name)
            self.assertLessEqual(len(t.name), 64)
            self.assertTrue(t.name.replace('_', '').isalnum())   # every provider accepts these names
        writes = [t['name'] for t in formats.tools('mcp', may_apply=True) if not t['annotations']['readOnlyHint']]
        self.assertEqual(writes, ['apply_change'])   # only apply writes
        self.assertEqual(formats.tools('openai')[0]['function']['parameters']['type'], 'object')
        self.assertIn('input_schema', formats.tools('anthropic')[0])

    def test_schema_check(self):
        s = catalogue.BY_NAME['propose_move_session'].input_schema
        self.assertEqual(schema.problems(s, {'date': 'thu', 'to_date': 'sat'}), [])
        self.assertTrue(schema.problems(s, {'date': 'thu'}))                        # to_date required
        self.assertTrue(schema.problems(s, {'date': 'thu', 'to_date': 'sat', 'slot': 'x'}))
        self.assertTrue(schema.problems(s, {'date': 'thu', 'to_date': 'sat', 'slot': True}))
        self.assertTrue(schema.problems(s, {'date': 'thu', 'to_date': 'sat', 'extra': 1}))
        self.assertEqual(schema.problems(s, {'date': 'thu', 'to_date': 'sat', 'slot': 2.0}), [])


class Flow(unittest.TestCase):
    def setUp(self):
        self.t = TempRoot(CONFIG).__enter__()
        self.changed = []
        self.ai = catalogue.Assistant(self.t.paths, self.changed.append, may_apply=True)

    def tearDown(self):
        self.t.__exit__(None, None, None)

    def test_a_threshold_can_be_proposed_as_temporary(self):
        r, err = self.ai.call('propose_threshold', {'from': '2026-01-30', 'ftp_w': 235, 'temporary': True})
        self.assertFalse(err, r)
        self.assertIn('Temporary, until a test.', r['summary'])

    def test_propose_writes_nothing_and_apply_writes_exactly_that(self):
        r, err = self.ai.call('propose_add_event', {'name': 'Fondo', 'start': '2027-04-17', 'type': 'race', 'priority': 'A'})
        self.assertFalse(err)
        self.assertFalse(r['applied'])
        self.assertEqual(events_mod.read(self.t.paths)[0], [])
        r, err = self.ai.call('apply_change', {'change_id': r['change_id']})
        self.assertFalse(err)
        self.assertTrue(r['applied'])
        self.assertEqual([e['name'] for e in events_mod.read(self.t.paths)[0]], ['Fondo'])
        self.assertEqual([x['follow_up'] for x in self.changed], [['analyse']])

    def test_a_proposal_is_used_once(self):
        r, _ = self.ai.call('propose_add_event', {'name': 'Fondo', 'start': '2027-04-17', 'type': 'race'})
        self.ai.call('apply_change', {'change_id': r['change_id']})
        r, err = self.ai.call('apply_change', {'change_id': r['change_id']})
        self.assertTrue(err)
        self.assertIn('propose it again', r['error'])

    def test_a_stale_preview_is_not_applied(self):
        r, _ = self.ai.call('propose_add_event', {'name': 'Fondo', 'start': '2027-04-17', 'type': 'race'})
        stale = r['change_id']
        other, _ = self.ai.call('propose_add_event', {'name': 'Fondo', 'start': '2027-04-17', 'type': 'race'})
        self.ai.call('apply_change', {'change_id': other['change_id']})   # the same event, written meanwhile
        r, err = self.ai.call('apply_change', {'change_id': stale})
        self.assertTrue(err)   # now a duplicate: refused, and nothing written twice
        self.assertEqual(len(events_mod.read(self.t.paths)[0]), 1)

    def test_proposals_last_a_day_then_expire(self):
        now = [1000.0]
        ai = catalogue.Assistant(self.t.paths, pending=pending.Pending(self.t.paths, now=lambda: now[0]), may_apply=True)
        r, _ = ai.call('propose_add_event', {'name': 'Fondo', 'start': '2027-04-17', 'type': 'race'})
        now[0] += 20 * 3600   # tonight's proposal, approved in the morning
        self.assertEqual([x['id'] for x in pending.Pending(self.t.paths, now=lambda: now[0]).list()], [r['change_id']])
        r2, _ = ai.call('propose_add_event', {'name': 'Gravel', 'start': '2027-06-05', 'type': 'race'})
        now[0] += (pending.TTL_H - 20) * 3600 + 1
        r, err = ai.call('apply_change', {'change_id': r['change_id']})
        self.assertTrue(err)
        self.assertEqual(r['code'], 'not_found')
        self.assertEqual(events_mod.read(self.t.paths)[0], [])
        r, err = ai.call('apply_change', {'change_id': r2['change_id']})   # the later one is still good
        self.assertFalse(err, r)
        self.assertEqual([e['name'] for e in events_mod.read(self.t.paths)[0]], ['Gravel'])

    def test_a_problem_is_an_error_result_not_an_exception(self):
        r, err = self.ai.call('propose_add_event', {'name': 'X', 'start': 'someday', 'type': 'race'})
        self.assertTrue(err)
        self.assertIn('not a date', r['error'])


class Protocol(unittest.TestCase):
    def setUp(self):
        self.t = TempRoot(CONFIG).__enter__()
        self.srv = mcp.Server(catalogue.Assistant(self.t.paths, may_apply=True, read_documents=True))

    def tearDown(self):
        self.t.__exit__(None, None, None)

    def session(self, *msgs):
        out = io.StringIO()
        self.srv.serve(io.StringIO('\n'.join(m if isinstance(m, str) else json.dumps(m) for m in msgs) + '\n'), out)
        return [json.loads(x) for x in out.getvalue().splitlines()]

    def test_nan_and_infinity_are_not_json(self):
        rs = self.session('{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"get_status","arguments":{"x":NaN}}}',
                          '{"jsonrpc":"2.0","id":2,"method":"ping","params":{"x":-Infinity}}')
        self.assertEqual([r.get('error', {}).get('code') for r in rs], [mcp.PARSE, mcp.PARSE])

    def test_handshake_list_and_call(self):
        rs = self.session(
            {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2024-11-05', 'capabilities': {}}},
            {'jsonrpc': '2.0', 'method': 'notifications/initialized'},
            {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list'},
            {'jsonrpc': '2.0', 'id': 3, 'method': 'tools/call', 'params': {'name': 'get_events', 'arguments': {}}},
            {'jsonrpc': '2.0', 'id': 4, 'method': 'tools/call', 'params': {'name': 'nope'}},
            {'jsonrpc': '2.0', 'id': 5, 'method': 'ping'},
            'not json')
        self.assertEqual([r.get('id') for r in rs], [1, 2, 3, 4, 5, None])   # the notification isn't answered
        self.assertEqual(rs[0]['result']['protocolVersion'], '2024-11-05')     # the client's version, when spoken
        self.assertIn('apply_change', rs[0]['result']['instructions'])
        self.assertEqual(len(rs[1]['result']['tools']), len(catalogue.TOOLS))
        self.assertFalse(rs[2]['result']['isError'])
        self.assertNotIn('structuredContent', rs[2]['result'])                 # not in 2024-11-05
        self.assertEqual(json.loads(rs[2]['result']['content'][0]['text']), {'events': [], 'problems': []})
        self.assertEqual(rs[3]['error']['code'], mcp.BAD_PARAMS)
        self.assertEqual(rs[4]['result'], {})
        self.assertEqual(rs[5]['error']['code'], mcp.PARSE)

    def test_newer_protocol_gets_structured_content_and_an_unknown_one_the_newest(self):
        rs = self.session(
            {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2099-01-01'}},
            {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call', 'params': {'name': 'get_events', 'arguments': {}}},
            [{'jsonrpc': '2.0', 'id': 3, 'method': 'ping'}, {'jsonrpc': '2.0', 'method': 'notifications/x'}])
        self.assertEqual(rs[0]['result']['protocolVersion'], mcp.PROTOCOLS[0])
        self.assertEqual(rs[1]['result']['structuredContent'], {'events': [], 'problems': []})
        self.assertEqual(rs[2], [{'jsonrpc': '2.0', 'id': 3, 'result': {}}])   # a batch gets a batch


class Answers(unittest.TestCase):
    def setUp(self):
        self.t = TempRoot(CONFIG).__enter__()
        self.srv = mcp.Server(catalogue.Assistant(self.t.paths))

    def tearDown(self):
        self.t.__exit__(None, None, None)

    def test_apply_change_is_not_mentioned_where_it_is_not_offered(self):
        self.assertFalse([t.name for t in catalogue.tools(False) if 'apply_change' in t.description])

    def test_a_field_of_several_types_is_left_to_the_operation(self):
        self.assertEqual(schema.problems({'properties': {'x': {'description': 'a or b'}}}, {'x': 1}), [])

    def test_malformed_requests_are_bad_parameters(self):
        def code(method, params):
            return self.srv.handle(dict(jsonrpc='2.0', id=1, method=method, params=params))['error']['code']
        self.assertEqual(code('initialize', [1]), mcp.BAD_PARAMS)
        self.assertEqual(code('tools/call', dict(name=['x'])), mcp.BAD_PARAMS)
        self.assertEqual(code('tools/call', dict(name='get_events', arguments=[1])), mcp.BAD_PARAMS)
        self.assertIn('result', self.srv.handle(dict(jsonrpc='2.0', id=1, method='initialize', params=dict(clientInfo='x'))))
        self.assertIsNone(self.srv.handle(dict(jsonrpc='2.0', id=1, result={})))

    def test_an_unreadable_line_does_not_stop_the_server(self):
        ping = b'{"jsonrpc":"2.0","id":2,"method":"ping"}\n'
        out = io.StringIO()
        self.srv.serve(io.TextIOWrapper(io.BytesIO(b'\xff\xfe\n[]\n' + b'[' * 100000 + b'\n' + ping), encoding='utf-8'), out)
        got = [json.loads(line) for line in out.getvalue().splitlines()]
        self.assertEqual([g.get('error', {}).get('code') for g in got], [mcp.PARSE, mcp.INVALID, mcp.PARSE, None])
