"""tl serve (ADR 0028): the local server's guards, and an operation proposed, then applied with its follow-up."""
import http.client, json, os, threading, unittest

from tests.helpers import CONFIG, TempRoot
from trainingload.ops import pending
from trainingload.platform import changelog, events as events_mod
from trainingload.web import server


class Serve(unittest.TestCase):
    def setUp(self):
        self.t = TempRoot(CONFIG).__enter__()
        with open(self.t.paths.dashboard_copy, 'w') as f:
            f.write('<html><head><title>x</title></head><body></body></html>')
        self.changes = []
        self.app = server.App(self.t.paths, self.changes.append)
        self.srv, self.port = server.make_server(self.app, 0)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.t.__exit__(None, None, None)

    def req(self, method, path, body=None, host=None, token=True, ctype='application/json', origin=None):
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=10)
        headers = {'Host': host or f'127.0.0.1:{self.port}'}
        if token:
            headers['X-TL-Token'] = self.app.token if token is True else token
        if body is not None:
            headers['Content-Type'] = ctype
        if origin:
            headers['Origin'] = origin
        c.request(method, path, body=json.dumps(body) if body is not None else None, headers=headers)
        r = c.getresponse()
        data = r.read().decode()
        c.close()
        return r.status, data

    def test_a_change_proposed_elsewhere_is_listed_and_applied_here(self):
        with changelog.via('assistant'):
            cid = pending.Pending(self.t.paths).propose('events.add', {'name': 'Fondo', 'start': '2027-04-17',
                                                                       'type': 'race'}, None)['change_id']
        listed = json.loads(self.req('POST', '/api/pending', {})[1])['result']['pending']
        self.assertEqual([(x['id'], x['via']) for x in listed], [(cid, 'assistant')])
        r = json.loads(self.req('POST', '/api/pending/apply', {'id': cid})[1])
        self.assertTrue(r['ok'] and r['result']['applied'], r)
        self.assertEqual([e['name'] for e in events_mod.read(self.t.paths)[0]], ['Fondo'])
        self.assertEqual(len(self.changes), 1)   # its follow-up ran
        self.assertEqual(changelog.read(self.t.paths, 1)[0]['via'], 'web')
        r = json.loads(self.req('POST', '/api/pending/apply', {'id': cid})[1])
        self.assertEqual((r['ok'], r['code']), (False, 'not_found'))

    def test_the_page_carries_the_token(self):
        code, html = self.req('GET', '/?t=' + self.app.token)
        self.assertEqual(code, 200)
        self.assertIn(self.app.token, html)
        self.assertLess(html.index('window.TL'), html.index('</head>'))

    def test_guards(self):
        self.assertEqual(self.req('GET', '/', host='evil.example:80')[0], 421)          # DNS rebinding
        code, text = self.req('GET', '/')                                                # no key: no page, no token
        self.assertEqual(code, 403)
        self.assertNotIn(self.app.token, text)
        self.assertEqual(self.req('GET', '/?t=nope')[0], 403)
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=10)              # a bad Content-Length
        c.putrequest('POST', '/api/events.add', skip_host=True)
        for k, v in (('Host', f'127.0.0.1:{self.port}'), ('X-TL-Token', self.app.token),
                     ('Content-Type', 'application/json'), ('Content-Length', '-5')):
            c.putheader(k, v)
        c.endheaders()
        self.assertEqual(c.getresponse().status, 400)
        c.close()
        self.assertEqual(self.req('POST', '/api/events.add', {}, token=False)[0], 403)   # no token
        self.assertEqual(self.req('POST', '/api/events.add', {}, token='nope')[0], 403)
        self.assertEqual(self.req('POST', '/api/events.add', {}, ctype='text/plain')[0], 415)
        self.assertEqual(self.req('POST', '/api/events.add', {}, origin='https://evil.example')[0], 403)
        code, body = self.req('POST', '/api/rm-rf', {})
        self.assertFalse(json.loads(body)['ok'])

    def test_propose_then_apply_runs_the_follow_up(self):
        ev = dict(name='Spring race', start='2027-04-17', type='race', priority='A')
        _, body = self.req('POST', '/api/events.add', ev)
        d = json.loads(body)
        self.assertTrue(d['ok'] and not d['result']['applied'])
        self.assertFalse(os.path.exists(self.t.paths.events_file))
        self.assertEqual(self.changes, [])
        _, body = self.req('POST', '/api/events.add', dict(ev, apply=True))
        d = json.loads(body)
        self.assertTrue(d['result']['applied'])
        self.assertEqual([r['follow_up'] for r in self.changes], [['analyse']])
        self.assertEqual([e['name'] for e in events_mod.read(self.t.paths)[0]], ['Spring race'])
        _, body = self.req('POST', '/api/events.add', dict(ev, start='2027-13-40'))
        d = json.loads(body)
        self.assertFalse(d['ok'])
        self.assertIn('not a date', d['error'])
        _, body = self.req('POST', '/api/events.add', dict(ev, name='Other', type='party'))
        self.assertTrue(json.loads(body)['details'])   # every problem listed

    def test_one_change_at_a_time(self):
        self.app.busy.acquire()
        try:
            self.assertEqual(self.req('POST', '/api/events.add', {})[0], 409)
        finally:
            self.app.busy.release()
