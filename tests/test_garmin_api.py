"""The Garmin Personal API connector against a fake Garmin: the key in a fake keychain, tokens never stored, the same
uids as the browser pull, fallback paths for daily data, retries, expiry warnings, and tl connect garmin."""
import contextlib, io, json, os, unittest, urllib.parse
from datetime import date, timedelta
from unittest import mock

from tests.helpers import TempRoot
from trainingload import sources
from trainingload.cli import tl
from trainingload.connectors import garmin, garmin_api
from trainingload.platform import secrets
from trainingload.platform.errors import DataError, ToolkitError
from trainingload.store import connector_state, extracts, master

TODAY = date.today()
D1, D2 = str(TODAY - timedelta(days=3)), str(TODAY - timedelta(days=2))


def act(i, day):
    return {'activityId': i, 'activityName': f'Ride {i}', 'startTimeLocal': f'{day} 07:00:00',
            'startTimeGMT': f'{day} 06:00:00', 'activityType': {'typeKey': 'cycling'}, 'duration': 3600.0,
            'averageHR': 140.0, 'avgPower': 200.0, 'normPower': 210.0, 'trainingStressScore': 70.0,
            'ownerDisplayName': 'someone', 'ownerFullName': 'Some One', 'ownerId': 42}


class FakeGarmin:
    """Answers like the Personal API. offered: which variant paths exist (others 404)."""

    def __init__(self, acts, web_paths=True, token_status=200, fail_first=None):
        self.acts, self.web_paths, self.token_status = acts, web_paths, token_status
        self.fail_first = dict(fail_first or {})   # path fragment -> statuses to return first
        self.calls, self.tokens = [], 0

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
        if p.endswith('/activities/search/activities'):
            return 200, json.dumps(self.acts if q['start'] == '0' else []).encode(), {}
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


def extract_text(t):
    e = extracts.load_manifest(t.paths)['extracts'][-1]
    with open(extracts.path_of(t.paths, e)) as f:
        return e, f.read()


class GarminApi(unittest.TestCase):
    def test_pull_with_a_key_needs_no_browser_and_stores_no_token_or_identity(self):
        with TempRoot() as t, keychain(), fake_garmin(FakeGarmin([act(1, D1), act(2, D2)])) as fake:
            run_tl(t, ['pull', 'garmin', '--no-open'])
            e, text = extract_text(t)
            self.assertTrue(e['id'].endswith('_garmin_api_full'), e['id'])
            for gone in ('tok1', 'the-key', 'Some One', 'someone', 'abc-123'):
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

    def test_sleep_summary_shapes(self):
        rows = garmin_api.parse_sleep([{'dailySleepDTO': {'calendarDate': D2, 'sleepTimeSeconds': 25200,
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


if __name__ == '__main__':
    unittest.main()
