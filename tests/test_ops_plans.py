"""Plan folders archived, brought back, deleted and replaced (ADR 0067), workouts written by hand (ADR 0068) and the goal
check in a new plan (ADR 0069)."""
import contextlib, io, json, os, unittest
from datetime import date, timedelta
from unittest import mock

from tests.helpers import CONFIG, TempRoot, activity, bundle
from tests.test_ops import write_text
from tests.test_tl import FakeHost
from trainingload.analysis import runs
from trainingload.cli import analyse, tl
from trainingload.dashboard import plan_files
from trainingload.ingestion import backup, service
from trainingload.ops import commands, plan as op_plan, plans, queries
from trainingload.plan import build
from trainingload.platform import files, plan_folders
from trainingload.platform.errors import DataError

TODAY = date(2026, 12, 10)
WORKOUT = '15m z2, 4x(8m 95-100% / 4m z1), 10m z1'


class Base(unittest.TestCase):
    def setUp(self):
        self.t = TempRoot(CONFIG).__enter__()
        self.p = self.t.paths
        acts = [activity(f'garmin:{i}', f'2026-11-{2 + 2 * i:02d} 08:00:00', hours=1.5 + i / 10, np_w=190, avg_hr=140) for i in range(13)]
        service.ingest(self.p, self.t.write('a.json', bundle(acts)))
        analyse.run_analysis(self.p, date(2026, 11, 27))
        write_text(self.p.events_file, 'name,start,end,type,priority,sport,discipline,duration_h,limits\n'
                                       'Fondo,2027-04-17,,race,A,bike,gran_fondo,6,\n')
        self.old = self.plan('2026_11_30 Old', '2026-11-30')

    def tearDown(self):
        self.t.__exit__(None, None, None)

    def plan(self, name, start):
        folder = os.path.join(self.p.plans, name)
        os.makedirs(folder)
        files.write_json(os.path.join(folder, 'plan.json'), {
            'start': start, 'mode': 'generate', 'weekly_hours': {'min': 6, 'max': 10}, 'working': {'ftp_w': 250}})
        build.build(self.p, folder)
        return folder

    def call(self, op, **q):
        return commands.call(self.p, op, q, today=TODAY)

    def rows(self, folder):
        return files.read_csv(os.path.join(folder, 'sessions.csv'))

    def tree(self):
        out = {}
        for d, _, fs in os.walk(self.p.plans):
            for f in fs:
                with open(os.path.join(d, f), 'rb') as h:
                    out[os.path.relpath(os.path.join(d, f), self.p.plans)] = h.read()
        return out


class Rebuilt(Base):
    """What a later rebuild makes of the athlete's own sessions, and changes stopped part-way."""
    def test_a_long_session_of_your_own_skipped_after_a_rebuild_stays_out(self):
        day = next(r for r in self.rows(self.old) if '_long' in r['template'] and r['date'] > '2026-12-21')['date']
        self.call('plan.edit', date=day, slot=1, session='Long ride, my own', hours=3.0, apply=True)
        self.call('plan.settings', weekly_hours={'max': 9}, apply=True)
        self.call('plan.skip', date=day, slot=1, apply=True)
        self.assertEqual([g['long'] for g in files.read_json(os.path.join(self.old, 'plan.json'))['skipped']], [True])
        week = next(r['week'] for r in self.rows(self.old) if r['date'] >= day)
        self.call('plan.rebuild', apply=True)
        self.assertEqual([r['session'] for r in self.rows(self.old) if r['week'] == week and '_long' in r['template']], [])

    def test_a_session_after_the_test_is_not_a_test(self):
        r = next(r for r in self.rows(self.old) if r['date'] > '2026-12-15' and r['sport'] == 'bike' and r['key'] == '0')
        was = self.call('plan.tests')['tests']
        self.call('plan.edit', date=r['date'], slot=int(r['slot']), session='Z2 45 min straight after the FTP test', apply=True)
        self.assertEqual(self.call('plan.tests')['tests'], was)

    def test_ctrl_c_leaves_the_plans_as_they_were(self):
        before = self.tree()
        at_schedule, at_build = mock.patch.object(build, 'schedule', side_effect=KeyboardInterrupt), \
            mock.patch.object(build, 'build', side_effect=KeyboardInterrupt)
        with at_schedule, self.assertRaises(KeyboardInterrupt):
            self.call('plan.add', date='2026-12-20', sport='run', session='Run', hours=0.6, apply=True)
        self.assertEqual(self.tree(), before)
        with at_schedule, self.assertRaises(KeyboardInterrupt):
            self.call('plan.end', on='2027-01-10', apply=True)
        self.assertEqual(self.tree(), before)
        with at_build, self.assertRaises(KeyboardInterrupt):
            op_plan.new(self.p, hours_max=8, start=date(2026, 11, 30), replace=True, name='New', apply=True, today=TODAY)
        self.assertEqual(self.tree(), before)
        self.call('plan.add', date='2026-12-20', sport='run', session='Run', hours=0.6, apply=True)
        with_run = self.tree()
        with at_schedule, self.assertRaises(KeyboardInterrupt):
            self.call('plan.undo', apply=True)
        self.assertEqual(self.tree(), with_run)


class Folders(Base):
    def test_archive_and_back(self):
        before = self.tree()
        r = self.call('plan.archive', plan='old')
        self.assertFalse(r['applied'])
        self.assertIn('have no plan afterwards', ' '.join(r['warnings']))
        self.assertEqual(self.tree(), before)   # a preview moves nothing
        self.call('plan.archive', plan='2026_11_30 Old', apply=True)
        self.assertEqual((plan_folders.dated(self.p), [x['status'] for x in plans.listing(self.p, TODAY)]), ([], ['archived']))
        self.assertIn(os.path.join('plans', 'archive', '2026_11_30 Old', 'sessions.csv'), [n for _, n in backup.own_files(self.p)])
        self.assertEqual(plan_files.archived(self.p.plans), ['2026_11_30 Old'])
        with self.assertRaisesRegex(DataError, 'No plan is called'):
            self.call('plan.archive', plan='old')
        self.call('plan.restore', plan='old', apply=True)
        self.assertEqual(self.tree(), before)   # whole, byte for byte

    def test_restoring_never_puts_two_plans_on_a_day(self):
        self.call('plan.archive', plan='old', apply=True)
        self.plan('2026_12_28 New', '2026-12-28')
        with self.assertRaisesRegex(DataError, 'one plan holds each day'):
            self.call('plan.restore', plan='old', apply=True)
        self.assertEqual(len(plan_folders.archived(self.p)), 1)

    def test_only_an_archived_plan_can_be_deleted(self):
        with self.assertRaisesRegex(DataError, 'No archived plan'):
            self.call('plan.delete', plan='old', apply=True)
        self.call('plan.archive', plan='old', apply=True)
        write_text(os.path.join(self.p.plans, 'archive', '2026_11_30 Old', 'my notes.md'), 'x')
        r = self.call('plan.delete', plan='old')
        self.assertIn('my notes.md', ' '.join(r['warnings']))
        self.assertEqual(len(plan_folders.archived(self.p)), 1)
        self.call('plan.delete', plan='old', apply=True)
        self.assertEqual(plans.listing(self.p, TODAY), [])

    def test_a_name_must_mean_one_plan_and_stays_in_the_plans_folder(self):
        for name in ('', '..', '../../etc', 'nothing'):
            with self.assertRaises(DataError):
                self.call('plan.archive', plan=name, apply=True)
        self.call('plan.archive', plan='old', apply=True)
        self.plan('2026_11_30 Old', '2026-11-30')
        r = self.call('plan.archive', plan='old', apply=True)   # the name is taken there: kept beside it
        self.assertTrue(r['written'][0].endswith('2026_11_30 Old (2)'))
        with self.assertRaisesRegex(DataError, '2 plans match'):
            self.call('plan.restore', plan='ol')

    def test_a_run_an_archived_plan_names_is_not_pruned(self):
        pj = os.path.join(self.old, 'plan.json')
        files.write_json(pj, dict(files.read_json(pj), analysis_run='run x'))
        self.call('plan.archive', plan='old', apply=True)
        self.assertIn('run x', runs._pinned_by_plans(self.p))

    def test_from_the_terminal(self):
        def run(*a):
            out = io.StringIO()
            with contextlib.redirect_stdout(out), mock.patch.dict(os.environ, {'TRAININGLOAD_ROOT': self.p.root}):
                tl.main(['plan', *a, '--no-open', '--json'], host=FakeHost())
            return json.loads(out.getvalue())
        self.assertEqual([x['folder'] for x in run('list')['plans']], ['2026_11_30 Old'])
        self.assertFalse(run('archive', 'old')['applied'])
        self.assertTrue(run('archive', 'old', '--apply')['applied'])
        self.assertEqual(run('list')['plans'][0]['status'], 'archived')


class Replacing(Base):
    NEW = dict(goal='event', hours_max=9, name='New')

    def test_a_plan_in_the_way_is_archived_only_when_asked(self):
        with self.assertRaisesRegex(DataError, '--replace archives it'):
            self.call('plan.new', start='2026-11-30', **self.NEW)
        before = self.tree()
        r = self.call('plan.new', start='2026-11-30', replace=True, **self.NEW)
        self.assertEqual((r['archives'], self.tree()), (['2026_11_30 Old'], before))
        r = self.call('plan.new', start='2026-11-30', replace=True, apply=True, **self.NEW)
        self.assertEqual([(x['folder'], x['status']) for x in plans.listing(self.p, TODAY)],
                         [('2026_11_30 New', 'current'), ('2026_11_30 Old', 'archived')])

    def test_a_failed_build_puts_the_replaced_plan_back(self):
        before = self.tree()
        with mock.patch.object(build, 'build', side_effect=DataError('no')), self.assertRaises(DataError):
            self.call('plan.new', start='2026-11-30', replace=True, apply=True, **self.NEW)
        self.assertEqual(self.tree(), before)

    def test_your_own_sessions_and_weeks_stay_when_asked(self):
        op_plan.add(self.p, date(2026, 12, 29), 'run', 'Parkrun', 0.5, apply=True, today=TODAY)
        op_plan.set_week(self.p, {date(2027, 1, 18): dict(hours=4)}, apply=True, today=TODAY)
        r = self.call('plan.new', start='2026-12-14', **self.NEW)
        self.assertEqual(r['own'], dict(sessions=1, kept=False))
        self.assertIn("won't be in this one", ' '.join(r['warnings']))
        self.assertNotIn('Parkrun', [s['session'] for s in self.call('plan.new', start='2026-12-14', full=True, **self.NEW)['sessions']])
        r = self.call('plan.new', start='2026-12-14', keep_mine=True, full=True, apply=True, **self.NEW)
        self.assertEqual([(s['date'], s['session']) for s in r['sessions'] if s['yours']], [('2026-12-29', 'Parkrun')])
        self.assertEqual([x['pinned'] for x in self.rows(r['folder']) if x['session'] == 'Parkrun'], ['1'])
        week = next(w for w in r['weeks'] if w['start'] == '2027-01-18')
        self.assertEqual(week['set'], {'hours': 4})
        self.assertLess(week['hours'], 4.5)

    def test_the_review_compares_every_week_and_takes_weeks_set_in_it(self):
        base = self.call('plan.new', start='2026-12-14', full=True, **self.NEW)
        was = {}
        for s in self.rows(self.old):
            if s['date'] >= '2026-12-14' and s['template'] != 'race':
                mon = date.fromisoformat(s['date'])
                mon -= timedelta(days=mon.weekday())
                was[str(mon)] = was.get(str(mon), 0) + float(s['hours'])
        for w in base['weeks']:
            self.assertAlmostEqual(w['before']['hours'], was.get(w['start'], 0), delta=0.06)
        self.assertEqual(base['before']['plans'], ['2026_11_30 Old'])
        self.assertIsNotNone(base['before']['ctl_at_event'])
        self.assertGreater(len(base['sessions']), 50)
        self.assertEqual(len(self.call('plan.new', start='2026-12-14', **self.NEW)['sessions']), 14)
        r = self.call('plan.new', start='2026-12-14', weeks={'2027-02-03': {'hours': 3}}, **self.NEW)   # any day of it
        self.assertLess(next(w for w in r['weeks'] if w['start'] == '2027-02-01')['hours'], 3.5)
        for bad in ({'2027-02-01': {'hours': 99}}, {'2027-02-01': 3}, [1]):
            with self.assertRaises(DataError):
                self.call('plan.new', start='2026-12-14', weeks=bad, **self.NEW)
        with self.assertRaisesRegex(DataError, 'true or false'):
            self.call('plan.new', start='2026-12-14', replace='false', **self.NEW)

    def test_a_far_goal_is_said_first(self):
        q = dict(goal='ftp', end='2027-04-25', hours_max=9, start='2026-12-14', working={'ftp_w': 250})
        r = self.call('plan.new', goal_value='330', **q)
        self.assertEqual((r['goal_check']['level'], r['warnings'][0]), ('very ambitious', r['goal_check']['text']))
        r = self.call('plan.new', goal_value='255', **q)
        self.assertEqual(r['goal_check']['level'], 'likely')
        self.assertNotIn(r['goal_check']['text'], r['warnings'])
        self.assertIsNone(self.call('plan.new', start='2026-12-14', **self.NEW)['goal_check'])   # a race

    def test_a_goal_only_in_the_events_name_is_judged(self):
        def level(name, sport='bike', target=''):
            e = dict(name=name, start='2027-04-30', type='test', sport=sport, target=target)
            return (op_plan.goal_check(self.p, {'ftp_w': 250, 'run_threshold_pace': '4:30'}, e, TODAY) or {}).get('level')
        self.assertEqual(level('FTP test: spring (320 W)'), 'very ambitious')
        self.assertEqual(level('Threshold 4:28/km', 'run'), 'likely')
        self.assertEqual(level('FTP 320 W', target='255 W'), 'likely')   # the target wins
        for name in ('FTP test', 'From 250 W to 320 W', 'Week 12 Watts'):
            self.assertIsNone(level(name), name)


class Workouts(Base):
    def day(self, key='1'):
        return next(r for r in self.rows(self.old) if '2026-12-10' < r['date'] and r['key'] == key and r['sport'] == 'bike')

    def test_edit(self):
        s = self.day()
        r = self.call('plan.edit', date=s['date'], slot=s['slot'], workout=WORKOUT)
        after = r['changes'][0]['after']
        self.assertEqual((after['session'], after['hours'], after['key']), ('Threshold 4x8 min', 1.22, True))
        self.assertIn('4x(8m', r['changes'][0]['structure'])
        self.call('plan.edit', date=s['date'], slot=s['slot'], workout=WORKOUT, apply=True)
        self.assertEqual(queries.workouts(self.p, TODAY)['workouts'][s['date']][s['slot']], WORKOUT)
        op_plan.rebuild(self.p, apply=True, today=date(2026, 11, 27))   # kept by a rebuild, as any edit is
        self.assertEqual(queries.workouts(self.p, TODAY)['workouts'][s['date']][s['slot']], WORKOUT)

    def test_add_names_it_and_marks_it_hard_unless_told(self):
        for text, name, key in ((WORKOUT, 'Threshold 4x8 min', True), ('40m z2', 'Easy ride 40 min', False), ('10m z2, 6x(1m z5 / 2m z1)', 'VO2max 6x1 min', True),
                                ('2x(5x(30s 130% / 15s z1) / 5m z1)', 'Anaerobic 10x30 s', True)):
            a = self.call('plan.add', date='2026-12-20', sport='bike', workout=text)['changes'][0]['after']
            self.assertEqual((a['session'], a['key']), (name, key))
        a = self.call('plan.add', date='2026-12-20', sport='bike', workout=WORKOUT, key=False, session='Mine', planned_tss=50)['changes'][0]['after']
        self.assertEqual((a['session'], a['key'], a['planned_tss']), ('Mine', False, 50))

    def test_refusals(self):
        for q in (dict(workout=WORKOUT, hours=1), dict(workout=WORKOUT, exercises='back_squat'), dict(workout='8m hard'), {}):
            with self.assertRaises(DataError):
                self.call('plan.add', date='2026-12-20', sport='bike', **q)
        with self.assertRaisesRegex(DataError, 'takes exercises'):
            self.call('plan.add', date='2026-12-20', sport='other', workout=WORKOUT)


if __name__ == '__main__':
    unittest.main()
