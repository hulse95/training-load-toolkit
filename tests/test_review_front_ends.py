"""Regression tests for the review of the web layer (tl serve) and the assistant layer."""
import io, json, os, shutil, socket, subprocess, sys, unittest
from argparse import Namespace
from datetime import date, timedelta
from unittest import mock

from tests import test_ops, test_review_dashboard, test_web
from tests.helpers import CONFIG, TempRoot
from trainingload.analysis import runs
from trainingload.assist import catalogue, mcp, schema
from trainingload.cli import serve
from trainingload.ops import activities as op_act, commands, queries
from trainingload.platform import events as events_mod
from trainingload.platform.errors import DataError
from trainingload.web import server

TODAY = date(2026, 12, 10)
CAMP = dict(name='Camp', start='2027-01-04', type='camp')


def fails(*a):
    raise ValueError('charts broke')


class Web(test_web.Served):
    def post(self, op, **body):
        code, text = self.req('POST', '/api/' + op, body)
        return code, json.loads(text)

    def names(self):
        return [e['name'] for e in events_mod.read(self.t.paths)[0]]

    def test_a_change_whose_follow_up_fails_is_reported_as_saved(self):
        for error in (DataError('no'), ValueError('bug')):
            self.app.on_change = mock.Mock(side_effect=error)
            code, r = self.post('events.add', **dict(CAMP, name=type(error).__name__), apply=True)
            self.assertEqual((code, r['ok'], r['result']['applied']), (200, True, True))
            self.assertIn("don't make it again", r['result']['warnings'][0])
        self.assertEqual(self.names(), ['DataError', 'ValueError'])

    def test_only_what_was_previewed_is_written(self):
        eid = self.post('events.add', **CAMP, apply=True)[1]['result']['event']['id']
        key = self.post('events.edit', id=eid, name='Block')[1]['result']['preview']
        self.post('events.edit', id=eid, name='Trip', apply=True)
        r = self.post('events.edit', id=eid, name='Block', apply=True, expect=key)[1]['result']
        self.assertFalse(r['applied'])
        self.assertIn('new preview', r['note'])
        self.assertEqual(self.names(), ['Trip'])
        self.assertTrue(self.post('events.edit', id=eid, name='Block', apply=True, expect=r['preview'])[1]['result']['applied'])
        self.assertEqual(self.names(), ['Block'])

    def test_apply_is_true_or_false(self):
        self.assertFalse(self.post('events.add', **CAMP, apply='false')[1]['ok'])
        self.assertEqual(self.names(), [])

    def test_a_bug_or_an_odd_body_gets_a_reply(self):
        with mock.patch.object(commands, 'call', fails):
            code, r = self.post('events.add', **CAMP)
        self.assertEqual((code, r['code']), (500, 'internal'))
        for path in ('/api/pending', '/api/pending/apply', '/api/events.add'):
            self.assertEqual(self.req('POST', path, [])[0], 400)

    def test_what_is_waiting_shows_while_a_change_runs(self):
        with self.app.busy:
            self.assertEqual(self.post('pending')[1]['result']['pending'], [])
            self.assertEqual(self.post('pending/discard', id='x')[0], 409)


class OnThePlan(unittest.TestCase):
    """With the plan and the analysis of tests/test_ops.py (as of 2026-11-27)."""
    setUp, tearDown = test_ops.Plan.setUp, test_ops.Plan.tearDown

    def test_every_form_can_apply_its_own_preview(self):
        app = server.App(self.t.paths, lambda r: None, today=TODAY)
        day = next(r['date'] for r in self.rows() if r['date'] > '2026-12-10')
        for op, q in (('plan.skip', dict(date=day)), ('plan.undo', {}), ('plan.new', dict(hours_max=8, start='2027-01-04')),
                      ('thresholds.set', dict(ftp_w=255)), ('strength.set', dict(maxes={'back_squat': 100})),
                      ('activities.add', dict(date='2026-12-08', sport='strength', minutes=45, rpe=7))):
            with self.subTest(op):
                key = app.run(op, q)[1]['result']['preview']
                r = app.run(op, dict(q, apply=True, expect=key))[1]
                self.assertTrue(r['ok'] and r['result']['applied'], r)

    def test_today_is_today_not_the_day_of_the_analysis(self):
        r = queries.today(self.t.paths, TODAY)
        plan = queries.plan(self.t.paths, TODAY, TODAY + timedelta(days=1), today=TODAY)
        self.assertTrue(r['planned'])
        self.assertEqual((r['planned'], r['today'], r['as_of']), (plan['sessions'], '2026-12-10', '2026-11-27'))
        self.assertIn('13 day(s) ago', r['note'])

    def test_answers_say_how_old_they_are_and_weeks_add_up(self):
        ai = catalogue.Assistant(self.t.paths, today=lambda: TODAY)
        for tool in ('get_today', 'get_plan', 'get_activities', 'get_fitness', 'get_weeks', 'get_thresholds'):
            self.assertEqual(ai.call(tool)[0]['as_of'], '2026-11-27', tool)
        self.assertIn('low_hours', ai.call('get_weeks')[0]['weeks'][-1])
        self.assertIn('low_hours', runs.latest(self.t.paths).rows('weekly')[0])

    def test_numbers_can_be_cleared(self):
        ai = catalogue.Assistant(self.t.paths, today=lambda: TODAY)
        eid = next(e['id'] for e in events_mod.read(self.t.paths)[0] if e['name'] == 'Fondo')
        for blank in (None, ''):
            r, bad = ai.call('propose_edit_event', dict(id=eid, duration_h=blank))
            self.assertFalse(bad, r)
            self.assertIsNone(r['changes'][0]['fields']['duration_h']['after'])
        op_act.correct(self.t.paths, 'garmin:1', dict(tss=80, race='yes'), apply=True, today=TODAY)
        r, bad = ai.call('propose_correct_activity', dict(activity='garmin:1', tss='', race=None))
        self.assertFalse(bad, r)
        self.assertEqual(set(r['changes'][0]['fields']), {'tss', 'race'})
        self.assertIn('null', schema_type('propose_edit_event', 'distance_km'))
        r, bad = ai.call('propose_correct_activity', dict(activity='garmin:2', tss=None))   # it has no correction
        self.assertIn('Nothing to change', r['summary'])

    def test_strength_settings_exercises_and_availability(self):
        ai = catalogue.Assistant(self.t.paths, today=lambda: TODAY)
        for v in ({'sessions': 1, 'equipment': 'gym'}, False):   # every value used to crash the argument check
            r, bad = ai.call('propose_plan_settings', dict(strength=v))
            self.assertFalse(bad, r)
        ids = {x['id']: x['takes_max'] for x in ai.call('get_strength')[0]['exercises']}
        self.assertTrue(ids['back_squat'])
        self.assertFalse(ids['side_plank'])
        self.assertTrue(ai.call('get_plan_settings')[0]['generated'])
        r, bad = ai.call('propose_availability', dict(days={'Mon': {'max_h': 1, 'sport': ['x']}}))
        self.assertTrue(bad)

    def test_a_failed_follow_up_is_not_a_failed_change(self):
        ai = catalogue.Assistant(self.t.paths, fails, today=lambda: TODAY, may_apply=True)
        cid = ai.call('propose_add_event', CAMP)[0]['change_id']
        r, bad = ai.call('apply_change', dict(change_id=cid))
        self.assertEqual((bad, r['applied'], r['follow_up_error']), (False, True, 'ValueError: charts broke'))


def schema_type(tool, field):
    return catalogue.BY_NAME[tool].input_schema['properties'][field]['type']


class Assist(unittest.TestCase):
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


class Commands(unittest.TestCase):
    def test_a_port_in_use_or_impossible_is_a_message(self):
        with TempRoot(CONFIG) as t, socket.socket() as s, mock.patch.object(serve, 'latest_run'):
            s.bind(('127.0.0.1', 0))
            s.listen()
            for port in (s.getsockname()[1], 99999):
                with self.assertRaisesRegex(DataError, f'port {port}'):
                    serve.cmd_serve(t.paths, Namespace(port=port, no_open=True), mock.Mock())

    def test_the_link_is_never_an_argument_and_its_file_goes(self):
        url, seen = 'http://127.0.0.1:1/?t=k3y', []
        def opened(path):
            with open(path, encoding='utf-8') as f:
                seen.append((path, f.read(), os.stat(path).st_mode & 0o077))
            return True
        with TempRoot(CONFIG) as t, mock.patch.object(serve, 'open_file', opened):
            serve._serve(t.paths, Namespace(no_open=False), mock.Mock(), mock.Mock(), url)
            (path, text, others), = seen
            self.assertNotIn('k3y', path)
            self.assertIn(url, text)
            if os.name != 'nt':
                self.assertEqual(others, 0)   # nobody else can read it
            self.assertFalse(os.path.exists(path))

    @unittest.skipIf(os.name == 'nt', 'a POSIX shell line')
    def test_the_claude_code_line_survives_a_shell(self):
        with mock.patch.dict(os.environ, TRAININGLOAD_ROOT='/my data/x'), \
                mock.patch.object(serve, 'tl_command', lambda: ('/a b/python', ['/c d/tl.py'])), \
                mock.patch('sys.stdout', io.StringIO()) as out:
            serve.cmd_mcp(None, Namespace(print_config=True), None)
        line = next(x for x in out.getvalue().splitlines() if 'claude mcp add' in x).strip()
        show = [sys.executable, '-c', 'import sys, json; print(json.dumps(sys.argv[1:]))']
        sh = shutil.which('sh')
        got = subprocess.run([sh, '-c', '"$0" "$@" ' + line, *show], capture_output=True, text=True, check=True).stdout
        self.assertEqual(json.loads(got)[4:], ['--env=TRAININGLOAD_ROOT=/my data/x', '--', '/a b/python', '/c d/tl.py', 'mcp'])


@unittest.skipUnless(test_review_dashboard.CHROME, 'needs Chrome')
class Page(unittest.TestCase):
    """The change form in headless Chrome (the dashboard's own page tests are in test_review_dashboard)."""
    setUpClass = classmethod(test_review_dashboard.Page.setUpClass.__func__)
    run_js, flu = test_review_dashboard.Page.run_js, test_review_dashboard.Page.flu
    REPLY = """const sent=[];window.fetch=async(u,o)=>{const b=JSON.parse(o.body);sent.push(b);return{json:async()=>({ok:true,
      result:{op:'events.add',summary:'S',warnings:['Saved, but broke'],changes:[{}],applied:!!b.apply&&DONE,preview:'key'+sent.length,
      ...(b.apply?EXTRA:{})}})}};menu('Undo');await wait(50);button('Apply').click();await wait(50);"""

    def test_apply_names_the_preview_and_shows_a_new_one(self):
        r = self.run_js(self.REPLY.replace('DONE', 'false').replace('EXTRA', "{note:'New preview'}")
                        + "button('Apply').click();await wait(50);return{sent,text:txt('#tl-dlg .tl-out')}", live=True)
        self.assertEqual([x.get('expect') for x in r['sent']], [None, 'key1', 'key2'])
        self.assertIn('New preview', r['text'])

    def test_a_saved_change_whose_analysis_failed_cannot_be_applied_again(self):
        r = self.run_js(self.REPLY.replace('DONE', 'true').replace('EXTRA', "{follow_up_error:'x'}")
                        + "return{text:txt('#tl-dlg .tl-out'),buttons:$$('#tl-dlg button').map(b=>b.textContent)}", live=True)
        self.assertIn('Saved, but broke', r['text'])
        self.assertEqual(r['buttons'], ['Close'])


if __name__ == '__main__':
    unittest.main()
