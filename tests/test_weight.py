"""Weigh-ins from Garmin (ADR 0037): every weigh-in is kept as a daily dataset, the first pull asks for ten years of
them, every later pull checks again from the newest one held, and the browser pull collects them as the API does."""
import json, os, unittest
from datetime import date, datetime, timedelta
from unittest import mock

from tests.helpers import CONFIG, TempRoot, activity, bundle, hold_today
from tests.test_garmin_api import D1, D2, FakeGarmin, act, extract, fake_garmin, keychain, run_tl
from trainingload.analysis import compute
from trainingload.connectors import garmin, garmin_parse
from trainingload.domain import schema
from trainingload.ingestion import service
from trainingload.athlete import config
from trainingload.platform import clock
from trainingload.store import master

TODAY = date.today()


def setUpModule():
    hold_today(TODAY)


RANGE = '/weight-service/weight/range/'


def later(minutes=5):
    """A pull a few minutes after the last (two pulls in one second are observed at the same moment)."""
    return mock.patch.object(clock, 'now', return_value=datetime.now() + timedelta(minutes=minutes))


def weight_calls(fake):
    return [c[1][len(RANGE):].split('/') for c in fake.calls if c[1].startswith(RANGE)]


class ParseWeight(unittest.TestCase):
    def test_grams_become_kg_and_a_day_without_a_weight_is_skipped(self):
        rows = garmin_parse.parse_weight({'dailyWeightSummaries': [
            {'summaryDate': '2026-12-14', 'numOfWeightEntries': 2, 'minWeight': 69500.0, 'maxWeight': 70040.0,
             'latestWeight': {'calendarDate': '2026-12-14', 'weight': 70000.0, 'bmi': 22.0, 'bodyFat': 15.0,
                              'bodyWater': 60.1, 'muscleMass': 35500.0, 'boneMass': 3300.0}},
            {'summaryDate': '2026-12-13', 'latestWeight': {'weight': 74.0}},   # already kg
            {'summaryDate': '2026-12-12', 'latestWeight': {'weight': None}},
            {'summaryDate': '2026-12-11'}]})
        self.assertEqual(rows[0], dict(date='2026-12-14', weight_kg=70.0, min_kg=69.5, max_kg=70.04, entries=2, bmi=22.0,
                                       body_fat_pct=15.0, body_water_pct=60.1, muscle_mass_kg=35.5, bone_mass_kg=3.3))
        self.assertEqual((rows[1]['date'], rows[1]['weight_kg'], rows[1]['body_fat_pct']), ('2026-12-13', 74.0, ''))
        self.assertEqual(len(rows), 2)
        self.assertEqual(garmin_parse.parse_weight(None), [])


class PullWeight(unittest.TestCase):
    def test_every_weigh_in_is_kept_ten_years_first_then_from_the_newest_on_every_pull(self):
        with TempRoot() as t, keychain(), fake_garmin(FakeGarmin([act(1, D1)], web_paths=False)) as fake:
            run_tl(t, ['pull', 'garmin', '--no-open'])
            m = master.load(t.paths)
            self.assertEqual({d: float(r['weight_kg']) for (d, _), r in m.daily['weight'].items()}, {D1: 72.0, D2: 71.0})
            self.assertEqual(m.thresholds[-1]['weight_kg'], 71.0)   # the newest weigh-in
            first = weight_calls(fake)
            self.assertEqual(first[0][0], str(TODAY - timedelta(days=3650)))
            self.assertEqual(first[-1][1], str(TODAY))
            self.assertEqual(len(first), 10 + 1)   # yearly windows, and no extra call for the profile's weight
            e, raw = extract(t)
            self.assertEqual(e['weight_since'], first[0][0])
            self.assertEqual({r['date'] for r in raw['weight']}, {D1, D2})   # (the fake answers every window alike)
            self.assertEqual(raw['meta']['weight_since'], first[0][0])
            # the next pull checks again, from a week before the newest weigh-in held
            fake.calls.clear()
            run_tl(t, ['pull', 'garmin', '--no-open'])
            again = weight_calls(fake)
            self.assertEqual(again, [[str(date.fromisoformat(D2) - timedelta(days=7)), str(TODAY)]])

    def test_window_asks_for_ten_years_until_weight_is_held(self):
        with TempRoot() as t:
            service.ingest(t.paths, t.write('a.json', bundle([activity()])))
            w = service.window(t.paths, 'garmin', today=date(2026, 12, 15))
            self.assertEqual((w['weight_since'], w['last_weight_in_master']), ('2016-12-17', None))
            service.ingest(t.paths, t.write('b.json', bundle([], weight=[dict(date='2026-12-10', weight_kg=75.0)])))
            w = service.window(t.paths, 'garmin', today=date(2026, 12, 15))
            self.assertEqual((w['weight_since'], w['last_weight_in_master']), ('2026-12-03', '2026-12-10'))

    def test_a_data_folder_from_before_weight_reads_and_rebuilds(self):
        with TempRoot() as t:
            service.ingest(t.paths, t.write('a.json', bundle([activity()])))
            os.remove(os.path.join(t.paths.master, 'weight.csv'))
            self.assertEqual(master.load(t.paths).daily['weight'], {})
            service.rebuild(t.paths)
            self.assertTrue(os.path.exists(os.path.join(t.paths.master, 'weight.csv')))


class OnlyD2(FakeGarmin):
    """Garmin after the D1 weigh-in was deleted in Garmin Connect."""

    def __call__(self, method, url, headers, timeout=60):
        status, body, h = super().__call__(method, url, headers, timeout)
        if RANGE in url and status == 200:
            body = json.dumps({'dailyWeightSummaries': [s for s in json.loads(body)['dailyWeightSummaries']
                                                        if s['summaryDate'] != D1]}).encode()
        return status, body, h


class DeletedWeighIns(unittest.TestCase):
    def dates(self, t):
        return sorted(d for d, _ in master.load(t.paths).daily['weight'])

    def test_a_weigh_in_deleted_at_garmin_goes_and_a_rebuild_agrees(self):
        with TempRoot() as t, keychain():
            with fake_garmin(FakeGarmin([act(1, D1)], web_paths=False)):
                run_tl(t, ['pull', 'garmin', '--no-open'])
            self.assertEqual(self.dates(t), [D1, D2])
            said = []
            with fake_garmin(OnlyD2([act(1, D1)], web_paths=False)), later():
                run_tl(t, ['pull', 'garmin', '--no-open'], said)
            self.assertEqual(self.dates(t), [D2])
            e, raw = extract(t)
            self.assertEqual((raw['meta']['complete'], e['merge']['weight_rows_removed']), (['weight'], 1))
            self.assertTrue(any('1 weigh-in day removed' in s for s in said), said)
            service.rebuild(t.paths)   # the older extract still holds D1: the later complete check keeps it out
            self.assertEqual(self.dates(t), [D2])

    def test_a_failed_weight_window_removes_nothing(self):
        with TempRoot() as t, keychain():
            with fake_garmin(FakeGarmin([act(1, D1)], web_paths=False)):
                run_tl(t, ['pull', 'garmin', '--no-open'])
            fake = OnlyD2([act(1, D1)], web_paths=False, fail_first={RANGE: [500] * 10})
            with fake_garmin(fake), later():   # the profile's own weight call fails too: a path without a date
                run_tl(t, ['pull', 'garmin', '--no-open'])
            self.assertEqual(extract(t)[1]['meta']['complete'], [])
            self.assertEqual(self.dates(t), [D1, D2])

    def test_the_order_extracts_merge_in_does_not_matter(self):
        old = bundle([], weight=[dict(date='2026-12-10', weight_kg=70.0), dict(date='2026-12-12', weight_kg=75.0)])
        new = bundle([], weight=[dict(date='2026-12-12', weight_kg=75.0)])
        new['meta'].update(pulled_at='2026-12-15T08:00:00', weight_since='2026-12-01', complete=['weight'])
        outside = bundle([], weight=[dict(date='2026-11-20', weight_kg=71.0)])   # before the checked window: kept
        other = bundle([], source='withings', weight=[dict(date='2026-12-10', weight_kg=69.0)])   # not this check's
        rows = lambda m: sorted(d for d, s in m.daily['weight'] if s == 'garmin')
        a = master.Master()
        for i, (b, at) in enumerate([(old, '2026-12-13T08:00:00Z'), (outside, '2026-12-13T09:00:00Z'),
                                     (other, '2026-12-14T08:00:00Z'), (new, '2026-12-15T08:00:00Z')]):
            a, _ = master.merge(a, b, f'e{i}', at)
        z = master.Master()
        for i, (b, at) in enumerate([(new, '2026-12-15T08:00:00Z'), (old, '2026-12-13T08:00:00Z'),
                                     (outside, '2026-12-13T09:00:00Z')]):
            z, _ = master.merge(z, b, f'e{i}', at)
        self.assertEqual(rows(a), ['2026-11-20', '2026-12-12'])
        self.assertEqual(rows(z), rows(a))
        self.assertIn(('2026-12-10', 'withings'), a.daily['weight'])   # another source's weigh-ins stay


class PerKg(unittest.TestCase):
    W = [(date(2026, 3, 1), 75.0), (date(2026, 3, 11), 74.0), (date(2026, 6, 1), 72.0)]

    def analyse(self, as_of, cal=(), acts=None):
        acts = acts or [activity('garmin:1', '2026-03-14 09:00:00', hours=1, avg_hr=150, np_w=280,
                                 mean_max_power={'1200': 300.0})]
        b = bundle(acts, thresholds={'ftp_w': 250, 'lthr': 170, 'resting_hr': 45, 'ftp_date': '2026-03-05'},
                   weight=[dict(date=str(d), weight_kg=kg) for d, kg in self.W])
        m, _ = master.merge(master.Master(), b, 'e1', '2026-03-05T08:00:00Z')
        return compute.analyse(m, config.with_calendar({**config.DEFAULTS, **CONFIG}, list(cal)), as_of)

    def test_the_nearest_weigh_in_within_a_month_either_side(self):
        self.assertEqual(compute.weight_near(self.W, date(2026, 3, 6)), (date(2026, 3, 1), 75.0))   # a tie: earlier
        self.assertEqual(compute.weight_near(self.W, date(2026, 3, 8)), (date(2026, 3, 11), 74.0))
        self.assertIsNone(compute.weight_near(self.W, date(2026, 4, 20)))
        self.assertIsNone(compute.weight_near([], date(2026, 4, 20)))

    def test_ftp_per_kg_now_and_when_set_and_an_old_weigh_in_is_not_today(self):
        w = self.analyse(date(2026, 3, 31)).metrics['weight']
        self.assertEqual((w['latest'], w['current'], w['last_28d_avg']), (['2026-03-11', 74.0], ['2026-03-11', 74.0], 74.0))   # 1 Mar: outside the 28 days
        p = w['per_kg']['ftp_w']
        self.assertEqual((p['ftp_from'], p['now']['w_per_kg'], p['at_ftp']['weight_date'], p['at_ftp']['w_per_kg']),
                         ('2026-02-01', round(250 / 74, 2), '2026-03-01', round(250 / 75, 2)))   # from: when reported
        w = self.analyse(date(2026, 5, 31)).metrics['weight']   # the 11 Mar weigh-in is 81 days old: still today's
        self.assertIsNotNone(w['current'])
        w = self.analyse(date(2026, 5, 30) + timedelta(days=60)).metrics['weight']   # June's counts, March's alone not
        self.assertEqual(w['latest'][0], '2026-06-01')
        w = self.analyse(date(2026, 12, 31)).metrics['weight']
        self.assertIsNone(w['current'])
        self.assertIsNone(w['per_kg']['ftp_w']['now'])

    def test_a_test_event_gets_its_implied_ftp_per_kg_and_none_without_weight(self):
        from tests.test_events import ev
        res = self.analyse(date(2026, 3, 31), [ev(name='FTP test', start='2026-03-14', type='test', sport='bike')])
        b = res.metrics['benchmarks'][0]
        self.assertEqual((b['implied_ftp_w'], b['weight_kg'], b['weight_date']), (285, 74.0, '2026-03-11'))
        self.assertEqual(b['w_per_kg'], round(285 / 74, 2))
        res = self.analyse(date(2026, 9, 30), [ev(name='Late test', start='2026-09-14', type='test', sport='bike')],
                           acts=[activity('garmin:2', '2026-09-14 09:00:00', hours=1, avg_hr=150, np_w=280,
                                          mean_max_power={'1200': 300.0})])
        self.assertNotIn('w_per_kg', res.metrics['benchmarks'][0])
        self.assertNotIn('weight', compute.analyse(master.merge(master.Master(), bundle([activity()]), 'e', 'x')[0],
                                                   {**config.DEFAULTS, **CONFIG}, date(2026, 1, 31)).metrics)


class BrowserAndSchema(unittest.TestCase):
    def test_the_browser_pull_asks_from_the_window_and_its_rows_reach_the_master(self):
        js = garmin.script(dict(since='2026-12-01', weight_since='2026-12-03'))
        self.assertIn("const WEIGHT_SINCE = '2026-12-03';", js)
        self.assertIn('/weight-service/weight/range/', js)
        with TempRoot() as t:
            raw = {'schema': 1, 'activities': [act(1, D1)], 'profile': None,
                   'meta': {'source': 'Garmin Connect web API via logged-in browser session', 'mode': 'incremental',
                            'since': D1, 'pulled_at': '2026-12-15T08:00:00', 'weight_since': D1},
                   'weight': [{'date': D1, 'weight_kg': 70.0, 'min_kg': '', 'max_kg': '', 'entries': 1, 'bmi': '',
                               'body_fat_pct': '', 'body_water_pct': '', 'muscle_mass_kg': '', 'bone_mass_kg': ''}]}
            service.ingest(t.paths, t.write('garmin_bundle_x.json', raw))
            self.assertEqual(float(master.load(t.paths).daily['weight'][(D1, 'garmin')]['weight_kg']), 70.0)

    def test_a_weight_that_is_not_a_number_is_refused(self):
        errs, _ = schema.validate(bundle([], weight=[dict(date='2026-12-10', weight_kg='heavy')],
                                         meta=dict(source='x', weight_since='soon')))
        self.assertTrue(any('weight' in e and 'number' in e for e in errs), errs)
        self.assertTrue(any('weight_since' in e for e in errs), errs)
        errs, _ = schema.validate(bundle([], meta=dict(source='x', complete=['weight'])))   # no weight_since
        self.assertTrue(any('meta.complete' in e for e in errs), errs)


if __name__ == '__main__':
    unittest.main()
