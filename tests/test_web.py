"""tl serve (ADR 0028): the local server's guards, and an operation proposed, then applied with its follow-up."""
import http.client, json, os, re, socket, threading, time, unittest
from unittest import mock

from tests.helpers import CONFIG, TempRoot
from trainingload.ingestion import backup
from trainingload.ops import commands, events as events_ops, pending, undo
from trainingload.athlete import dashboard_layout, events as events_mod
from trainingload.plan import library
from trainingload.platform import changelog
from trainingload.web import incoming, refresh, server
from trainingload.platform.errors import DataError, ToolkitError


class Served(unittest.TestCase):
    """A running server on a scratch project (no tests of its own: tests/test_security.py uses it too)."""
    def setUp(self):
        self.t = TempRoot(CONFIG).__enter__()
        with open(self.t.paths.dashboard_copy, 'w', encoding='utf-8') as f:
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


class Serve(Served):
    def test_the_page_is_brought_to_today_before_it_is_shown(self):
        def today(host):
            with open(self.t.paths.dashboard_copy, 'w', encoding='utf-8') as f:
                f.write('<html><head></head><body>today</body></html>')
        page = f'/?t={self.app.token}'
        self.app.on_open = mock.Mock(side_effect=today)
        self.assertEqual(self.req('GET', '/?t=wrong')[0], 403)
        self.app.on_open.assert_not_called()   # nobody without the key starts work
        with self.app.busy:                    # a change is running: shown as it is, without waiting
            self.assertNotIn('today', self.req('GET', page)[1])
        self.app.on_open.assert_not_called()
        self.assertIn('today', self.req('GET', page)[1])
        self.assertFalse(self.app.busy.locked())

    def test_a_failed_analysis_still_shows_the_page(self):
        self.app.log = mock.Mock()
        self.app.on_open = mock.Mock(side_effect=DataError('events.csv has a problem'))
        code, body = self.req('GET', f'/?t={self.app.token}')
        self.assertEqual((code, '<title>x</title>' in body, self.app.busy.locked()), (200, True, False))
        self.assertIn('events.csv has a problem', self.app.log.call_args[0][0])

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

    def test_the_page_can_ask_what_a_change_is_doing(self):
        ask = lambda: json.loads(self.req('POST', '/api/progress', {})[1])['result']
        seen = []

        def slow(r):
            self.app.host().step('Drawing the charts')
            seen.append(ask())
        self.app.on_change = slow
        self.assertEqual(ask(), dict(running=False, seconds=None, step=None))
        q = {'name': 'Fondo', 'start': '2027-04-17', 'type': 'race'}
        key = json.loads(self.req('POST', '/api/events.add', q)[1])['result']['preview']
        r = json.loads(self.req('POST', '/api/events.add', dict(q, apply=True, expect=key))[1])
        self.assertTrue(r['result']['applied'], r)
        self.assertEqual((seen[0]['running'], seen[0]['step']), (True, 'Drawing the charts'))
        self.assertFalse(ask()['running'])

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

    def test_nan_is_not_json(self):
        code, body = self.req('POST', '/api/thresholds.set', dict(start='2027-01-01', values=dict(ftp_w=float('nan'))))
        self.assertEqual((code, json.loads(body)['error']), (400, 'Not valid JSON.'))

    def test_propose_then_apply_runs_the_follow_up(self):
        ev = dict(name='Spring race', start='2027-04-17', type='race', priority='A')
        _, body = self.req('POST', '/api/events.add', ev)
        d = json.loads(body)
        self.assertTrue(d['ok'] and not d['result']['applied'])
        self.assertFalse(os.path.exists(self.t.paths.events_file))
        self.assertEqual(self.changes, [])
        _, body = self.req('POST', '/api/events.add', dict(ev, apply=True))   # without the preview it was shown
        self.assertEqual(json.loads(body)['code'], 'needs_approval')
        _, body = self.req('POST', '/api/events.add', dict(ev, apply=True, expect=d['result']['preview']))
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

    def test_reads_for_the_forms_write_nothing(self):
        before = os.listdir(self.t.paths.root)
        d = json.loads(self.req('POST', '/api/info/strength', {})[1])
        self.assertTrue(d['ok'])
        ids = [x['id'] for x in d['result']['exercises']]
        self.assertIn('bulgarian_split_squat', ids)
        self.assertNotIn('side_plank', ids)   # a timed exercise has no max
        d = json.loads(self.req('POST', '/api/info/exercises', {})[1])
        self.assertIn('side_plank', [x['id'] for x in d['result']['exercises']])
        d = json.loads(self.req('POST', '/api/info/plan-settings', {})[1])
        self.assertEqual(d['result'], dict(folder=None, generated=False, settings={}, availability=[]))
        self.assertEqual(os.listdir(self.t.paths.root), before)
        self.assertEqual(changelog.read(self.t.paths), [])


class Layout(Served):
    """The athlete's own arrangement of the tiles, in their data folder (ADR 0085)."""
    MINE = dict(v=1, tabs=dict(health=['sec-weight', 'sec-hrv']), w={'sec-hrv': 12})

    def save(self, layout, **body):
        code, text = self.req('POST', '/api/layout', dict(layout=layout, **body))
        return code, json.loads(text)

    def in_page(self):
        text = self.req('GET', f'/?t={self.app.token}')[1]
        return json.loads(re.search(r'window.TL = (.*?);</script>', text).group(1))['layout']

    def test_it_is_kept_with_their_data_and_given_to_the_page(self):
        p = self.t.paths
        self.assertIsNone(self.in_page())     # the default
        self.assertTrue(self.save(self.MINE)[1]['ok'])
        self.assertEqual((self.in_page(), dashboard_layout.read(p)), (self.MINE, self.MINE))
        self.assertIn(p.dashboard_layout_file, [f for f, _ in backup.own_files(p)])
        self.assertEqual((self.changes, changelog.read(p)), ([], []))   # not a change to training
        self.save(self.MINE, done=True)
        self.assertEqual([c['follow_up'] for c in self.changes], [['dashboard']])
        self.save(None)
        self.assertIsNone(self.in_page())
        self.assertFalse(os.path.exists(p.dashboard_layout_file))

    def test_it_is_saved_while_a_refresh_runs(self):
        with self.app.busy:
            self.assertTrue(self.save(self.MINE, done=True)[1]['ok'])
        self.assertEqual((self.in_page(), self.changes), (self.MINE, []))

    def test_undoing_another_change_leaves_it(self):
        p = self.t.paths
        events_ops.add(p, dict(name='Fondo', start='2027-04-17', type='race'), apply=True)
        self.save(self.MINE)
        self.assertTrue(undo.undo(p, apply=True)['applied'])
        self.assertEqual((events_mod.read(p)[0], self.in_page()), ([], self.MINE))

    def test_what_cannot_be_a_layout_is_refused_or_left_out(self):
        self.assertEqual(self.save([1])[1]['ok'], False)
        self.assertEqual(self.req('POST', '/api/layout', dict(layout=None), token=False)[0], 403)
        self.save(dict(tabs=dict(health=['</script>', 'sec-hrv', 3], BAD=['x']), w=dict(a=99, b=True, c=6), more=1))
        self.assertEqual(self.in_page(), dict(v=1, tabs=dict(health=['sec-hrv']), w=dict(c=6)))
        for text in ('{', '[]', '{"tabs": 3, "w": []}', '[' * 100000):
            with open(self.t.paths.dashboard_layout_file, 'w', encoding='utf-8') as f:
                f.write(text)
            self.assertIsNone(self.in_page())


class ImportFromThePage(Served):
    """Files picked on the dashboard (ADR 0105)."""
    def setUp(self):
        super().setUp()
        self.folder = os.path.join(self.t.dir, 'raw', '.import-x')
        self.got, self.hold = [], None

        def make():
            os.makedirs(self.folder)
            return self.folder

        def work(paths, host):
            if self.hold:
                self.hold.wait(10)
            for p in paths:
                with open(p, 'rb') as f:
                    self.got.append((os.path.basename(p), f.read(), round(os.path.getmtime(p)), os.stat(p).st_mode & 0o777))
            return dict(sources=[])
        self.app.job = refresh.Job(lambda host: None, lambda m: None)
        self.app.on_import, self.app.incoming = work, incoming.Incoming(make)

    def send(self, data, name='ride.fit', token=True, ctype='application/octet-stream', length=None):
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=10)
        h = {'Host': f'127.0.0.1:{self.port}', 'X-TL-File': name, 'X-TL-Modified': '1767600000000', 'Content-Type': ctype}
        if token:
            h['X-TL-Token'] = self.app.token
        if length is not None:
            h['Content-Length'] = str(length)
        c.request('POST', '/api/import/file', body=data, headers=h)
        if length is not None:   # the page went away part-way
            c.sock.shutdown(socket.SHUT_WR)
        r = c.getresponse()
        out = r.status, json.loads(r.read())
        c.close()
        return out

    def test_a_long_name_keeps_the_ending_that_says_what_it_is(self):
        for name, end in (('x' * 200 + '.fit.gz', '.fit.gz'), ('%E3%81%82' * 200 + '.zip', '.zip')):
            got = incoming.clean_name(name)
            self.assertTrue(got.endswith(end), got)
            self.assertLess(len(got.encode()), 200)

    def test_a_full_disk_is_said_to_the_page(self):
        def full():
            raise OSError(28, 'No space left on device')
        self.app.incoming = incoming.Incoming(full)
        status, out = self.send(b'abc')
        self.assertEqual((status, out['ok']), (500, False))
        self.assertIn('No space left', out['error'])

    def begin(self, *ids):
        return json.loads(self.req('POST', '/api/import', dict(files=list(ids)))[1])

    def wait(self):
        for _ in range(500):
            if not self.app.job.state()['running']:
                return
            time.sleep(0.01)
        self.fail('the import never finished')

    def test_files_are_read_in_the_background_and_then_removed(self):
        big = os.urandom(3 << 20)
        ids = [self.send(big)[1]['result']['id'], self.send(b'two', '..%2F..%2Fevil%0A.gpx')[1]['result']['id']]
        r = self.begin(*ids)
        self.assertEqual((r['ok'], r['result']['kind']), (True, 'import'))
        self.wait()
        self.assertEqual(self.got, [('ride.fit', big, 1767600000, 0o600), ('evil.gpx', b'two', 1767600000, 0o600)])
        self.assertEqual(os.listdir(self.folder), [])
        self.assertFalse(self.app.busy.locked())
        self.assertEqual(self.begin(*ids)['code'], 'not_found')

    def test_it_waits_for_a_change_and_keeps_the_files_meanwhile(self):
        i = self.send(b'x')[1]['result']['id']
        with self.app.busy:
            self.assertEqual(self.begin(i)['code'], 'busy')
        self.hold = threading.Event()
        self.addCleanup(self.hold.set)
        self.assertTrue(self.begin(i)['ok'])
        self.assertEqual(json.loads(self.req('POST', '/api/events.add', dict(name='x', start='2027-01-04', type='camp'))[1])['code'], 'busy')
        self.hold.set()
        self.wait()

    def test_only_this_page_and_only_whole_files_tl_reads(self):
        self.assertEqual(self.send(b'x', token=False)[0], 403)
        self.assertEqual(self.send(b'x', ctype='application/json')[0], 415)
        self.assertIn('not a file tl reads', self.send(b'x' * (2 << 20), 'photo.jpg')[1]['error'])
        self.assertIn('empty', self.send(b'')[1]['error'])
        self.assertFalse(self.send(b'half', length=100)[1]['ok'])
        self.assertEqual(os.listdir(self.folder), [])
        self.assertEqual(self.begin()['code'], 'not_found')

    def test_what_was_never_asked_for_goes_when_the_server_stops(self):
        self.send(b'x')
        self.app.incoming.close()
        self.assertFalse(os.path.exists(self.folder))


class RefreshFromThePage(Served):
    """The dashboard's Refresh button (ADR 0078)."""
    def setUp(self):
        super().setUp()
        self.go, self.calls = threading.Event(), []
        self.addCleanup(self.go.set)

        def work(host):
            self.calls.append(host)
            host.say('Fetching')
            self.go.wait(10)
            return self.finish()
        self.finish = lambda: dict(sources=[])
        self.app.job = refresh.Job(work, lambda m: None)

    def post(self, op, body=None):
        code, text = self.req('POST', '/api/' + op, body or {})
        return code, json.loads(text)

    def finished(self):
        self.go.set()
        for _ in range(500):
            s = self.post('refresh/state')[1]['result']
            if not s['running']:
                return s
            time.sleep(0.01)
        self.fail('the refresh never finished')

    def test_it_runs_once_at_a_time_and_changes_wait_for_it(self):
        self.assertTrue(self.post('refresh')[1]['result']['running'])
        self.assertTrue(self.post('refresh')[1]['result']['running'])      # joins it
        code, d = self.post('events.add', dict(name='x', start='2027-01-04', type='camp'))
        self.assertEqual((code, d['code']), (409, 'busy'))
        self.assertIn('A refresh is running', d['error'])
        s = self.finished()
        self.assertEqual((s['result'], s['error'], s['lines'], len(self.calls)), (dict(sources=[]), None, ['Fetching'], 1))
        self.assertTrue(self.post('events.add', dict(name='x', start='2027-01-04', type='camp'))[1]['ok'])
        self.post('refresh')
        self.finished()
        self.assertEqual(len(self.calls), 2)

    def test_a_change_being_written_is_not_interrupted(self):
        with self.app.busy:
            self.assertEqual(self.post('refresh')[1]['code'], 'busy')
        self.assertEqual(self.calls, [])

    def test_a_failure_is_told_and_leaves_the_page_working(self):
        for e, code in ((ToolkitError('Garmin said no', code='needs_connect'), 'needs_connect'), (KeyError('x'), 'internal')):
            def fail(e=e):
                raise e
            self.finish = fail
            self.go.clear()
            self.post('refresh')
            s = self.finished()
            self.assertEqual((s['result'], s['error']['code']), (None, code))
        self.assertFalse(self.app.busy.locked())

    def test_nobody_is_at_a_terminal(self):
        host = refresh.Host(print)
        self.assertFalse(host.copy('x') or host.open_url('https://example.com') or host.wait_for_file('.', '*', 0, 60))

    def test_it_needs_the_token_and_something_to_run(self):
        self.assertEqual(self.req('POST', '/api/refresh', {}, token=False)[0], 403)
        self.app.job = None
        self.assertEqual(self.post('refresh')[1]['code'], 'not_found')

    def test_intervals_ask_for_an_activity_and_a_day(self):
        self.assertEqual(self.post('info/intervals', dict(activity=3, date='2026-01-20'))[1]['code'], 'invalid_data')


class ServePlan(unittest.TestCase):
    """The dashboard's plan forms send what a form has: strings, blanks for what isn't changed."""
    def setUp(self):
        from datetime import date
        from tests.helpers import activity, bundle
        from trainingload.cli import analyse
        from trainingload.ingestion import service
        from trainingload.plan import build
        from trainingload.platform import files
        self.files = files
        self.t = TempRoot(CONFIG).__enter__()
        acts = [activity(f'garmin:{i}', f'2026-11-{2 + 2 * i:02d} 08:00:00', hours=1.5, np_w=190, avg_hr=140) for i in range(13)]
        service.ingest(self.t.paths, self.t.write('a.json', bundle(acts)))
        analyse.run_analysis(self.t.paths, date(2026, 11, 27))
        with open(self.t.paths.events_file, 'w', encoding='utf-8') as f:
            f.write('name,start,end,type,priority,sport,discipline\nFondo,2027-04-17,,race,A,bike,gran_fondo\n')
        self.folder = os.path.join(self.t.paths.plans, '2026_11_30 plan')
        os.makedirs(self.folder)
        files.write_json(os.path.join(self.folder, 'plan.json'), {
            'start': '2026-11-30', 'mode': 'generate', 'weekly_hours': {'min': 6, 'max': 10}, 'working': {'ftp_w': 250}})
        build.build(self.t.paths, self.folder)
        self.app = server.App(self.t.paths, lambda r: None, today=date(2026, 12, 10))

    def tearDown(self):
        self.t.__exit__(None, None, None)

    def test_edit_from_a_form_and_settings_for_the_form(self):
        rows = self.files.read_csv(os.path.join(self.folder, 'sessions.csv'))
        s = next(r for r in rows if r['date'] > '2026-12-10' and sum(x['date'] == r['date'] for x in rows) == 1)
        body = dict(date=s['date'], slot=None, session='', sport='', hours='0.5', planned_tss='', note='')
        key = self.app.run('plan.edit', body)[1]['result']['preview']
        code, d = self.app.run('plan.edit', dict(body, apply=True, expect=key))
        self.assertTrue(d['ok'] and d['result']['applied'], d)
        after = [x for x in self.files.read_csv(os.path.join(self.folder, 'sessions.csv')) if x['date'] == s['date']]
        self.assertEqual((after[0]['session'], after[0]['hours']), (library.retimed(s['session'], float(s['hours']), 0.5), '0.5'))
        code, d = self.app.run('info/plan-settings', {})
        self.assertTrue(d['result']['generated'])
        self.assertEqual(d['result']['settings']['weekly_hours'], {'min': 6, 'max': 10})
        code, d = self.app.run('plan.settings', {})   # nothing changed in the form
        self.assertFalse(d['ok'])


CAMP = dict(name='Camp', start='2027-01-04', type='camp')


def fails(*a):
    raise ValueError('charts broke')


class Changes(Served):
    def post(self, op, **body):
        code, text = self.req('POST', '/api/' + op, body)
        return code, json.loads(text)

    def apply(self, op, **body):
        """Previewed, then applied with that preview's key, as the page does."""
        return self.post(op, **body, apply=True, expect=self.post(op, **body)[1]['result']['preview'])

    def names(self):
        return [e['name'] for e in events_mod.read(self.t.paths)[0]]

    def test_a_change_whose_follow_up_fails_is_reported_as_saved(self):
        for error in (DataError('no'), ValueError('bug')):
            self.app.on_change = mock.Mock(side_effect=error)
            code, r = self.apply('events.add', **dict(CAMP, name=type(error).__name__))
            self.assertEqual((code, r['ok'], r['result']['applied']), (200, True, True))
            self.assertIn("don't make it again", r['result']['warnings'][0])
        self.assertEqual(self.names(), ['DataError', 'ValueError'])

    def test_only_what_was_previewed_is_written(self):
        eid = self.apply('events.add', **CAMP)[1]['result']['event']['id']
        key = self.post('events.edit', id=eid, name='Block')[1]['result']['preview']
        self.apply('events.edit', id=eid, name='Trip')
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
