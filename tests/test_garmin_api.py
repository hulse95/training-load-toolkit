"""The Garmin Personal API connector against a fake Garmin: the key in a fake keychain, tokens never stored, the same
uids as the browser pull, fallback paths for daily data, retries, expiry warnings, and tl connect garmin."""
import contextlib, gzip, http.client, io, json, os, unittest, urllib.error, urllib.parse, zipfile
from datetime import date, datetime, timedelta, timezone
from unittest import mock

from tests.helpers import activity, bundle, fit_file, TempRoot, hold_today
from trainingload import sources
from trainingload.sources import garmin as garmin_adapter
from trainingload.cli import tl
from trainingload.ops import health
from trainingload.cli import pull as pull_cli
from trainingload.connectors import garmin, garmin_api, garmin_parse, net
from trainingload.platform import files, secrets
from trainingload.platform.errors import DataError, ToolkitError
from trainingload.store import connector_state, extracts, master
from trainingload.ingestion import lifecycle, service

TODAY = date.today()


def setUpModule():
    hold_today(TODAY)


D1, D2 = str(TODAY - timedelta(days=3)), str(TODAY - timedelta(days=2))


def zipped(data, name='1_ACTIVITY.fit'):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        z.writestr(name, data)
    return buf.getvalue()


def run(i, day, minutes=30, curve=False):
    """A run with power; Garmin gives a power curve only when curve=True."""
    a = dict(act(i, day), activityType={'typeKey': 'running'}, duration=minutes * 60.0, normPower=300.0, avgPower=290.0)
    a.pop('trainingStressScore')
    if curve:
        a['maxAvgPower_1200'] = 310
    return a


def act(i, day):
    return {'activityId': i, 'activityName': f'Ride {i}', 'startTimeLocal': f'{day} 07:00:00',
            'startTimeGMT': f'{day} 06:00:00', 'activityType': {'typeKey': 'cycling'}, 'duration': 3600.0,
            'averageHR': 140.0, 'avgPower': 200.0, 'normPower': 210.0, 'trainingStressScore': 70.0,
            'ownerDisplayName': 'someone', 'ownerFullName': 'Some One', 'ownerId': 42,
            'startLatitude': 51.123456, 'startLongitude': -0.654321, 'endLatitude': 51.123457, 'endLongitude': -0.654322,
            'minLatitude': 51.1, 'maxLongitude': -0.6, 'locationName': 'Hometown', 'hasPolyline': True}


class FakeGarmin:
    """Answers like the Personal API. offered: which variant paths exist (others 404)."""

    def __init__(self, acts, web_paths=True, token_status=200, fail_first=None):
        self.acts, self.web_paths, self.token_status = acts, web_paths, token_status
        self.fail_first = dict(fail_first or {})   # path fragment -> statuses to return first
        self.calls, self.tokens = [], 0
        self.ratings = {}   # activity id -> its page's summary, or the status it answers with; others 404
        self.fits = {}   # activity id -> bytes of its original file (zipped FIT); others 404

    def __call__(self, method, url, headers, timeout=60):
        u = urllib.parse.urlparse(url)
        q = dict(urllib.parse.parse_qsl(u.query))
        self.calls.append((method, u.path, q, headers))
        if u.path == garmin_api.TOKEN_PATH:
            assert method == 'POST' and headers['Authorization'] == 'ApiKey the-key'
            self.tokens += 1
            return self.token_status, f'tok{self.tokens}'.encode(), {}
        assert headers['Authorization'].startswith('Bearer tok'), headers
        for frag, statuses in self.fail_first.items():
            if frag in u.path and statuses:
                return statuses.pop(0), b'busy', {'Retry-After': '1'}
        p = u.path
        if p.startswith('/download-service/files/activity/'):
            blob = self.fits.get(p.rsplit('/', 1)[1])
            return (200, blob, {}) if blob is not None else (404, b'', {})
        if p.startswith('/activity-service/activity/'):
            got = self.ratings.get(p.rsplit('/', 1)[1])
            return (got, b'', {}) if isinstance(got, int) else (200, json.dumps({'summaryDTO': dict(got, startLatitude=51.2), 'locationName': 'Hometown'}).encode(), {}) if got is not None else (404, b'', {})
        if p.endswith('/activities/search/activities'):
            acts = getattr(self, 'window_only', None) if 'startDate' in q else None
            acts = self.acts if acts is None else acts
            page = acts[int(q['start']):int(q['start']) + int(q['limit'])]
            return 200, json.dumps(page).encode(), {}
        if p.startswith('/hrv-service/hrv/daily/'):
            return 200, json.dumps({'hrvSummaries': [{'calendarDate': D1, 'lastNightAvg': 60, 'weeklyAvg': 58,
                                                      'baseline': {'balancedLow': 50, 'balancedUpper': 65},
                                                      'status': 'BALANCED'}]}).encode(), {}
        if self.web_paths:
            if p == garmin_api.NAME_PATH:
                return 200, b'{"displayName": "abc-123"}', {}
            if p.startswith('/userstats-service/wellness/daily/'):
                assert p.endswith('/abc-123')
                return 200, json.dumps({'allMetrics': {'metricsMap': {'WELLNESS_RESTING_HEART_RATE': [
                    {'calendarDate': D1, 'value': 48}]}}}).encode(), {}
            if p.startswith('/sleep-service/stats/sleep/daily/'):
                return 200, json.dumps({'individualStats': [{'calendarDate': D1, 'values': {
                    'totalSleepTimeInSeconds': 27000, 'deepTime': 5400, 'sleepScore': 80}}]}).encode(), {}
            if p == '/userprofile-service/userprofile/user-settings':
                return 200, b'{"userData": {"weight": 70000, "lactateThresholdHeartRate": 165}}', {}
            if p == '/biometric-service/heartRateZones':
                return 200, b'[{"sport": "CYCLING", "lactateThresholdHeartRateUsed": 166, "restingHeartRateUsed": 48, "maxHeartRateUsed": 190}]', {}
        else:
            if p == '/usersummary-service/v2/dailysummaries':
                return 200, json.dumps({'data': [{'calendarDate': D2, 'heartRate': {'minValue': 44, 'maxValue': 150,
                                                                                    'restingValue': 47}}]}).encode(), {}
            if p == '/sleep-service/sleep/dailySleepSummariesByDate':   # the Personal API's shape (field names as seen)
                return 200, json.dumps([{'calendarDate': D2, 'sleepTimeSeconds': 25200, 'deepSleepSeconds': 3600,
                                         'sleepScores': {'overall': {'value': 75, 'qualifierKey': 'FAIR'}},
                                         'sleepNeed': {'calendarDate': D2, 'baseline': 480, 'actual': 470},
                                         'avgHeartRate': 50.0, 'averageRespirationValue': 14.0}]).encode(), {}
            if p == '/userprofile-service/userprofile/settings':
                return 200, b'{"displayName": "abc-123", "measurementSystem": "metric"}', {}
            if p.startswith('/weight-service/weight/range/'):
                return 200, json.dumps({'dailyWeightSummaries': [
                    {'summaryDate': D1, 'latestWeight': {'calendarDate': D1, 'weight': 72000.0}},
                    {'summaryDate': D2, 'latestWeight': {'calendarDate': D2, 'weight': 71000.0}}]}).encode(), {}
            if p == '/biometric-service/heartRateZones/v2':
                return 200, b'{"zones": [{"sport": "DEFAULT", "lactateThresholdHeartRateUsed": 164, "restingHeartRateUsed": 47}]}', {}
        return 404, b'', {}


@contextlib.contextmanager
def keychain(values=None):
    store = dict(values if values is not None else {'api_key': 'the-key'})
    with mock.patch.object(secrets, 'get', lambda c, a: store.get(a) if c == 'garmin' else None), \
            mock.patch.object(secrets, 'put', lambda c, a, v: store.__setitem__(a, v)), \
            mock.patch.object(secrets, 'delete', lambda c, a: store.pop(a, None)):
        yield store


@contextlib.contextmanager
def fake_garmin(fake):
    with mock.patch.object(garmin_api, 'http', fake), mock.patch.object(garmin_api, 'sleep', lambda s: None):
        yield fake


def run_tl(t, args, said=None):
    host = mock.Mock(say=(said.append if said is not None else (lambda m: None)))
    out = io.StringIO()
    with mock.patch.dict(os.environ, {'TRAININGLOAD_ROOT': t.dir}), contextlib.redirect_stdout(out):
        tl.main(args, host=host)
    return out.getvalue()


def extract(t):
    """The newest extract's entry and its raw bundle (plain or gzipped JSON)."""
    import gzip
    e = extracts.load_manifest(t.paths)['extracts'][-1]
    p = extracts.path_of(t.paths, e)
    with (gzip.open(p, 'rt', encoding='utf-8') if p.endswith('.gz') else open(p, encoding='utf-8')) as f:
        return e, json.load(f)


def extract_text(t):
    e = extracts.load_manifest(t.paths)['extracts'][-1]
    with open(extracts.path_of(t.paths, e), encoding='utf-8') as f:
        return e, f.read()


class ReviewFixes(unittest.TestCase):
    def test_a_rate_limited_file_still_leaves_the_days_data(self):
        fake = FakeGarmin([act(1, D1), act(2, D2)], fail_first={'/download-service/': [429] * 50})
        start = datetime(2026, 1, 1, 7, tzinfo=timezone.utc)
        for i in ('1', '2'):
            fake.fits[i] = zipped(fit_file(start, [250] * 300, [150] * 300))
        with TempRoot() as t, keychain(), fake_garmin(fake):
            run_tl(t, ['pull', 'garmin', '--no-open'])
            m = master.load(t.paths)
            self.assertIn(D1, [d for d, _ in m.daily['hrv']])   # last night's HRV, though a file was throttled
            self.assertIn('rate limiting', connector_state.runs(t.paths, 'garmin')[-1]['stopped'])

    def test_a_failed_history_list_is_not_history_complete(self):
        with TempRoot(), keychain(), fake_garmin(FakeGarmin([act(1, D1)])), \
                mock.patch.object(garmin_api.Pull, 'older_pending', lambda self, ids: None):
            state = {}
            r = garmin_api.pull({'since': D2}, state)
            meta = json.loads(files.read_text(r['path']))['meta']
        self.assertTrue(r['more'])
        self.assertFalse(state.get('samples_complete'))
        self.assertFalse(meta['partial'])   # the day's data and the new rides were read whole: weigh-ins still reconcile
        self.assertIn('older activities failed', r['note'])

    def test_one_403_for_a_file_is_tried_again(self):
        fake = FakeGarmin([act(1, D1), act(2, D2)], fail_first={'/download-service/files/activity/2': [403]})
        start = datetime(2026, 1, 1, 7, tzinfo=timezone.utc)
        for i in ('1', '2'):
            fake.fits[i] = zipped(fit_file(start, [250] * 300, [150] * 300))
        with TempRoot() as t, keychain(), fake_garmin(fake):
            run_tl(t, ['pull', 'garmin', '--no-open'])
            state = connector_state.load(t.paths, 'garmin')
            self.assertEqual((state['samples_done'], state['samples_failed']), (['1'], {'2': 1}))
            run_tl(t, ['pull', 'garmin', '--no-open'])
            self.assertEqual(sorted(connector_state.load(t.paths, 'garmin')['samples_done']), ['1', '2'])


class Http(unittest.TestCase):
    def test_an_error_status_is_returned_and_its_connection_closed(self):
        body = io.BytesIO(b'{"error": "throttled"}')
        error = urllib.error.HTTPError('https://example.test', 429, 'Too Many Requests', {'Retry-After': '5'}, body)
        with mock.patch.object(net, 'open', side_effect=error):
            got = garmin_api.http('GET', 'https://example.test', {})
        self.assertEqual(got, (429, b'{"error": "throttled"}', {'Retry-After': '5'}))
        self.assertTrue(body.closed)   # not left for the garbage collector, holding the connection


class GarminApi(unittest.TestCase):
    def test_pull_with_a_key_needs_no_browser_and_stores_no_token_or_identity(self):
        with TempRoot() as t, keychain(), fake_garmin(FakeGarmin([act(1, D1), act(2, D2)])) as fake:
            run_tl(t, ['pull', 'garmin', '--no-open'])
            e, text = extract_text(t)
            self.assertTrue(e['id'].endswith('_garmin_api_full'), e['id'])
            for gone in ('tok1', 'the-key', 'Some One', 'someone', 'abc-123',   # no token, key or identity
                         '51.12', '-0.65', 'Hometown', 'Latitude', 'Longitude', 'locationName', 'Polyline'):   # or where
                self.assertNotIn(gone, text)
            m = master.load(t.paths)
            self.assertEqual(sorted(m.activities), ['garmin:1', 'garmin:2'])   # the browser pull's uids
            self.assertEqual(m.activities['garmin:1']['source'], 'garmin')
            for k in ('hrv', 'rhr', 'sleep'):
                self.assertIn(D1, [d for d, _ in m.daily[k]], k)
            self.assertEqual((m.thresholds[-1]['lthr'], m.thresholds[-1]['weight_kg']), (166, 70.0))
            state = connector_state.load(t.paths, 'garmin')
            self.assertEqual(state['endpoints'], {'hrv': 'hrv_daily', 'rhr': 'wellness_daily', 'sleep': 'sleep_stats'})
            self.assertNotIn('tok', json.dumps(state))
            # the next pull is incremental, with the window's dates
            fake.calls.clear()
            run_tl(t, ['pull', 'garmin', '--no-open'])
            q = next(c[2] for c in fake.calls if c[1].endswith('/search/activities'))
            self.assertIn('startDate', q)

    def test_falls_back_to_the_documented_paths_and_reads_their_shapes(self):
        said = []
        with TempRoot() as t, keychain(), fake_garmin(FakeGarmin([act(1, D1)], web_paths=False)):
            run_tl(t, ['pull', 'garmin', '--no-open'], said)
            m = master.load(t.paths)
            self.assertIn(D2, [d for d, _ in m.daily['rhr']])
            self.assertIn(D2, [d for d, _ in m.daily['sleep']])
            self.assertEqual(float(m.daily['rhr'][(D2, 'garmin')]['resting_hr']), 47)   # the master's CSV text
            night = m.daily['sleep'][(D2, 'garmin')]
            self.assertEqual([float(night[k]) for k in ('total_min', 'sleep_score', 'need_min', 'avg_hr')],
                             [420, 75, 470, 50])
            self.assertEqual(night['quality'], 'FAIR')
            snap = m.thresholds[-1]
            self.assertEqual((snap['lthr'], snap['resting_hr'], snap['weight_kg']), (164, 47, 71.0))
            state = connector_state.load(t.paths, 'garmin')
            self.assertEqual(state['endpoints']['sleep'], 'sleep_summaries')
            self.assertEqual(state['endpoints']['rhr'], 'dailysummaries_v2')
        self.assertFalse(any('does not offer' in s for s in said), said)   # FTP missing is not news

    def test_days_without_heart_rate_are_not_a_failed_window(self):
        def failed(heart):
            day = {'calendarDate': D2, 'calories': {'burnedTotal': 2000}, **heart}
            pull = garmin_api.Pull(mock.Mock(get=lambda path, params: {'data': [day]}), {'endpoints': {'rhr': 'dailysummaries_v2'}})
            self.assertEqual(pull.dataset('rhr', date(2026, 12, 1), date(2026, 12, 7)), [])
            return len(pull.failed)
        self.assertEqual(failed({'heartRate': {}}), 0)                          # before a watch that records it
        self.assertEqual(failed({'heartRate': {'restingValue': None}}), 0)
        self.assertEqual(failed({'heartRate': {'restingBpm': 47}}), 1)          # a renamed field is still reported
        self.assertEqual(failed({}), 1)

    def test_sleep_summary_shapes(self):
        rows = garmin_parse.parse_sleep([{'dailySleepDTO': {'calendarDate': D2, 'sleepTimeSeconds': 25200,
                                                          'sleepScores': {'overall': {'value': 75, 'qualifierKey': 'FAIR'}},
                                                          'sleepStartTimestampLocal': 1765090800000}}])
        self.assertEqual((rows[0]['total_min'], rows[0]['sleep_score'], rows[0]['quality']), (420, 75, 'FAIR'))
        self.assertRegex(rows[0]['bedtime'], r'^\d\d:\d\d$')

    def test_retries_a_throttled_call_and_renews_a_lapsed_token(self):
        fake = FakeGarmin([act(1, D1)], fail_first={'/hrv-service/': [429, 503], '/search/activities': [401]})
        with TempRoot() as t, keychain(), fake_garmin(fake):
            run_tl(t, ['pull', 'garmin', '--no-open'])
            self.assertIn(D1, [d for d, _ in master.load(t.paths).daily['hrv']])
        self.assertEqual(fake.tokens, 2)

    def test_a_refused_key_says_what_to_do(self):
        with TempRoot() as t, keychain(), fake_garmin(FakeGarmin([], token_status=401)):
            with self.assertRaisesRegex(DataError, 'tl connect garmin'):
                run_tl(t, ['pull', 'garmin', '--no-open'])
            self.assertFalse(connector_state.runs(t.paths, 'garmin')[-1]['ok'])

    def test_the_browser_pull_script_drops_where_as_well_as_who(self):
        from trainingload.connectors import garmin
        js = garmin.script(dict(since=None, today='2027-01-10'))
        self.assertIn("/latitude|longitude|polyline|^locationname$/i", js)
        self.assertRegex(js, r"Object\.keys\(a\)\.filter\(where\)\.forEach\(k => delete a\[k\]\)")

    def test_without_a_key_the_browser_pull_runs(self):
        with keychain({}), mock.patch.object(garmin, 'pull_browser', return_value=[]) as browser:
            self.assertEqual(garmin.method({}), 'browser')
            garmin.pull(mock.Mock(settings={}))
            browser.assert_called_once()
            with self.assertRaisesRegex(DataError, 'no key is connected'):
                garmin.method({'method': 'api'})
        with keychain():
            self.assertEqual((garmin.method({}), garmin.method({'method': 'browser'})), ('api', 'browser'))

    def test_api_and_browser_bundles_are_told_apart(self):
        meta = lambda s: {'schema': 1, 'meta': {'source': s}, 'activities': []}
        self.assertEqual(sources.detect(meta(garmin_api.SOURCE)), 'garmin_api')
        self.assertEqual(sources.detect(meta('Garmin Connect web API via logged-in browser session')), 'garmin')
        self.assertEqual(sources.method('garmin_api'), 'api')

    def test_connect_checks_the_key_and_keeps_it_with_its_expiry(self):
        with keychain({}) as kc, fake_garmin(FakeGarmin([])):
            garmin_api.connect_key('the-key', 90)
            self.assertEqual((kc['api_key'], kc['key_expires']), ('the-key', str(TODAY + timedelta(days=90))))
            garmin_api.disconnect()
            self.assertEqual(kc, {})
        with keychain({}) as kc, fake_garmin(FakeGarmin([], token_status=401)):
            with self.assertRaisesRegex(DataError, 'refused'):
                garmin_api.connect_key('the-key', 90)
            with self.assertRaisesRegex(DataError, "doesn't look like"):
                garmin_api.connect_key('two words')
            self.assertEqual(kc, {})

    def test_connect_needs_your_own_terminal(self):
        with TempRoot() as t, keychain({}), self.assertRaisesRegex(ToolkitError, 'needs your own terminal'):
            run_tl(t, ['connect', 'garmin'])

    def test_status_warns_before_the_key_expires(self):
        with keychain({'api_key': 'k', 'key_expires': str(TODAY + timedelta(days=5))}):
            level, msg, fix = garmin_api.attention()
            self.assertEqual(level, 'warn')
            self.assertIn('5 days', msg)
        with keychain({'api_key': 'k', 'key_expires': str(TODAY + timedelta(days=60))}):
            self.assertIsNone(garmin_api.attention())
        with keychain({'api_key': 'k', 'key_expires': str(TODAY - timedelta(days=1))}):
            self.assertIn('expired', garmin_api.attention()[1])

    def test_every_activity_gets_its_samples_once_and_garmins_values_are_kept(self):
        start = datetime(2026, 1, 1, 7, tzinfo=timezone.utc)
        fake = FakeGarmin([run(1, D1), run(2, D2, curve=True), dict(run(3, D2), manualActivity=True)])
        fake.fits['1'] = zipped(fit_file(start, [300 + (i % 2) * 20 for i in range(1500)], [160] * 1500, device=(1, 3121)))
        fake.fits['2'] = zipped(fit_file(start, [250] * 1300, [150] * 1300))
        with TempRoot() as t, keychain(), fake_garmin(fake):
            run_tl(t, ['pull', 'garmin', '--no-open'])
            a = master.load(t.paths).activities
            self.assertEqual(a['garmin:1']['mean_max_power']['1200'], 310)     # computed from the samples
            self.assertEqual(a['garmin:1']['np_w'], 300.0)                     # Garmin's own values are kept
            self.assertEqual(a['garmin:2']['mean_max_power']['1200'], 310)   # Garmin's values are kept...
            self.assertIn('900', a['garmin:2']['mean_max_power'])             # ...and the durations it lacks filled in
            asked = sorted(c[1] for c in fake.calls if 'download-service' in c[1])
            self.assertEqual(asked, ['/download-service/files/activity/1', '/download-service/files/activity/2'])
            e, raw = extract(t)                                                # 3 was entered by hand: no file
            self.assertEqual(raw['devices'], {'1': {'manufacturer': 1, 'product': 3121}})   # the model, no serial number
            self.assertEqual((a['garmin:1']['device'], a['garmin:1']['recorded']), ('Edge 530', ['hr', 'power']))
            self.assertNotIn('device', a['garmin:2'])
            self.assertTrue(e['path'].endswith('.json.gz'))
            self.assertEqual(sorted(raw['streams']), ['1', '2'])
            self.assertEqual(sorted(connector_state.load(t.paths, 'garmin')['samples_done']), ['1', '2'])
            # the next pull doesn't download them again, and the curve stays
            fake.calls.clear()
            run_tl(t, ['pull', 'garmin', '--no-open'])
            self.assertFalse([c for c in fake.calls if 'download-service' in c[1]])
            self.assertEqual(master.load(t.paths).activities['garmin:1']['mean_max_power']['1200'], 310)

    def test_recent_files_are_fetched_once_more_for_their_power_meter(self):
        start = datetime(2026, 1, 1, 7, tzinfo=timezone.utc)
        fake = FakeGarmin([run(1, ago(3)), run(2, ago(200))])   # 2 is older than the days the activity log shows
        for a in fake.acts:
            a['avgPower'] = 250
            fake.fits[str(a['activityId'])] = zipped(fit_file(start, [250] * 1300, [150] * 1300, device=(1, 4062),
                                                             sensors=((3, 2, None, None),)))
        with TempRoot() as t, keychain(), fake_garmin(fake):
            run_tl(t, ['pull', 'garmin', '--no-open'])
            self.assertEqual(master.load(t.paths).activities['garmin:1']['power_meter'], 'Bluetooth power meter')
            state = connector_state.load(t.paths, 'garmin')
            state.pop('power_meters_read')   # as a version before ADR 0056 left it
            connector_state.record(t.paths, 'garmin', dict(ok=True), state)
            for want in (['/download-service/files/activity/1'], []):
                fake.calls.clear()
                run_tl(t, ['pull', 'garmin', '--full', '--no-open'])
                self.assertEqual([c[1] for c in fake.calls if 'download-service' in c[1]], want)

    def history(self, n_old=3):
        """A fake Garmin with run 9 in the pull window and older runs 1..n_old, each with a FIT file."""
        start = datetime(2026, 1, 1, 7, tzinfo=timezone.utc)
        old = [run(i, '2024-05-%02d' % i) for i in range(1, n_old + 1)]
        fake = FakeGarmin([run(9, D1)] + old[::-1])   # Garmin's list: newest first
        for i in list(range(1, n_old + 1)) + [9]:
            fake.fits[str(i)] = zipped(fit_file(start, [250] * 1300, [150] * 1300))
        return fake

    def test_everyday_pulls_take_a_small_tranche_of_history(self):
        fake = self.history()
        said = []
        with TempRoot() as t, keychain(), fake_garmin(fake), mock.patch.object(garmin_api, 'TRANCHE', 2):
            run_tl(t, ['pull', 'garmin', '--no-open'], said)     # first pull (full): 2 of 4, newest first
            state = connector_state.load(t.paths, 'garmin')
            self.assertEqual(sorted(state['samples_done']), ['3', '9'])
            self.assertFalse(state.get('samples_complete'))
            run = connector_state.runs(t.paths, 'garmin')[-1]
            self.assertEqual((run['more'], run['left']), (True, 2))
            fake.window_only = [run_ for run_ in fake.acts if run_['activityId'] == 9]
            run_tl(t, ['pull', 'garmin', '--no-open'])           # incremental: the older ones, a tranche
            self.assertEqual(sorted(connector_state.load(t.paths, 'garmin')['samples_done']), ['1', '2', '3', '9'])
            run_tl(t, ['pull', 'garmin', '--no-open'])           # nothing left: the paging stops
            self.assertTrue(connector_state.load(t.paths, 'garmin')['samples_complete'])
            self.assertFalse(connector_state.runs(t.paths, 'garmin')[-1]['more'])
            self.assertEqual(master.load(t.paths).activities['garmin:1']['mean_max_power']['1200'], 250)

    def test_backfill_repeats_tranches_until_history_is_complete(self):
        fake = self.history(n_old=5)
        said = []
        with TempRoot() as t, keychain(), fake_garmin(fake), mock.patch.object(garmin_api, 'TRANCHE', 1), \
                mock.patch.object(garmin_api, 'BACKFILL_TRANCHE', 2):
            run_tl(t, ['pull', 'garmin', '--no-open'])            # first pull: 1 of 6
            fake.window_only = [fake.acts[0]]
            fake.calls.clear()
            run_tl(t, ['pull', 'garmin', '--backfill', '--no-open'], said)
            self.assertTrue(connector_state.load(t.paths, 'garmin')['samples_complete'])
            self.assertEqual(len(connector_state.load(t.paths, 'garmin')['samples_done']), 6)
            self.assertTrue(any('history complete after 3 tranche(s)' in x for x in said), said)
            # a backfill tranche skips the daily data: the window's is unchanged
            self.assertFalse([c for c in fake.calls if '/hrv-service/' in c[1]])
            self.assertIn('2024-05-01', master.load(t.paths).activities['garmin:1']['start_local'])

    def test_a_rate_limit_keeps_what_was_fetched_and_backfill_waits_it_out(self):
        fake = self.history()
        fake.fail_first = {'/download-service/files/activity/2': [429] * garmin_api.RETRIES}
        said, waited = [], []
        with TempRoot() as t, keychain(), fake_garmin(fake), mock.patch.object(garmin_api, 'TRANCHE', 1), \
                mock.patch.object(pull_cli.time, 'sleep', waited.append):
            run_tl(t, ['pull', 'garmin', '--no-open'])
            fake.window_only = [fake.acts[0]]
            run_tl(t, ['pull', 'garmin', '--backfill', '--no-open'], said)
            state = connector_state.load(t.paths, 'garmin')
            self.assertTrue(state['samples_complete'])
            self.assertEqual(sorted(state['samples_done']), ['1', '2', '3', '9'])
            self.assertEqual(waited, [1.0])                       # Garmin's Retry-After, then on
            stopped = [r for r in connector_state.runs(t.paths, 'garmin') if r.get('stopped')]
            self.assertEqual(stopped[0]['wait_s'], 1.0)
            self.assertFalse(any('start before since' in x for x in said), said)   # carried on purpose

    def test_a_key_refused_mid_tranche_keeps_what_was_fetched_and_says_so(self):
        fake = self.history()
        fake.fail_first = {'/download-service/files/activity/2': [401, 401]}
        said = []
        with TempRoot() as t, keychain(), fake_garmin(fake), mock.patch.object(garmin_api, 'TRANCHE', 1):
            run_tl(t, ['pull', 'garmin', '--no-open'])
            fake.window_only = [fake.acts[0]]
            run_tl(t, ['pull', 'garmin', '--backfill', '--no-open'], said)
            state = connector_state.load(t.paths, 'garmin')
            self.assertEqual(sorted(state['samples_done']), ['3', '9'])   # 3 came in before 2 failed
            last = connector_state.runs(t.paths, 'garmin')[-1]
            self.assertIn('stopped accepting the API key', last['stopped'])
            self.assertTrue(any('Stopped after tranche 1' in x for x in said), said)
            items = health.report(t.paths, False, None, connectors={'garmin': None})
            self.assertTrue(any(h['level'] == 'warn' and 'stopped early' in h['message'] for h in items), items)

    def test_an_unreadable_file_is_counted_as_done_and_backfill_stops_when_nothing_moves(self):
        fake = self.history()
        fake.fits['2'] = b'PK not a zip'                                    # permanently unreadable
        fake.fail_first = {'/download-service/files/activity/1': [500] * 400}   # keeps failing (the oldest)
        said = []
        with TempRoot() as t, keychain(), fake_garmin(fake), mock.patch.object(garmin_api, 'TRANCHE', 1), \
                mock.patch.object(garmin_api, 'BACKFILL_TRANCHE', 1):
            run_tl(t, ['pull', 'garmin', '--no-open'])
            fake.window_only = [fake.acts[0]]
            run_tl(t, ['pull', 'garmin', '--backfill', '--no-open'], said)
            state = connector_state.load(t.paths, 'garmin')
            self.assertIn('2', state['samples_done'])                       # not fetched again
            self.assertNotIn('1', state['samples_done'])
            self.assertTrue(any('no progress' in x for x in said), said)    # not 500 tranches of the same failure

    def test_a_rate_limit_on_the_activity_list_is_an_error_not_a_crash(self):
        fake = FakeGarmin([act(1, D1)], fail_first={'/search/activities': [429] * garmin_api.RETRIES})
        with TempRoot() as t, keychain(), fake_garmin(fake):
            with self.assertRaises(ToolkitError) as e:
                run_tl(t, ['pull', 'garmin', '--no-open'])
            self.assertIn('rate limiting', str(e.exception))

    def test_fit_samples_reads_every_channel_but_position(self):
        st, _ = garmin_parse.fit_contents(zipped(fit_file(datetime(2026, 1, 1, tzinfo=timezone.utc), [200, 210, 0], [140, 141, 142])))
        self.assertEqual(st, {'time': [0, 1, 2], 'watts': [200, 210, 0], 'heartrate': [140, 141, 142]})
        rec = {'timestamp': 10, 'power': 200, 'cadence': 85, 'fractional_cadence': 0.5, 'enhanced_speed': 3.4567,
               'enhanced_altitude': 12.34, 'temperature': 21, 'distance': 10.25}
        with mock.patch.object(garmin_api.fit, 'read', lambda data: {'record': [rec], 'file_id': [{'manufacturer': 1, 'product': 3121}]}):
            st, device = garmin_parse.fit_contents(b'fit')
        self.assertEqual(device, {'manufacturer': 1, 'product': 3121})
        self.assertEqual(st, {'time': [0], 'watts': [200], 'cadence': [85.5], 'velocity_smooth': [3.457],
                              'distance': [10.2], 'altitude': [12.3], 'temp': [21]})
        self.assertNotIn(0, garmin_api.fit.WANTED[20])   # position_lat
        self.assertNotIn(1, garmin_api.fit.WANTED[20])   # position_long
        self.assertNotIn(3, garmin_api.fit.WANTED[0])    # serial_number: one person's device

    def test_a_timeout_is_retried_then_recorded_not_fatal(self):
        fake = FakeGarmin([act(1, D1)], fail_first={'/hrv-service/': [garmin_api.NETWORK] * 8})
        with TempRoot() as t, keychain(), fake_garmin(fake):
            run_tl(t, ['pull', 'garmin', '--no-open'])
            _, raw = extract(t)
            self.assertTrue(any(f['error'].startswith('network') for f in raw['meta']['failed_windows']))
            self.assertIn('garmin:1', master.load(t.paths).activities)

    def test_check_shows_field_names_not_values(self):
        with TempRoot() as t, keychain(), fake_garmin(FakeGarmin([act(1, D1)])):
            out = run_tl(t, ['connect', 'garmin', '--check', '--json'])
        d = json.loads(out)
        self.assertTrue(d['ok'])
        text = json.dumps(d)
        for value in ('Ride 1', 'abc-123', '"48"', '70000', 'tok1'):
            self.assertNotIn(value, text)
        self.assertIn('activityName', text)
        self.assertIn(404, [p['status'] for p in d['paths']])   # the documented-only paths, in this fake


WEB = 'Garmin Connect web API via logged-in browser session'
FIT = zipped(fit_file(datetime(2026, 1, 1, 7, tzinfo=timezone.utc), [250] * 1300, [150] * 1300))


def ago(n):
    return str(TODAY - timedelta(days=n))


class Ratings(unittest.TestCase):
    TODAY = date(2026, 3, 20)

    def pull(self, fake):
        with keychain(), fake_garmin(fake):
            r = garmin_api.pull({'since': '2026-03-01'}, {'samples_complete': True}, today=self.TODAY)
        with (gzip.open if r['path'].endswith('.gz') else open)(r['path'], 'rt', encoding='utf-8') as f:
            return json.load(f), r

    def test_recent_sessions_get_the_athletes_rating_and_nothing_else_of_the_page(self):
        fake = FakeGarmin([act(1, '2026-03-19'), act(2, '2026-03-18'), act(3, '2026-03-17'), act(4, '2026-03-02')])
        fake.ratings = {'1': dict(directWorkoutRpe=70, directWorkoutFeel=0), '2': dict(duration=5), '4': dict(directWorkoutRpe=50)}
        raw, _ = self.pull(fake)
        self.assertNotIn('51.2', json.dumps(raw['activities']))
        self.assertNotIn('Hometown', json.dumps(raw))
        got = [(a['source_id'], a.get('rated_effort'), a.get('rated_feel'), a.get('rpe')) for a in garmin_adapter.to_canonical(raw)['activities']]
        self.assertEqual(sorted(got), [('1', 7, 1, None), ('2', None, None, None), ('3', None, None, None), ('4', None, None, None)])
        self.assertNotIn('/activity-service/activity/4', [c[1] for c in fake.calls])   # more than a week ago

    def test_a_key_without_them_stops_asking_and_the_pull_goes_on(self):
        fake = FakeGarmin([act(i, '2026-03-19') for i in range(1, 7)])
        fake.ratings = {str(i): 403 for i in range(1, 7)}
        raw, r = self.pull(fake)
        self.assertEqual(sum(c[1].startswith('/activity-service/') for c in fake.calls), garmin_api.REFUSALS)
        self.assertEqual((len(raw['activities']), r['stopped']), (6, ''))

    def test_only_real_ratings_are_read(self):
        self.assertEqual(garmin_adapter.rating(dict(directWorkoutRpe=40, directWorkoutFeel=75)), dict(rated_effort=4, rated_feel=4))
        for wrong in (dict(directWorkoutRpe=0), dict(directWorkoutRpe=255, directWorkoutFeel=255), dict(directWorkoutRpe=True, directWorkoutFeel='75'), {}):
            self.assertEqual(garmin_adapter.rating(wrong), {})


class FlakyGarmin(FakeGarmin):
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


class Tranches(unittest.TestCase):
    def setUp(self):
        self.t = self.enterContext(TempRoot())
        self.enterContext(keychain())

    def pull(self, fake, *extra):
        with fake_garmin(fake):
            run_tl(self.t, ['pull', 'garmin', '--no-open', *extra])
        return connector_state.load(self.t.paths, 'garmin')

    def test_new_activities_beyond_a_tranche_get_their_samples_later(self):
        fake = FlakyGarmin([run(1, ago(100))])
        with mock.patch.object(garmin_api, 'TRANCHE', 3):
            self.assertTrue(self.pull(fake)['samples_complete'])
            fake.acts = [run(i, ago(60 - 4 * (i - 2))) for i in range(12, 1, -1)] + fake.acts
            for _ in range(5):
                state = self.pull(fake)
        self.assertEqual(sorted(map(int, state['samples_done'])), list(range(1, 13)))
        self.assertTrue(state['samples_complete'])

    def test_a_refused_download_leaves_history_to_fetch(self):
        fake = FlakyGarmin([run(i, ago(i)) for i in (1, 2, 3, 4)])
        fake.fit_status = {'*': 403}
        self.assertFalse(self.pull(fake).get('samples_complete'))
        fake.fit_status = {'2': 403}   # now only one file is refused: the rest come, it is asked for again a few times,
        state = self.pull(fake)       # as any other failure is, and then not for ever
        self.assertEqual((sorted(state['samples_done']), state['samples_complete']), (['1', '3', '4'], False))
        for _ in range(garmin_api.GIVE_UP):
            state = self.pull(fake)
        self.assertEqual((sorted(state['samples_done']), state['samples_complete']), (['1', '2', '3', '4'], True))

    def test_a_file_that_always_fails_is_given_up_after_a_few_pulls(self):
        fake = FlakyGarmin([run(i, ago(i)) for i in (1, 2)])
        fake.fit_status = {'1': 400}
        state = self.pull(fake)
        self.assertEqual((state['samples_done'], state['samples_failed']), (['2'], {'1': 1}))
        for i in range(3, 3 + garmin_api.GIVE_UP - 1):
            fake.acts = [run(i, ago(0))] + fake.acts
            state = self.pull(fake)
        self.assertIn('1', state['samples_done'])
        self.assertEqual(state['samples_failed'], {})

    def test_a_reply_that_breaks_off_is_a_network_failure(self):
        for error in (http.client.IncompleteRead(b'x', 9), TimeoutError('timed out'), http.client.RemoteDisconnected()):
            with mock.patch.object(net, 'open', side_effect=error):
                self.assertEqual(garmin_api.http('GET', garmin_api.BASE, {})[0], garmin_api.NETWORK)

    def test_a_failed_window_is_asked_for_again_until_it_arrives(self):
        fake = FlakyGarmin([run(1, ago(1))])
        fake.bad_hrv = ago(365 - 89)
        self.pull(fake)
        self.assertEqual(service.window(self.t.paths, 'garmin')['hrv_since'], fake.bad_hrv)
        fake.bad_hrv = None
        self.pull(fake)
        self.assertEqual(len(master.load(self.t.paths).daily['hrv']), 366)
        self.assertEqual(service.gaps(extracts.load_manifest(self.t.paths), 'garmin'), {})
        self.assertEqual(service.window(self.t.paths, 'garmin')['hrv_since'], ago(7))

    def test_a_window_that_keeps_failing_is_given_up_and_stays_reported(self):
        fake = FlakyGarmin([run(1, ago(1))])
        fake.bad_hrv = ago(365 - 89)
        for i in range(1 + service.GAP_TRIES):
            fake.acts = [run(10 + i, ago(0))] + fake.acts   # so that no two pulls are the same file
            self.pull(fake)
        self.assertEqual(service.window(self.t.paths, 'garmin')['hrv_since'], ago(7))
        self.pull(fake)
        status = json.loads(run_tl(self.t, ['status', '--json']))
        [missing] = [h for h in status['health'] if 'still missing' in h['message']]
        self.assertEqual(missing['fix'], 'tl pull garmin --full')

    def test_a_weight_reply_in_another_form_deletes_no_weighins(self):
        p = garmin_api.Pull(mock.Mock(get=lambda *a, **k: {'unknown': {}}), {})
        p.dataset('weight', TODAY - timedelta(days=7), TODAY)
        self.assertEqual(p.unsure, {'weight'})


class PullWindow(unittest.TestCase):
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
            browser('p.json', '10', [run(6, '2026-06-05')], partial=True, activities_partial=True, error='429')
            self.assertEqual(lifecycle.deleted_at_source(t.paths), [])
            self.assertEqual(service.window(t.paths, 'garmin')['mode'], 'full')
            browser('f.json', '11', [run(i, f'2026-0{i}-05') for i in range(1, 7)], activities_partial=False)
            self.assertEqual(service.window(t.paths, 'garmin')['mode'], 'incremental')


if __name__ == '__main__':
    unittest.main()


class FitGet(unittest.TestCase):
    """tl fit get: an activity's original file from Garmin, into fit/ (ADR 0055)."""

    def test_the_original_is_saved_once_and_a_manual_activity_has_none(self):
        start = datetime(2026, 1, 1, 7, tzinfo=timezone.utc)
        raw = fit_file(start, [250] * 600, [150] * 600, device=(1, 3121))
        fake = FakeGarmin([act(1, D1), dict(act(3, D2), manualActivity=True)])
        fake.fits['1'] = zipped(raw)
        with TempRoot() as t, keychain(), fake_garmin(fake):
            run_tl(t, ['pull', 'garmin', '--no-open'])
            got = json.loads(run_tl(t, ['fit', 'get', 'garmin:1', '--json', '--no-open']))
            [r] = got['recordings']
            self.assertEqual((r['status'], r['device']), ('saved', 'Edge 530'))
            self.assertEqual(os.path.dirname(r['file']), t.paths.fit_files)
            self.assertTrue(os.path.basename(r['file']).startswith(f'{D1}_edge-530_1'))
            with open(r['file'], 'rb') as fh:
                self.assertEqual(fh.read(), raw)   # the .fit itself, out of Garmin's zip
            self.assertIsNone(got['compare'])
            fake.calls.clear()
            again = json.loads(run_tl(t, ['fit', 'get', 'garmin:1', '--json', '--no-open']))
            self.assertEqual(again['recordings'][0]['status'], 'already there')
            self.assertFalse([c for c in fake.calls if 'download-service' in c[1]])
            none = json.loads(run_tl(t, ['fit', 'get', D2, '--json', '--no-open']))
            self.assertEqual((none['recordings'][0]['status'], none['recordings'][0]['file']), ('Garmin has no original file of it', None))

    def test_a_ride_on_two_devices_is_both_recordings(self):
        from trainingload.ops import activities as op_activities
        fake = FakeGarmin([act(1, D1), act(2, D1)])
        with TempRoot() as t, keychain(), fake_garmin(fake):
            run_tl(t, ['pull', 'garmin', '--no-open'])
            row = {'uid': 'garmin:2', 'source_ids': 'garmin:2 garmin:1', 'start': f'{D1} 07:00'}
            with mock.patch.object(op_activities, '_run_rows', lambda p: ([row], {'garmin:2': row, 'garmin:1': row})):
                found = op_activities.recordings(t.paths, 'garmin:1')
            self.assertEqual([r['uid'] for r in found], ['garmin:2', 'garmin:1'])

    def test_without_a_key_it_says_to_connect(self):
        with keychain({}), self.assertRaises(DataError) as e:
            garmin_api.original('1')
        self.assertEqual(e.exception.code, 'needs_connect')
