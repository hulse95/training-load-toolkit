"""Regression tests for the findings of the ingestion and connectors review (December 2026)."""
import http.client, io, json, os, shutil, subprocess, tempfile, unittest, urllib.error
from datetime import date, datetime, timedelta, timezone
from unittest import mock

from tests import test_garmin_api as g, test_strava_connector as s
from tests.helpers import TempRoot, activity, bundle, fit_file
from trainingload.cli import pull as pull_cli
from trainingload.connectors import garmin, garmin_api, net, strava
from trainingload.ingestion import backup, lifecycle, service
from trainingload.platform import changelog
from trainingload.platform.errors import ToolkitError
from trainingload.store import connector_state, extracts, master

TODAY = date.today()
WEB = 'Garmin Connect web API via logged-in browser session'
FIT = g.zipped(fit_file(datetime(2026, 1, 1, 7, tzinfo=timezone.utc), [250] * 1300, [150] * 1300))


def ago(n):
    return str(TODAY - timedelta(days=n))


def status_error(code):
    return urllib.error.HTTPError('https://example.test', code, 'x', {}, io.BytesIO(b''))


class FakeGarmin(g.FakeGarmin):
    """Garmin with a file for every activity, a real date window, and HRV for every day asked for."""
    fit_status, bad_hrv = {}, None   # activity id ('*' for all) -> error status; a window start that fails

    def __call__(self, method, url, headers, timeout=60):
        if '/download-service/' in url:
            status = self.fit_status.get(url.rsplit('/', 1)[1], self.fit_status.get('*'))
            return (status, b'', {}) if status else (200, FIT, {})
        if '/hrv-service/' in url:
            a, b = (date.fromisoformat(x) for x in url.split('/')[-2:])
            self.hrv_asked = getattr(self, 'hrv_asked', []) + [str(a)]
            if str(a) == self.bad_hrv:
                return 400, b'throttled', {}
            days = [{'calendarDate': str(a + timedelta(days=i)), 'lastNightAvg': 60} for i in range((b - a).days + 1)]
            return 200, json.dumps({'hrvSummaries': days}).encode(), {}
        if 'startDate=' in url:
            since = url.split('startDate=')[1][:10]
            self.window_only = [a for a in self.acts if a['startTimeLocal'][:10] >= since]
        return super().__call__(method, url, headers, timeout)


class Garmin(unittest.TestCase):
    def setUp(self):
        self.t = self.enterContext(TempRoot())
        self.enterContext(g.keychain())

    def pull(self, fake, *extra):
        with g.fake_garmin(fake):
            g.run_tl(self.t, ['pull', 'garmin', '--no-open', *extra])
        return connector_state.load(self.t.paths, 'garmin')

    def test_new_activities_beyond_a_tranche_get_their_samples_later(self):
        fake = FakeGarmin([g.run(1, ago(100))])
        with mock.patch.object(garmin_api, 'TRANCHE', 3):
            self.assertTrue(self.pull(fake)['samples_complete'])
            fake.acts = [g.run(i, ago(60 - 4 * (i - 2))) for i in range(12, 1, -1)] + fake.acts
            for _ in range(5):
                state = self.pull(fake)
        self.assertEqual(sorted(map(int, state['samples_done'])), list(range(1, 13)))
        self.assertTrue(state['samples_complete'])

    def test_a_refused_download_leaves_history_to_fetch(self):
        fake = FakeGarmin([g.run(i, ago(i)) for i in (1, 2, 3, 4)])
        fake.fit_status = {'*': 403}
        self.assertFalse(self.pull(fake).get('samples_complete'))
        fake.fit_status = {'2': 403}   # now only one file is refused: the rest come, and it isn't asked for for ever
        state = self.pull(fake)
        self.assertEqual((sorted(state['samples_done']), state['samples_complete']), (['1', '2', '3', '4'], True))

    def test_a_file_that_always_fails_is_given_up_after_a_few_pulls(self):
        fake = FakeGarmin([g.run(i, ago(i)) for i in (1, 2)])
        fake.fit_status = {'1': 400}
        state = self.pull(fake)
        self.assertEqual((state['samples_done'], state['samples_failed']), (['2'], {'1': 1}))
        for i in range(3, 3 + garmin_api.GIVE_UP - 1):
            fake.acts = [g.run(i, ago(0))] + fake.acts
            state = self.pull(fake)
        self.assertIn('1', state['samples_done'])
        self.assertEqual(state['samples_failed'], {})

    def test_a_reply_that_breaks_off_is_a_network_failure(self):
        for error in (http.client.IncompleteRead(b'x', 9), TimeoutError('timed out'), http.client.RemoteDisconnected()):
            with mock.patch.object(net, 'open', side_effect=error):
                self.assertEqual(garmin_api.http('GET', garmin_api.BASE, {})[0], garmin_api.NETWORK)

    def test_a_failed_window_is_asked_for_again_until_it_arrives(self):
        fake = FakeGarmin([g.run(1, ago(1))])
        fake.bad_hrv = ago(365 - 89)
        self.pull(fake)
        self.assertEqual(service.window(self.t.paths, 'garmin')['hrv_since'], fake.bad_hrv)
        fake.bad_hrv = None
        self.pull(fake)
        self.assertEqual(len(master.load(self.t.paths).daily['hrv']), 366)
        self.assertEqual(service.gaps(extracts.load_manifest(self.t.paths), 'garmin'), {})
        self.assertEqual(service.window(self.t.paths, 'garmin')['hrv_since'], ago(7))

    def test_a_window_that_keeps_failing_is_given_up_and_stays_reported(self):
        fake = FakeGarmin([g.run(1, ago(1))])
        fake.bad_hrv = ago(365 - 89)
        for i in range(1 + service.GAP_TRIES):
            fake.acts = [g.run(10 + i, ago(0))] + fake.acts   # so that no two pulls are the same file
            self.pull(fake)
        self.assertEqual(service.window(self.t.paths, 'garmin')['hrv_since'], ago(7))
        self.pull(fake)
        status = json.loads(g.run_tl(self.t, ['status', '--json']))
        [missing] = [h for h in status['health'] if 'still missing' in h['message']]
        self.assertEqual(missing['fix'], 'tl pull garmin --full')

    def test_a_weight_reply_in_another_form_deletes_no_weighins(self):
        p = garmin_api.Pull(mock.Mock(get=lambda *a, **k: {'unknown': {}}), {})
        p.dataset('weight', TODAY - timedelta(days=7), TODAY)
        self.assertEqual(p.unsure, {'weight'})


class Window(unittest.TestCase):
    def test_a_date_in_the_future_is_not_the_latest_held(self):
        with TempRoot() as t:
            b = bundle([activity('garmin:1', ago(0) + ' 07:00:00'), activity('garmin:2', '2099-01-01 07:00:00')],
                       hrv=[dict(date=ago(1), last_night_avg=60), dict(date='2099-01-01', last_night_avg=60)])
            service.ingest(t.paths, t.write('b.json', b))
            w = service.window(t.paths, 'garmin')
            self.assertEqual((w['since'], w['hrv_since']), (ago(14), ago(8)))

    def test_a_partial_activity_list_is_pulled_again_and_calls_nothing_deleted(self):
        with TempRoot() as t:
            held = [activity(f'garmin:{i}', f'2026-0{i}-05 07:00:00') for i in range(1, 7)]
            service.ingest(t.paths, t.write('a.json', bundle(held)))

            def browser(name, hour, acts, **meta):
                service.ingest(t.paths, t.write(name, dict(
                    schema=1, activities=acts, hrv=[], rhr=[], sleep=[], weight=[], profile=None,
                    meta=dict(source=WEB, pulled_at=f'{TODAY}T{hour}:00:00Z', mode='full', since=None, **meta))))
            browser('p.json', '10', [g.run(6, '2026-06-05')], partial=True, activities_partial=True, error='429')
            self.assertEqual(lifecycle.deleted_at_source(t.paths), [])
            self.assertEqual(service.window(t.paths, 'garmin')['mode'], 'full')
            browser('f.json', '11', [g.run(i, f'2026-0{i}-05') for i in range(1, 7)], activities_partial=False)
            self.assertEqual(service.window(t.paths, 'garmin')['mode'], 'incremental')


class Strava(unittest.TestCase):
    def setUp(self):
        self.t = self.enterContext(TempRoot())
        self.enterContext(s.keychain())

    def run_tl(self, http, *args):
        with mock.patch.object(strava, 'http_json', http):
            s.run_tl(self.t, [*args, '--no-open'])
        return connector_state.load(self.t.paths, 'strava')

    def rides(self, *days):
        return [s.act(i, ago(d) + 'T07:00:00') for i, d in enumerate(days, start=1)]

    def failing(self, fake, when, error):
        def http(method, url, data=None, token=None):
            if when(url):
                raise error
            return fake(method, url, data, token)
        return http

    def test_new_activities_beyond_a_tranche_get_their_streams_later(self):
        fake = s.FakeStrava(self.rides(100))
        with mock.patch.object(strava, 'TRANCHE', 3):
            for _ in range(2):
                self.run_tl(fake, 'pull', 'strava')
            fake.acts = [s.act(i, ago(60 - 4 * (i - 2)) + 'T07:00:00') for i in range(12, 1, -1)] + fake.acts
            for _ in range(6):
                state = self.run_tl(fake, 'pull', 'strava')
        self.assertEqual(sorted(map(int, state['streams_done'])), list(range(1, 13)))
        self.assertTrue(state['streams_complete'])

    def test_one_activity_that_always_fails_does_not_block_the_rest(self):
        fake = s.FakeStrava(self.rides(1, 30, 60, 90))
        http = self.failing(fake, lambda url: '/activities/2/streams' in url, status_error(500))
        state = self.run_tl(http, 'pull', 'strava')
        self.assertEqual((sorted(state['streams_done']), state['streams_failed']), (['1', '3', '4'], {'2': 1}))
        self.assertEqual(sorted(self.run_tl(fake, 'pull', 'strava')['streams_done']), ['1', '2', '3', '4'])   # then it recovers

    def test_an_outage_stops_the_pull_and_blames_no_activity(self):
        fake = s.FakeStrava(self.rides(1, 30, 60, 90))
        state = self.run_tl(self.failing(fake, lambda url: '/streams' in url, status_error(503)), 'pull', 'strava')
        self.assertEqual((state['streams_done'], state['streams_failed']), ([], {}))
        self.assertIn('in a row', connector_state.runs(self.t.paths, 'strava')[-1]['stopped'])
        self.assertEqual(len(master.load(self.t.paths).activities), 4)

    def test_a_dropped_connection_keeps_what_was_fetched(self):
        for where in ('/activities/3/streams', '/api/v3/athlete'):
            with self.subTest(where), TempRoot() as self.t:
                fake = s.FakeStrava(self.rides(1, 2, 3))
                cut = lambda url, where=where: url.endswith(where) or ('/streams' in where and where in url)
                state = self.run_tl(self.failing(fake, cut, TimeoutError('read timed out')), 'pull', 'strava')
                self.assertTrue({'1', '2'} <= set(state['streams_done']))
                self.assertEqual(len(master.load(self.t.paths).activities), 3)

    def test_a_server_error_while_listing_is_a_toolkit_error(self):
        http = self.failing(s.FakeStrava([]), lambda url: '/athlete/activities' in url, status_error(500))
        with self.assertRaises(ToolkitError):   # tl refresh reports it and goes on to the next connector
            self.run_tl(http, 'pull', 'strava')

    def test_backfill_waits_out_a_rate_limit_while_listing(self):
        fake, limited, waits = s.FakeStrava(self.rides(1)), [True], []
        http = lambda method, url, data=None, token=None: self.failing(
            fake, lambda u: limited[0] and '/athlete/activities' in u, status_error(429))(method, url, data, token)

        def sleep(seconds):
            waits.append(seconds)
            limited[0] = False
        with mock.patch.object(pull_cli.time, 'sleep', sleep):
            state = self.run_tl(http, 'pull', 'strava', '--backfill')
        self.assertEqual((len(waits), state['streams_done']), (1, ['1']))


class Store(unittest.TestCase):
    def test_a_file_dated_before_1980_can_be_backed_up(self):
        with TempRoot() as t, tempfile.TemporaryDirectory() as dest:
            service.ingest(t.paths, t.write('a.json', bundle([activity()])))
            os.makedirs(t.paths.inbox, exist_ok=True)
            p = os.path.join(t.paths.inbox, 'ride.fit')
            with open(p, 'wb') as f:
                f.write(b'x')
            os.utime(p, (0, 0))
            self.assertTrue(os.path.isfile(backup.backup(t.paths, dest)['path']))

    def test_a_trim_is_in_the_change_log(self):
        done = dict(unchanged=False, bytes_before=2_000_000, bytes_after=1_000_000)
        with mock.patch.object(lifecycle, '_trim', return_value=done), mock.patch.object(changelog, 'record') as record:
            lifecycle.trim(None, 'x')
            self.assertEqual(record.call_args.args[1], 'data.trim')
            record.reset_mock()
            lifecycle._trim.return_value = dict(done, unchanged=True)
            lifecycle.trim(None, 'x')
            record.assert_not_called()


NODE = shutil.which('node')
HARNESS = r'''
const [script, opts] = [require('fs').readFileSync(0, 'utf8'), JSON.parse(process.argv[1])];
const win = {}, urls = []; let saved = null; const Real = Date;
class Now extends Real { constructor(...a) { a.length ? super(...a) : super(opts.now); } static now() { return +new Real(opts.now); } }
const doc = { querySelector: () => ({ content: 'x' }), createElement: () => ({ click() {}, remove() {} }), body: { appendChild() {} } };
const ok = (j) => ({ ok: true, status: 200, json: async () => j });
const fetch_ = async (u) => {
  urls.push(u);
  if (u.includes('/activities/search')) {
    const start = +u.match(/start=(\d+)/)[1];
    if (start >= 100) return opts.listFails ? { ok: false, status: 404, text: async () => 'no' } : ok([]);
    return ok([{ activityId: 1, ownerFullName: 'Some One', startLatitude: 51.1, locationName: 'Home' }]);
  }
  if (u.includes('/weight-service/')) return ok(opts.weight);
  return ok(u.includes('Zones') ? [] : { displayName: 'd' });
};
new Function('window', 'document', 'fetch', 'Blob', 'URL', 'Date', 'setTimeout', script)(win, doc, fetch_,
  class { constructor(p) { saved = JSON.parse(p[0]); } }, { createObjectURL: () => '' }, Now, (f) => setImmediate(f));
(async () => {
  while (win.__garminPull.status === 'running') await new Promise((r) => setImmediate(r));
  console.log(JSON.stringify({ status: win.__garminPull.status, saved, urls }));
})();
'''


@unittest.skipUnless(NODE, 'needs node')
class BrowserScript(unittest.TestCase):
    """garmin_pull.js itself, against a fake page."""

    def run_script(self, tz='UTC', **opts):
        opts = {'now': '2026-12-17T12:00:00Z', 'weight': {'dailyWeightSummaries': []}, **opts}
        js = garmin.script({k: '2026-12-10' for k in garmin.PLACEHOLDERS.values()})
        r = subprocess.run([NODE, '-e', HARNESS, json.dumps(opts)], input=js, capture_output=True, text=True, check=True,
                           env={**os.environ, 'TZ': tz}, timeout=60)
        return json.loads(r.stdout)

    def test_today_is_the_local_date(self):
        urls = self.run_script(tz='Australia/Sydney', now='2026-12-17T21:00:00Z')['urls']   # 8 am on the 18th
        for path in ('/hrv-service/', '/wellness/daily/', '/sleep-service/', '/weight-service/', '/activities/search/'):
            self.assertIn('2026-12-18', next(u for u in urls if path in u))

    def test_a_partial_bundle_says_nothing_about_who_or_where(self):
        r = self.run_script(listFails=True)
        self.assertEqual((r['status'], r['saved']['activities']), ('error', [{'activityId': 1}]))
        self.assertTrue(r['saved']['meta']['activities_partial'])

    def test_weighins_are_complete_only_when_the_reply_is_understood(self):
        meta = self.run_script()['saved']['meta']
        self.assertEqual((meta['complete'], meta['activities_partial']), (['weight'], False))
        for reply in ({'weighIns': [{'weight': 70000}]}, {'dailyWeightSummaries': {}}, None,
                      {'dailyWeightSummaries': [{'day': '2026-12-12'}]}):
            self.assertEqual(self.run_script(weight=reply)['saved']['meta']['complete'], [], reply)


if __name__ == '__main__':
    unittest.main()
