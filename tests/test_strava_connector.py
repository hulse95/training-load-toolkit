"""The Strava API connector against a fake Strava: tokens in a fake keychain, GPS and identity stripped, streams
fetched once, rate limits respected, refresh skipping it until it's connected, and tl connect's redirect catcher."""
import contextlib, io, json, os, threading, unittest, urllib.error, urllib.parse, urllib.request
from unittest import mock
from datetime import date, timedelta

from tests.helpers import TempRoot, hold_today
from trainingload import connectors
from trainingload.cli import tl
from trainingload.cli.oauth import Catcher
from trainingload.cli import pull as pull_cli
from trainingload.connectors import strava
from trainingload.platform import secrets
from trainingload.platform.errors import DataError, ToolkitError
from trainingload.store import connector_state, extracts, master


def act(i, start, manual=False):
    return {'id': i, 'name': f'Ride {i}', 'sport_type': 'Ride', 'type': 'Ride', 'start_date': start + 'Z',
            'start_date_local': start + 'Z', 'elapsed_time': 3600, 'moving_time': 3500, 'distance': 30000.0,
            'average_heartrate': 140.0, 'manual': manual, 'device_watts': True, 'average_watts': 200.0,
            'map': {'summary_polyline': 'abc'}, 'athlete': {'id': 99}, 'start_latlng': [51.5, -0.1],
            'description': 'private words'}


class FakeStrava:
    def __init__(self, acts, rate_limit_after=None):
        self.acts, self.calls, self.rate_limit_after = acts, [], rate_limit_after

    def __call__(self, method, url, data=None, token=None):
        u = urllib.parse.urlparse(url)
        q = dict(urllib.parse.parse_qsl(u.query))
        self.calls.append((method, u.path, q))
        if url.startswith(strava.TOKEN):
            assert data['client_secret'] == 'sec'
            return {'access_token': 'acc', 'refresh_token': 'ref2'}, {}
        assert token == 'acc'
        if u.path.endswith('/athlete/activities'):
            if q.get('page') != '1':
                return [], {}
            when = lambda a: strava._epoch(a)
            return [a for a in self.acts if ('after' not in q or when(a) > int(q['after']))
                    and ('before' not in q or when(a) < int(q['before']))], {}
        if u.path.endswith('/athlete'):
            return {'ftp': 260, 'weight': 70.0, 'firstname': 'Someone', 'id': 99}, {}
        if '/streams' in u.path:
            n = sum(1 for c in self.calls if '/streams' in c[1])
            if self.rate_limit_after is not None and n > self.rate_limit_after:
                raise closed(urllib.error.HTTPError(url, 429, 'Too Many Requests', {}, io.BytesIO(b'')))
            return ({'time': {'data': list(range(600))}, 'watts': {'data': [200] * 600},
                     'heartrate': {'data': [140] * 600}, 'cadence': {'data': [90] * 600},
                     'latlng': {'data': [[51.5, -0.1]] * 600}},   # sent even though not asked for: never kept
                    {'X-ReadRateLimit-Limit': '100,1000', 'X-ReadRateLimit-Usage': f'{n},{n}'})
        raise AssertionError(url)


@contextlib.contextmanager
def keychain(values=None):
    store = dict(values if values is not None else {'client_id': '123', 'client_secret': 'sec', 'refresh_token': 'ref1'})
    with mock.patch.object(secrets, 'get', lambda c, a: store.get(a)), \
            mock.patch.object(secrets, 'put', lambda c, a, v: store.__setitem__(a, v)), \
            mock.patch.object(secrets, 'delete', lambda c, a: store.pop(a, None)):
        yield store


def run_tl(t, args, said=None):
    host = mock.Mock(say=(said.append if said is not None else (lambda m: None)))
    with mock.patch.dict(os.environ, {'TRAININGLOAD_ROOT': t.dir}), contextlib.redirect_stdout(io.StringIO()):
        tl.main(args, host=host)


class StravaConnector(unittest.TestCase):
    def test_pull_stores_training_data_only_and_keeps_the_rotated_token(self):
        fake = FakeStrava([act(1, '2026-01-05T07:00:00'), act(2, '2026-01-06T07:00:00', manual=True)])
        with TempRoot() as t, keychain() as kc, mock.patch.object(strava, 'http_json', fake):
            run_tl(t, ['pull', 'strava', '--no-open'])
            man = extracts.load_manifest(t.paths)
            e = man['extracts'][0]
            self.assertTrue(e['id'].endswith('_strava_api_full'))   # nothing from Strava held yet: a full pull
            with open(extracts.path_of(t.paths, e), encoding='utf-8') as f:
                raw = json.load(f)
            text = json.dumps(raw)
            for gone in ('summary_polyline', 'start_latlng', 'private words', 'Someone', '"id": 99'):
                self.assertNotIn(gone, text)
            self.assertEqual(raw['athlete'], {'ftp': 260, 'weight': 70.0})
            self.assertEqual(list(raw['streams']), ['1'])           # the manual activity has none to fetch
            self.assertEqual(sorted(raw['streams']['1']), ['cadence', 'heartrate', 'time', 'watts'])   # no latlng
            asked = next(c[2] for c in fake.calls if '/streams' in c[1])['keys'].split(',')
            self.assertNotIn('latlng', asked)
            self.assertIn('altitude', asked)
            self.assertEqual(kc['refresh_token'], 'ref2')
            m = master.load(t.paths).activities
            self.assertEqual(sorted(m), ['strava:1', 'strava:2'])
            self.assertEqual(m['strava:1']['np_w'], 200.0)          # from the stream
            # the next pull doesn't ask for the same streams again
            fake.calls.clear()
            fake.acts = [act(1, '2026-01-05T07:00:00'), act(3, '2026-01-07T07:00:00')]
            run_tl(t, ['pull', 'strava', '--no-open'])
            asked = [c[1] for c in fake.calls if '/streams' in c[1]]
            self.assertEqual(asked, ['/api/v3/activities/3/streams'])
            q = next(c[2] for c in fake.calls if c[1].endswith('/athlete/activities'))
            self.assertIn('after', q)                               # incremental now

    def test_a_rate_limit_stops_streams_but_keeps_the_summaries(self):
        fake = FakeStrava([act(i, f'2026-01-{i:02d}T07:00:00') for i in range(1, 6)], rate_limit_after=2)
        said = []
        with TempRoot() as t, keychain(), mock.patch.object(strava, 'http_json', fake):
            run_tl(t, ['pull', 'strava', '--no-open'], said)
            self.assertEqual(len(master.load(t.paths).activities), 5)
        self.assertTrue(any('without streams (Strava rate limit)' in s for s in said))

    def test_streams_come_in_tranches_and_backfill_pages_back_through_history(self):
        fake = FakeStrava([act(i, f'2025-{i:02d}-01T07:00:00') for i in range(5, 0, -1)])   # newest first
        said, waited = [], []

        def sleep(s):   # the backfill waits out the rate limit; Strava then answers again
            waited.append(s)
            fake.rate_limit_after = None

        with TempRoot() as t, keychain(), mock.patch.object(strava, 'http_json', fake), \
                mock.patch.object(strava, 'TRANCHE', 2), mock.patch.object(strava, 'BACKFILL_TRANCHE', 2), \
                mock.patch.object(pull_cli.time, 'sleep', sleep):
            run_tl(t, ['pull', 'strava', '--no-open'])                  # full: the newest 2
            st = connector_state.load(t.paths, 'strava')
            self.assertEqual(sorted(st['streams_done']), ['4', '5'])
            self.assertTrue(connector_state.runs(t.paths, 'strava')[-1]['more'])
            fake.rate_limit_after = 3                                    # Strava throttles the next stream
            run_tl(t, ['pull', 'strava', '--backfill', '--no-open'], said)
            st = connector_state.load(t.paths, 'strava')
            self.assertEqual(sorted(st['streams_done']), ['1', '2', '3', '4', '5'])
            self.assertTrue(st['streams_complete'])
            self.assertEqual(len(waited), 1)
            self.assertTrue(0 < waited[0] <= 15 * 60 + 30)
            self.assertFalse(any('start before since' in x for x in said), said)
            self.assertTrue(any('history complete' in x for x in said), said)
            self.assertEqual(master.load(t.paths).activities['strava:1']['mean_max_power']['300'], 200)

    def test_a_rate_limit_while_listing_history_waits_instead_of_saying_complete(self):
        fake = FakeStrava([act(i, f'2025-{i:02d}-01T07:00:00') for i in range(5, 0, -1)])
        listing_limited = [True]

        def strava_(method, url, data=None, token=None):   # the history listing (no "after") is throttled once
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(url).query))
            if url.split('?')[0].endswith('/athlete/activities') and 'after' not in q and listing_limited[0]:
                fake.calls.append((method, '/athlete/activities', q))
                raise closed(urllib.error.HTTPError(url, 429, 'Too Many Requests', {}, io.BytesIO(b'')))
            return fake(method, url, data, token)

        said, waited = [], []

        def sleep(s):
            waited.append(s)
            listing_limited[0] = False

        with TempRoot() as t, keychain(), mock.patch.object(strava, 'http_json', strava_), \
                mock.patch.object(strava, 'TRANCHE', 2), mock.patch.object(strava, 'BACKFILL_TRANCHE', 2), \
                mock.patch.object(pull_cli.time, 'sleep', sleep):
            listing_limited[0] = False
            run_tl(t, ['pull', 'strava', '--no-open'])                  # full: the newest 2
            listing_limited[0] = True
            run_tl(t, ['pull', 'strava', '--backfill', '--no-open'], said)
            self.assertEqual(len(waited), 1, said)                      # waited out the limit...
            st = connector_state.load(t.paths, 'strava')
            self.assertEqual(sorted(st['streams_done']), ['1', '2', '3', '4', '5'])   # ...then finished
            self.assertTrue(st['streams_complete'])

    def test_backfill_is_only_for_api_connectors(self):
        said = []
        with TempRoot() as t:
            with self.assertRaises((SystemExit, ToolkitError)):
                run_tl(t, ['pull', 'inbox', '--backfill', '--no-open'], said)

    def test_not_connected(self):
        with keychain({}):
            self.assertFalse(strava.ready()[0])
            with self.assertRaisesRegex(DataError, 'tl connect strava'):
                strava.access_token()

    def test_refresh_skips_strava_until_it_is_connected(self):
        with TempRoot() as t, keychain({}), mock.patch.object(connectors, 'DEFAULT_REFRESH', ('inbox', 'strava')):
            os.makedirs(t.paths.inbox)
            said = []
            with self.assertRaisesRegex(DataError, 'No data yet'):   # nothing else to analyse here
                run_tl(t, ['refresh', '--no-open'], said)
        self.assertTrue(any('Skipped: Strava is not connected' in s for s in said))

    def test_connect_needs_your_own_terminal(self):
        with TempRoot() as t, self.assertRaisesRegex(ToolkitError, 'needs your own terminal'):
            run_tl(t, ['connect', 'strava'])

    def test_the_redirect_catcher_returns_the_code_once(self):
        with Catcher('/strava') as c:
            threading.Thread(target=lambda: urllib.request.urlopen(c.redirect_uri + '?code=abc&state=s1&scope=read',
                                                                   timeout=10).read()).start()
            got = c.wait(10)
        self.assertEqual(got, {'code': 'abc', 'state': 's1', 'scope': 'read'})
        self.assertTrue(c.redirect_uri.startswith('http://127.0.0.1:'))

    def test_the_approval_page_asks_for_private_activities(self):
        url = strava.connect_url('123', 'http://127.0.0.1:5000/strava', 'st')
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(url).query))
        self.assertEqual((q['client_id'], q['scope'], q['state']), ('123', strava.SCOPE, 'st'))
        with keychain({}), self.assertRaisesRegex(DataError, 'private activities'):
            strava.finish_connect('123', 'sec', 'code', granted_scope='read')


TODAY = date.today()


def setUpModule():
    hold_today(TODAY)


def ago(n):
    return str(TODAY - timedelta(days=n))


def closed(e):
    """An HTTPError as strava.http_json raises it: its reply already closed."""
    e.close()
    return e


def status_error(code):
    return closed(urllib.error.HTTPError('https://example.test', code, 'x', {}, io.BytesIO(b'')))


class HttpJson(unittest.TestCase):
    def test_an_error_status_is_raised_with_its_connection_closed(self):
        body = io.BytesIO(b'{"message": "Rate Limit Exceeded"}')
        error = urllib.error.HTTPError('https://example.test', 429, 'Too Many Requests', {'X-Test': '1'}, body)
        with mock.patch.object(strava.net, 'open', side_effect=error), \
                self.assertRaises(urllib.error.HTTPError) as raised:
            strava.http_json('GET', 'https://example.test')
        self.assertEqual((raised.exception.code, raised.exception.headers['X-Test']), (429, '1'))
        self.assertTrue(body.closed)   # not left for the garbage collector, holding the connection


class Failures(unittest.TestCase):
    def setUp(self):
        self.t = self.enterContext(TempRoot())
        self.enterContext(keychain())

    def run_tl(self, http, *args):
        with mock.patch.object(strava, 'http_json', http):
            run_tl(self.t, [*args, '--no-open'])
        return connector_state.load(self.t.paths, 'strava')

    def rides(self, *days):
        return [act(i, ago(d) + 'T07:00:00') for i, d in enumerate(days, start=1)]

    def failing(self, fake, when, error):
        def http(method, url, data=None, token=None):
            if when(url):
                raise error
            return fake(method, url, data, token)
        return http

    def test_new_activities_beyond_a_tranche_get_their_streams_later(self):
        fake = FakeStrava(self.rides(100))
        with mock.patch.object(strava, 'TRANCHE', 3):
            for _ in range(2):
                self.run_tl(fake, 'pull', 'strava')
            fake.acts = [act(i, ago(60 - 4 * (i - 2)) + 'T07:00:00') for i in range(12, 1, -1)] + fake.acts
            for _ in range(6):
                state = self.run_tl(fake, 'pull', 'strava')
        self.assertEqual(sorted(map(int, state['streams_done'])), list(range(1, 13)))
        self.assertTrue(state['streams_complete'])

    def test_one_activity_that_always_fails_does_not_block_the_rest(self):
        fake = FakeStrava(self.rides(1, 30, 60, 90))
        http = self.failing(fake, lambda url: '/activities/2/streams' in url, status_error(500))
        state = self.run_tl(http, 'pull', 'strava')
        self.assertEqual((sorted(state['streams_done']), state['streams_failed']), (['1', '3', '4'], {'2': 1}))
        self.assertEqual(sorted(self.run_tl(fake, 'pull', 'strava')['streams_done']), ['1', '2', '3', '4'])   # then it recovers

    def test_an_outage_stops_the_pull_and_blames_no_activity(self):
        fake = FakeStrava(self.rides(1, 30, 60, 90))
        state = self.run_tl(self.failing(fake, lambda url: '/streams' in url, status_error(503)), 'pull', 'strava')
        self.assertEqual((state['streams_done'], state['streams_failed']), ([], {}))
        self.assertIn('in a row', connector_state.runs(self.t.paths, 'strava')[-1]['stopped'])
        self.assertEqual(len(master.load(self.t.paths).activities), 4)

    def test_a_dropped_connection_keeps_what_was_fetched(self):
        for where in ('/activities/3/streams', '/api/v3/athlete'):
            with self.subTest(where), TempRoot() as self.t:
                fake = FakeStrava(self.rides(1, 2, 3))
                cut = lambda url, where=where: url.endswith(where) or ('/streams' in where and where in url)
                state = self.run_tl(self.failing(fake, cut, TimeoutError('read timed out')), 'pull', 'strava')
                self.assertTrue({'1', '2'} <= set(state['streams_done']))
                self.assertEqual(len(master.load(self.t.paths).activities), 3)

    def test_a_server_error_while_listing_is_a_toolkit_error(self):
        http = self.failing(FakeStrava([]), lambda url: '/athlete/activities' in url, status_error(500))
        with self.assertRaises(ToolkitError):   # tl refresh reports it and goes on to the next connector
            self.run_tl(http, 'pull', 'strava')

    def test_new_activities_get_streams_when_the_history_list_fails(self):
        fake = FakeStrava(self.rides(1, 30, 60, 90))
        with mock.patch.object(strava, 'TRANCHE', 1):
            self.run_tl(fake, 'pull', 'strava')   # history is left to look through
        fake.acts = [act(9, ago(0) + 'T07:00:00')] + fake.acts
        older = mock.Mock(side_effect=DataError('Strava answered 502'))
        with mock.patch.object(strava, 'TRANCHE', 5), mock.patch.object(strava, '_older', older):
            state = self.run_tl(fake, 'pull', 'strava')
        self.assertTrue(older.called)
        self.assertIn('9', state['streams_done'])

    def test_strava_json_left_in_the_inbox_is_stored_without_gps_or_identity(self):
        from trainingload.ingestion import service
        from trainingload.sources import strava_api
        from trainingload.store import extracts
        self.assertEqual(strava_api.DROP, strava.DROP)
        a = dict(id=5, name='Ride', sport_type='Ride', start_date='2026-12-01T07:00:00Z',
                 start_date_local='2026-12-01T08:00:00Z', elapsed_time=3600, moving_time=3500, distance=30000.0,
                 start_latlng=[51.12, -0.65], end_latlng=[51.13, -0.66], map=dict(summary_polyline='abc'),
                 athlete=dict(id=777), average_heartrate=140)
        raw = dict(format='strava_api', activities=[a], athlete=dict(id=777, firstname='Some', ftp=250, weight=70),
                   streams={'5': {'time': {'data': [0, 1]}, 'latlng': {'data': [[51.1, -0.6], [51.1, -0.6]]}}})
        before = strava_api.to_canonical(json.loads(json.dumps(raw)))
        service.ingest(self.t.paths, self.t.write('strava.json', raw))
        e = extracts.load_manifest(self.t.paths)['extracts'][-1]
        with open(extracts.path_of(self.t.paths, e), encoding='utf-8') as f:
            text = f.read()
        for gone in ('51.1', '777', 'Some', 'abc', 'latlng'):
            self.assertNotIn(gone, text)
        self.assertEqual(strava_api.to_canonical(json.loads(text))['activities'], before['activities'])

    def test_backfill_waits_out_a_rate_limit_while_listing(self):
        fake, limited, waits = FakeStrava(self.rides(1)), [True], []
        http = lambda method, url, data=None, token=None: self.failing(
            fake, lambda u: limited[0] and '/athlete/activities' in u, status_error(429))(method, url, data, token)

        def sleep(seconds):
            waits.append(seconds)
            limited[0] = False
        with mock.patch.object(pull_cli.time, 'sleep', sleep):
            state = self.run_tl(http, 'pull', 'strava', '--backfill')
        self.assertEqual((len(waits), state['streams_done']), (1, ['1']))


if __name__ == '__main__':
    unittest.main()
