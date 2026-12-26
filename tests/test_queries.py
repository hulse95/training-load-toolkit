"""ops/queries.py (ADR 0028): the read-only answers behind tl serve and the assistant tools. They decide what an AI
provider sees, so: the fields are a summary (no locations, notes or samples), ranges are capped, filters work."""
import os, unittest
from datetime import date, timedelta
from unittest import mock

from tests.helpers import CONFIG, TempRoot, activity, bundle
from trainingload.cli import analyse
from trainingload.dashboard import actions as gather, build, plan_files
from trainingload.ingestion import service
from trainingload.ops import activities as op_act, health, queries
from trainingload.platform import files
from trainingload.platform.errors import DataError
from trainingload.plan import build as plan_build
from tests import test_ops
from trainingload.analysis import runs
from trainingload.assist import catalogue
from trainingload.athlete import events as events_mod
from trainingload.web import server

AS_OF = date(2026, 12, 2)
SUMMARY_FIELDS = {'uid', 'start', 'name', 'sport', 'type', 'hours', 'km', 'elevation_m', 'tss', 'np_w', 'avg_hr',
                  'intensity_factor', 'race', 'rated_effort', 'rated_feel', 'rated_source', 'tss_method', 'corrected'}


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


TODAY = date(2026, 12, 10)
CAMP = dict(name='Camp', start='2027-01-04', type='camp')


def fails(*a):
    raise ValueError('charts broke')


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

    def test_a_session_that_clashes_says_so(self):
        """With today's readiness, or with an event: in today's answer, and in tl status with the fix (ADR 0081)."""
        cfg = files.read_json(self.t.paths.config_file)
        files.write_json(self.t.paths.config_file, dict(cfg, readiness_rules=dict(tsb_min=99)))   # any form is a red day
        path = os.path.join(self.folder, 'sessions.csv')
        away = next(r['date'] for r in self.rows() if '2026-12-19' <= r['date'] <= '2026-12-23' and r['sport'] == 'run')
        test_ops.write_text(path, files.read_text(path).replace(f'{away},run', f'{away},bike'))   # the trip is running only
        analyse.run_analysis(self.t.paths, TODAY)
        planned = [x for x in queries.today(self.t.paths, TODAY)['planned'] if x['date'] == str(TODAY)]
        self.assertIn('recovery first', planned[0]['clash'])
        run = runs.latest(self.t.paths)
        found = queries.clashes(self.t.paths, run.folder, TODAY)
        self.assertEqual({(str(d), s['clash']['about']) for d, s in found}, {(str(TODAY), 'readiness'), (away, 'event')})
        with mock.patch('trainingload.platform.clock.today', lambda *a: TODAY):
            item, = [i for i in health.report(self.t.paths, True, run.name) if i['about'] == 'plan' and i['level'] == 'warn']
        self.assertIn('Trip: only run.', item['message'])
        self.assertIn('tl plan adapt', item['fix'])
        events = gather.with_limits(self.t.paths, build.read_events(run.folder, run.config))   # what actions read
        cal = gather.calendar(self.t.paths, events, TODAY)[0]
        self.assertEqual([cal.ruled_out(date(2026, 12, 21), x) for x in ('bike', 'run')], [True, False])
        later = queries.clashes(self.t.paths, run.folder, TODAY + timedelta(days=1))   # the readiness was another day's
        self.assertEqual([s['clash']['about'] for _, s in later], ['event'])

    def test_what_the_plan_leaves_short_of_its_goal(self):
        run = runs.latest(self.t.paths)
        goal = dict(run.config['goal'], ctl=200)
        folder = os.path.join(self.t.paths.plans, '2026_11_30 plan')
        rows, info = build.read_plan(folder, TODAY, 200)
        look = plan_files.outlook(self.t.paths, folder, rows, info, run.metrics['thresholds'], goal, TODAY)
        self.assertIsNone(look['check'])   # a race, not a test
        self.assertRegex(look['notes'][0], r'peaks at \d+ on .*, under your goal of 200')
        found = queries.outlook(self.t.paths, run.folder, TODAY)
        self.assertEqual(set(found), {'check', 'notes'})
        with mock.patch('trainingload.platform.clock.today', lambda *a: TODAY), \
                mock.patch.object(queries, 'outlook', lambda *a: dict(check=dict(level='very ambitious', text='Far.'), notes=['No rest.'])):
            self.assertIn('Far. No rest.', [i['message'] for i in health.report(self.t.paths, True, run.name)])

    def test_settings_that_cannot_be_read_are_said(self):
        about = lambda: [i for i in health.report(self.t.paths, True, None) if i['about'] == 'config']
        self.assertEqual(about(), [])
        files.write_text(self.t.paths.config_file, '{"a":')
        self.assertIn('not valid JSON', about()[0]['message'])

    def test_an_estimate_a_test_replaced_isnt_mentioned(self):
        est = dict(held=dict(name='Break', ended='2026-10-01'), in_use=True, estimate=260)
        for source, n in (('estimate', 1), ('config', 0)):
            m = dict(thresholds=dict(compared=dict(ftp_w=est), sources=dict(ftp_w=source)))
            self.assertEqual(len(health._thresholds(m)), n, source)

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
