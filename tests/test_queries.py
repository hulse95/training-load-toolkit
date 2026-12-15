"""ops/queries.py (ADR 0028): the read-only answers behind tl serve and the assistant tools. They decide what an AI
provider sees, so: the fields are a summary (no locations, notes or samples), ranges are capped, filters work."""
import os, unittest
from datetime import date, timedelta

from tests.helpers import CONFIG, TempRoot, activity, bundle
from trainingload.cli import analyse
from trainingload.ingestion import service
from trainingload.ops import queries
from trainingload.platform import files
from trainingload.platform.errors import DataError
from trainingload.plan import build as plan_build

AS_OF = date(2026, 12, 2)
SUMMARY_FIELDS = {'uid', 'start', 'name', 'sport', 'type', 'hours', 'km', 'elevation_m', 'tss', 'np_w', 'avg_hr',
                  'intensity_factor', 'race', 'tss_method', 'corrected'}


class Queries(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.t = TempRoot(CONFIG).__enter__()
        acts = [activity(f'garmin:{i}', f'{AS_OF - timedelta(days=2 * i)} 08:00:00', hours=1.5, np_w=190, avg_hr=140,
                         description='private note', start_lat=51.5, start_lng=-0.1)
                for i in range(20)]
        acts.append(activity('garmin:99', f'{AS_OF - timedelta(days=1)} 07:00:00', sport='run', hours=0.5, avg_hr=150))
        service.ingest(cls.t.paths, cls.t.write('a.json', bundle(acts)))
        analyse.run_analysis(cls.t.paths, AS_OF)

    @classmethod
    def tearDownClass(cls):
        cls.t.__exit__(None, None, None)

    def test_today_is_a_summary_with_readiness_and_load(self):
        s = queries.today(self.t.paths)
        self.assertEqual(s['as_of'], str(AS_OF))
        self.assertTrue({'readiness', 'ctl', 'atl', 'tsb', 'form_zone', 'last_session', 'planned', 'note'} <= set(s))
        self.assertEqual(s['planned'], [])   # no plan
        self.assertIn('not medical advice', s['note'])

    def test_activities_carry_summary_fields_only(self):
        r = queries.activities(self.t.paths, today=AS_OF)
        self.assertEqual(r['count'], 15)   # the default 28 days
        for a in r['activities']:
            self.assertEqual(set(a), SUMMARY_FIELDS)
        self.assertNotIn('private note', repr(r))
        self.assertNotIn('51.5', repr(r))
        starts = [a['start'] for a in r['activities']]
        self.assertEqual(starts, sorted(starts, reverse=True))   # newest first

    def test_activities_filter_by_sport_and_range(self):
        runs = queries.activities(self.t.paths, sport='run', today=AS_OF)
        self.assertEqual([a['uid'] for a in runs['activities']], ['garmin:99'])
        r = queries.activities(self.t.paths, AS_OF - timedelta(days=4), AS_OF, today=AS_OF)
        self.assertEqual(r['count'], 4)   # 3 rides and the run

    def test_ranges_are_capped_and_checked(self):
        with self.assertRaisesRegex(DataError, 'at most 400 days'):
            queries.fitness(self.t.paths, AS_OF - timedelta(days=400), AS_OF, today=AS_OF)
        with self.assertRaisesRegex(DataError, 'before it starts'):
            queries.weeks(self.t.paths, AS_OF, AS_OF - timedelta(days=1), today=AS_OF)

    def test_fitness_and_weeks(self):
        f = queries.fitness(self.t.paths, today=AS_OF)
        self.assertEqual(f['days'][-1]['date'], str(AS_OF))
        self.assertLessEqual(len(f['days']), 42)   # the default 42 days, or fewer if the history is shorter
        self.assertEqual(set(f['days'][-1]), {'date', 'tss', 'ctl', 'atl', 'tsb', 'hours'})
        w = queries.weeks(self.t.paths, today=AS_OF)
        self.assertTrue(w['weeks'])
        self.assertTrue(all('week_start' in x and 'tss' in x for x in w['weeks']))

    def test_plan_without_one_and_with_one(self):
        self.assertIsNone(queries.plan(self.t.paths, today=AS_OF)['plan'])
        folder = os.path.join(self.t.paths.plans, '2026_11_30 plan')
        os.makedirs(folder)
        files.write_json(os.path.join(folder, 'plan.json'), {'start': '2026-11-30', 'sport': 'bike'})
        files.write_csv(os.path.join(folder, 'sessions.csv'), ['week', 'phase', 'day', 'date', 'sport', 'session', 'hours',
                                                              'planned_tss'],
                        [[1, 'Base', 'Tue', '2026-12-01', 'bike', 'Z2 ride', 1.5, 70],
                         [1, 'Base', 'Thu', '2026-12-03', 'bike', 'Tempo', 1.0, 60]])
        plan_build.build(self.t.paths, folder)   # a plan is in force once it is built
        try:
            p = queries.plan(self.t.paths, today=AS_OF)
            self.assertEqual(p['plan']['folder'], '2026_11_30 plan')
            self.assertEqual([s['session'] for s in p['sessions']], ['Z2 ride', 'Tempo'])
            self.assertTrue(all(d['start'][:10] <= str(AS_OF) for d in p['done']))   # done: past days only
        finally:
            import shutil
            shutil.rmtree(folder)

    def test_events_and_thresholds(self):
        self.assertEqual(queries.events(self.t.paths), dict(events=[], problems=[]))
        th = queries.thresholds(self.t.paths)
        self.assertEqual(th['as_of'], str(AS_OF))
        self.assertIn('ftp_w', th['units'])
