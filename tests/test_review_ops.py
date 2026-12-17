"""Regression tests for the review of the operations layer (trainingload/ops)."""
import os, unittest
from datetime import date, timedelta
from unittest import mock

from tests import test_activity_corrections, test_ops
from tests.test_ops import write_text
from trainingload.ops import activities as op_act, commands, events as op_events, pending, queries
from trainingload.plan import build
from trainingload.athlete import activity_corrections as fixes, events as events_mod
from trainingload.platform import changelog, files
from trainingload.platform.errors import DataError, ToolkitError

TODAY = date(2026, 12, 10)   # a Thursday


class Base(unittest.TestCase):
    """The generated plan and events of tests/test_ops.py."""
    def setUp(self):
        test_ops.Plan.setUp(self)

    def tearDown(self):
        test_ops.Plan.tearDown(self)

    first = test_ops.Plan.first

    def call(self, op, **q):
        return commands.call(self.t.paths, op, q, TODAY)

    def hand_written(self, rows, cols='week,phase,day,session,hours,planned_tss'):
        folder = os.path.join(self.t.paths.plans, '2026_12_07 plan')
        os.makedirs(folder)
        files.write_json(os.path.join(folder, 'plan.json'), {'start': '2026-12-07', 'sport': 'bike'})
        write_text(os.path.join(folder, 'sessions.csv'), '\n'.join([cols, *rows]) + '\n')
        build.build(self.t.paths, folder)
        return folder


class Events(Base):
    def test_removing_an_event_is_all_or_nothing(self):
        p = self.t.paths
        e = events_mod.read(p)[0][0]
        write_text(p.event_links_file, f"event_id,uid\n{e['id']},garmin:1\n,bad row\n")
        for apply in (False, True):
            with self.assertRaises(DataError):
                op_events.remove(p, e['id'], apply=apply)
        self.assertIsNotNone(events_mod.find(events_mod.read(p)[0], e['id']))

    def test_a_plan_with_a_goal_in_words_does_not_stop_it(self):
        files.write_json(os.path.join(self.folder, 'plan.json'), {'start': '2026-11-30', 'goal': 'sub 3'})
        self.assertIn('Remove', self.call('events.remove', id=events_mod.read(self.t.paths)[0][0]['id'])['summary'])


class Waiting(Base):
    def setUp(self):
        super().setUp()
        self.store = pending.Pending(self.t.paths)

    def test_a_change_that_fails_keeps_waiting(self):
        cid = self.store.propose('events.add', dict(name='Camp', start='2027-01-04', type='camp'), TODAY)['change_id']
        with mock.patch.object(events_mod, 'add', side_effect=DataError('busy', code='busy')), self.assertRaises(DataError):
            self.store.apply(cid, TODAY)
        self.assertEqual([x['id'] for x in self.store.list()], [cid])
        self.assertTrue(self.store.apply(cid, TODAY)['applied'])
        self.assertEqual(self.store.list(), [])

    def test_a_day_in_words_stays_that_day(self):
        s = self.first('0')
        day = date.fromisoformat(s['date'])
        r = self.store.propose('plan.skip', dict(date=f'{day:%a}'), TODAY)
        self.assertTrue(self.store.apply(r['change_id'], TODAY + timedelta(days=1))['applied'])
        self.assertFalse([x for x in self.rows() if x['date'] == s['date']])
        got = commands.settled('activities.correct', dict(activity='yesterday#2'), TODAY)
        self.assertEqual(got['activity'], '2026-12-09#2')
        self.assertEqual(commands.settled('activities.correct', dict(activity='garmin:5'), TODAY)['activity'], 'garmin:5')
        self.assertEqual(commands.settled('thresholds.set', dict(ftp_w=250), TODAY)['from'], '2026-12-10')

    def test_a_new_plan_can_be_approved_the_next_day(self):
        cid = self.store.propose('plan.new', dict(hours_max=8), TODAY)['change_id']
        self.assertTrue(self.store.apply(cid, TODAY + timedelta(days=1))['applied'])


class Plan(Base):
    def test_key_is_saved_in_a_plan_without_the_column(self):
        self.hand_written(['1,Base,Sat,Easy ride,2,80', '2,Base,Tue,Hard,1,90', '2,Base,Sat,Long ride,3,120'])
        self.call('plan.edit', date='2026-12-12', key=True, apply=True)
        keys = {s['session']: s['key'] for s in queries.plan(self.t.paths, TODAY, TODAY + timedelta(days=13), today=TODAY)['sessions']}
        self.assertEqual(keys, {'Easy ride': True, 'Hard': True, 'Long ride': False})

    def test_an_edited_session_loses_the_workout_it_had(self):
        s = next(r for r in self.rows() if r['date'] > '2026-12-10' and r['key'] == '1' and r['structure'])
        q = dict(date=s['date'], slot=s['slot'], apply=True)
        now = lambda: next(r for r in self.rows() if (r['date'], r['slot']) == (s['date'], s['slot']))
        self.call('plan.edit', planned_tss=70, **q)
        self.assertEqual(now()['structure'], s['structure'])   # the same workout
        r = self.call('plan.edit', session='Easy spin', hours=0.5, planned_tss=15, key=False, **q)
        self.assertTrue(any('taken out' in w for w in r['warnings']))
        self.assertEqual((now()['structure'], now()['steps'], now()['template']), ('', '', ''))

    def test_exercises_with_a_name_and_time(self):
        s = self.first('0')
        r = self.call('plan.edit', date=s['date'], exercises=['back_squat'], session='Gym', hours=1, planned_tss=40)
        after = r['changes'][0]['after']
        self.assertEqual((after['session'], after['hours'], after['planned_tss'], after['sport']), ('Gym', 1, 40, 'other'))

    def test_warnings_for_caps_illness_and_days_off(self):
        write_text(self.t.paths.events_file, 'name,start,end,type,limits\nCold,2026-12-14,2026-12-14,illness,cap:z1\n'
                                             'Flu,2026-12-15,2026-12-15,illness,\nBack,2026-12-16,2026-12-16,injury,no:strength\n')
        write_text(os.path.join(self.folder, 'availability.csv'), 'day_or_date,max_h,sport\nSun,0,\nFri,1,run\n')
        add = lambda day, **kw: ' '.join(self.call('plan.add', **{**dict(date=day, sport='bike', session='VO2', hours=2, planned_tss=95), **kw})['warnings'])
        self.assertIn('nothing above Z1', add('2026-12-14', key=True))
        self.assertIn('(illness)', add('2026-12-15'))
        self.assertIn('day off in your availability', add('2026-12-13'))
        self.assertIn('run only', add('2026-12-18'))
        self.assertIn('availability has 1 h', add('2026-12-18'))

    def test_a_setting_that_changes_no_session_yet_is_kept_and_undone(self):
        self.call('plan.settings', run_minimum=True, apply=True)   # the first rebuild may move sessions
        meta = lambda: files.read_json(os.path.join(self.folder, 'plan.json'))
        preview = self.call('plan.settings', max_key_sessions=3)
        self.assertEqual(preview['changes'], [dict(what='settings', before={'max_key_sessions': None}, after={'max_key_sessions': 3})])
        self.assertTrue(self.call('plan.settings', max_key_sessions=3, apply=True)['applied'])
        self.assertEqual(meta()['max_key_sessions'], 3)
        self.assertFalse(self.call('plan.settings', max_key_sessions=3)['changes'])
        self.assertTrue(self.call('plan.undo', apply=True)['applied'])
        self.assertNotIn('max_key_sessions', meta())

    def test_availability_keeps_notes(self):
        path = os.path.join(self.folder, 'availability.csv')
        write_text(path, 'day_or_date,max_h,sport,slots,indoor,notes\nMon,0,,,yes,club night\n')
        self.call('plan.availability', days={'Mon': {'max_h': 1}}, apply=True)
        self.assertEqual([(r['max_h'], r['indoor'], r['notes']) for r in files.read_csv(path)], [('1', 'yes', 'club night')])

    def test_a_new_plan_passes_over_a_withdrawn_race(self):
        write_text(self.t.paths.events_file, 'name,start,type,priority,sport,discipline,status\n'
                                             'Gone,2027-03-06,race,A,bike,gran_fondo,dns\nReal,2027-04-17,race,A,bike,gran_fondo,\n')
        self.assertEqual(self.call('plan.new', hours_max=8)['event']['name'], 'Real')

    def test_odd_values_get_a_message(self):
        for op, q in (('plan.availability', dict(days={'Mon': {'max_h': None}})), ('plan.settings', dict(weekly_hours=8)),
                      ('plan.settings', dict(approach=['x'])), ('strength.set', dict(maxes={'back_squat': 'nan'})),
                      ('strength.set', dict(maxes={'back_squat': 'inf'}))):
            with self.subTest(op=op, q=q), self.assertRaises(ToolkitError):
                self.call(op, **q)

    def test_the_plan_from_or_to_one_date(self):
        ask = lambda *a: {k: v for k, v in queries.plan(self.t.paths, *a, today=TODAY).items() if k in ('start', 'end')}
        self.assertEqual(ask(date(2027, 1, 11)), dict(start='2027-01-11', end='2027-01-24'))
        self.assertEqual(ask(None, date(2026, 12, 5)), dict(start='2026-11-22', end='2026-12-05'))
        self.assertEqual(ask(), dict(start='2026-12-07', end='2026-12-20'))


class Corrections(unittest.TestCase):
    def setUp(self):
        test_activity_corrections.Operations.setUp(self)

    def tearDown(self):
        test_activity_corrections.Operations.tearDown(self)

    def test_a_note_alone_is_refused_unless_there_is_a_correction(self):
        p = self.t.paths
        with self.assertRaises(DataError):
            op_act.correct(p, 'garmin:51', {}, note='hi', apply=True)
        op_act.correct(p, 'garmin:51', {'sport': 'strength'}, apply=True)
        op_act.correct(p, 'garmin:51', {}, note='hi', apply=True)
        self.assertEqual(fixes.read(p)[0][0]['note'], 'hi')

    def test_one_field_taken_back(self):
        p = self.t.paths
        op_act.correct(p, 'garmin:51', {'sport': 'strength', 'name': 'Gym'}, apply=True)
        op_act.uncorrect(p, 'garmin:51', ['name'], apply=True)
        self.assertTrue(changelog.read(p)[-1]['summary'].startswith('Took back part of the correction to 2026-01-14'))
        write_text(p.activity_corrections_file, 'uid,sport,name\ngarmin:999,run,Gone\n')   # no longer in the data
        op_act.uncorrect(p, 'garmin:999', ['name'], apply=True)
        self.assertEqual([(c['uid'], c['sport'], c['name']) for c in fixes.read(p)[0]], [('garmin:999', 'run', None)])
        op_act.uncorrect(p, 'garmin:999', apply=True)
        self.assertEqual(fixes.read(p)[0], [])

    def test_a_file_with_problems_is_reported_at_the_preview(self):
        write_text(self.t.paths.activity_corrections_file, 'uid,sport\nbad,run\n')
        with self.assertRaises(ToolkitError):
            op_act.correct(self.t.paths, 'garmin:51', {'sport': 'run'})


if __name__ == '__main__':
    unittest.main()
