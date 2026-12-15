"""Weigh-ins from Garmin (ADR 0037): every weigh-in is kept as a daily dataset, the first pull asks for ten years of
them, every later pull checks again from the newest one held, and the browser pull collects them as the API does."""
import os, unittest
from datetime import date, timedelta

from tests.helpers import TempRoot, activity, bundle
from tests.test_garmin_api import D1, D2, FakeGarmin, act, extract, fake_garmin, keychain, run_tl
from trainingload.connectors import garmin, garmin_parse
from trainingload.domain import schema
from trainingload.ingestion import service
from trainingload.store import master

TODAY = date.today()
RANGE = '/weight-service/weight/range/'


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


if __name__ == '__main__':
    unittest.main()
