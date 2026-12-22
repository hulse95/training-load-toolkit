"""Actions (ADR 0053): which threshold tests and weigh-ins are due, when, and on which day; and the tests put into a
plan."""
import os, unittest
from datetime import date, timedelta

from tests.helpers import CONFIG, TempRoot, activity, bundle
from trainingload.analysis import compute
from trainingload.athlete import config, events
from trainingload.domain import actions as A
from trainingload.ingestion import service
from trainingload.platform import files
from trainingload.store import master

D = date
MON = D(2027, 1, 4)


def weeks(phases, recovery=()):
    """Weekly plan rows from MON: phases is a list of phase names, recovery the 1-based recovery week numbers."""
    return [dict(start=MON + timedelta(days=7 * i), phase=p, recovery=i + 1 in recovery) for i, p in enumerate(phases)]


def rides(days, key=False):
    return {d: [dict(sport='bike', session='Endurance ride 1 h', key=key)] for d in days}


class Due(unittest.TestCase):
    def test_ftp_is_due_six_weeks_on_in_build_and_eight_in_base_or_without_a_plan(self):
        build = A.Calendar(weeks(['Build'] * 12))
        self.assertEqual(A.due_after('ftp_w', MON, build), MON + timedelta(days=42))
        self.assertEqual(A.due_after('ftp_w', MON, A.Calendar(weeks(['Base'] * 12))), MON + timedelta(days=56))
        self.assertEqual(A.due_after('ftp_w', MON, A.Calendar()), MON + timedelta(days=56))
        self.assertEqual(A.due_after('lthr', MON, build), MON + timedelta(days=84))

    def test_a_break_from_the_sport_makes_it_due_a_week_after_the_return_but_not_lthr(self):
        trip = A.Calendar(spans=[(D(2027, 1, 10), D(2027, 1, 24), {'bike'}, 'trip')])
        self.assertEqual(A.due_after('ftp_w', MON, trip), D(2027, 2, 1))   # back on the 25th, a week later
        self.assertEqual(A.due_after('lthr', MON, trip), MON + timedelta(days=84))
        short = A.Calendar(spans=[(D(2027, 1, 10), D(2027, 1, 16), {'bike'}, 'trip')])   # a week: no break
        self.assertEqual(A.due_after('ftp_w', MON, short), MON + timedelta(days=56))
        # a past stretch without rides (metrics sport_gaps) counts as well
        self.assertEqual(A.due_after('ftp_w', MON, A.Calendar(), [('2027-01-05', '2027-01-20')]), D(2027, 1, 28))

    def test_the_test_goes_to_the_end_of_a_recovery_week_with_an_easy_ride(self):
        cal = A.Calendar(weeks(['Build'] * 8, recovery=(4, 8)), rides([D(2027, 1, 30), D(2027, 1, 31)]))
        due = D(2027, 1, 27)   # recovery week 4 is 25-31 Jan
        self.assertEqual(A.suggest('bike', due, cal, MON), D(2027, 1, 30))   # its last days with a ride: the nearest
        cal = A.Calendar(weeks(['Build'] * 8, recovery=(4, 8)), rides([D(2027, 1, 29)]))
        self.assertEqual(A.suggest('bike', due, cal, MON), D(2027, 1, 29))

    def test_never_in_a_taper_before_an_a_race_or_where_the_sport_is_ruled_out(self):
        taper = A.Calendar(weeks(['Specific', 'Taper']))
        self.assertTrue(taper.blocked(MON + timedelta(days=8), 'bike'))
        race = A.Calendar(races=[(D(2027, 1, 14), 'A', 'race')])
        self.assertTrue(race.blocked(D(2027, 1, 6), 'bike'))
        self.assertFalse(race.blocked(D(2027, 1, 3), 'bike'))   # 11 days before
        self.assertFalse(A.Calendar(races=[(D(2027, 1, 14), 'C', 'race')]).blocked(D(2027, 1, 6), 'bike'))
        ill = A.Calendar(spans=[(MON, MON + timedelta(days=3), '*', 'flu')])
        self.assertEqual(A.suggest('bike', MON, ill, MON), MON + timedelta(days=4))


class Actions(unittest.TestCase):
    def test_never_measured_is_due_today_and_a_test_planned_near_the_due_day_covers_it(self):
        out = A.tests(MON, {}, {}, {'bike'}, A.Calendar())
        self.assertEqual([(a['id'], a['status'], a['due']) for a in out],
                         [('test:ftp_w', 'due', str(MON)), ('test:lthr', 'due', str(MON))])
        measured = {'ftp_w': dict(date='2026-11-20', how='set by you', value=254)}
        cal = A.Calendar(tests=[(D(2027, 1, 11), 'bike', 'FTP ramp test')])
        ftp = next(a for a in A.tests(MON, measured, {}, {'bike'}, cal) if a['field'] == 'ftp_w')
        self.assertEqual((ftp['status'], ftp['day'], ftp['planned']), ('planned', '2027-01-11', 'FTP ramp test'))
        far = A.Calendar(tests=[(D(2027, 3, 1), 'bike', 'FTP test')])   # six weeks after the due day: doesn't cover it
        self.assertEqual(next(a for a in A.tests(MON, measured, {}, {'bike'}, far) if a['field'] == 'ftp_w')['status'], 'soon')
        self.assertEqual(A.status(MON - timedelta(days=15), MON, False), 'overdue')
        self.assertEqual(A.status(MON - timedelta(days=3), MON, False), 'due')
        self.assertEqual(A.status(MON + timedelta(days=10), MON, False), 'soon')
        self.assertEqual(A.status(MON + timedelta(days=30), MON, False), 'ok')

    def test_the_thresholds_in_play_follow_the_sports_and_the_goal(self):
        self.assertEqual(A.fields_for({'bike'}, {}, None), ['ftp_w', 'lthr'])
        self.assertEqual(A.fields_for({'run'}, {}, None), ['lthr', 'run_threshold_pace'])
        self.assertEqual(A.fields_for({'run'}, {'run_ftp_w': 390, 'run_lthr': 176}, None), ['lthr', 'run_ftp_w', 'run_lthr'])
        self.assertEqual(A.fields_for({'run'}, {}, {'ftp_w': 320}), ['ftp_w', 'lthr', 'run_threshold_pace'])
        self.assertEqual(A.fields_for({'swim'}, {}, None), ['lthr', 'swim_css'])
        self.assertEqual(A.fields_for(set(), {}, None), [])

    def test_the_protocol_says_how_and_the_goal_test_is_listed(self):
        out = A.tests(MON, {}, {}, {'bike'}, A.Calendar(), {'ftp_w': 320}, protocol={'bike': 'ramp'},
                      goal_test=('2027-04-30', 'bike', 'FTP test: April goal'))
        ftp = next(a for a in out if a['id'] == 'test:ftp_w')
        self.assertIn('75% of your best minute', ftp['how'])
        self.assertTrue(ftp['goal'])
        self.assertEqual(next(a for a in out if a['id'] == 'goal_test')['status'], 'planned')

    def test_a_weigh_in_only_with_a_weight_goal(self):
        w = dict(latest=['2027-01-01', 76.0], last_7d_avg=None, last_28d_avg=75.8, prev_28d_avg=76.4, weigh_ins_7d=0)
        self.assertIsNone(A.weigh_in(MON, {'ctl': 80}, w))
        a = A.weigh_in(D(2027, 1, 9), {'weight_kg': 72}, w)
        self.assertEqual((a['status'], a['due']), ('due', '2027-01-08'))
        self.assertIn('75.8 kg, 3.8 kg above it, -0.6 kg on the 4 weeks before', a['why'])
        self.assertEqual(A.weigh_in(D(2027, 1, 3), {'weight_kg': 72}, w)['status'], 'ok')
        self.assertEqual(A.weigh_in(MON, {'weight_kg': 72}, None)['status'], 'due')   # never weighed


class Chain(unittest.TestCase):
    def test_tests_follow_one_another_to_the_goal_and_extra_ones_are_found(self):
        cal = A.Calendar(weeks(['Base', 'Base'] + ['Build'] * 8 + ['Specific'] * 6 + ['Taper'], recovery=(4, 8, 12)),
                         rides([MON + timedelta(days=i) for i in range(119) if i % 7 in (1, 5)]),
                         spans=[(D(2026, 12, 22), D(2027, 1, 4), {'bike', 'swim'}, 'trip')],
                         tests=[(D(2027, 1, 11), 'bike', 'FTP ramp test'), (D(2027, 1, 19), 'bike', 'FTP test'),
                                (D(2027, 4, 30), 'bike', 'TEST: goal')])
        days = A.chain('ftp_w', D(2026, 12, 19), cal, D(2026, 12, 19), D(2027, 5, 2), (), D(2027, 4, 30))
        # the planned 11 Jan test after the break; then recovery weeks 8 and 12; then the goal
        self.assertEqual([(str(d), planned) for _, d, planned in days],
                         [('2027-01-11', True), ('2027-02-27', False), ('2027-03-27', False), ('2027-04-30', True)])
        self.assertEqual(A.surplus('bike', [d for _, d, _ in days], cal, D(2026, 12, 19), D(2027, 4, 30)),
                         [(D(2027, 1, 19), 'FTP test')])

    def test_the_last_test_before_the_goal_is_left_out_when_it_would_be_too_close(self):
        cal = A.Calendar(weeks(['Build'] * 10))
        days = A.chain('ftp_w', MON, cal, MON, MON + timedelta(days=70), (), MON + timedelta(days=50))
        self.assertEqual(days, [])   # due on day 42, eight days before the goal test


class Measured(unittest.TestCase):
    def test_when_each_threshold_was_last_measured_and_how(self):
        acts = [activity('garmin:1', '2026-01-05 07:00:00', hours=1, np_w=200, avg_hr=140),
                activity('garmin:2', '2026-02-10 07:00:00', hours=0.75, np_w=250, avg_hr=160, mean_max_power={'1200': 270})]
        th = {'lthr': 165, 'resting_hr': 45, 'history': [{'from': '2026-01-01', 'ftp_w': 250}]}
        m, _ = master.merge(master.Master(), bundle(acts, thresholds={'lthr': 168}), 'e1', '2026-01-03T08:00:00Z')
        cal = events.check([dict(name='FTP test', start='2026-02-10', type='test', sport='bike')])[0]
        cfg = config.with_calendar({**config.DEFAULTS, **dict(CONFIG, thresholds=th)}, cal, ())
        res = compute.analyse(m, cfg, date(2026, 2, 28))
        got = res.metrics['measured']
        self.assertEqual((got['ftp_w']['date'], got['ftp_w']['how']), ('2026-02-10', 'a test'))   # after the value set
        self.assertEqual((got['lthr']['date'], got['lthr']['how']), ('2026-02-01', 'from garmin'))   # when it was pulled
        self.assertEqual(res.metrics['sport_gaps'], {'bike': [['2026-01-06', '2026-02-09'], ['2026-02-11', '2026-02-28']]})

    def test_a_value_set_again_was_measured_when_last_set(self):
        hist = [{'from': '2026-01-01', 'ftp_w': 250}, {'from': '2026-02-01', 'ftp_w': 250}]
        with TempRoot(dict(CONFIG, thresholds={'lthr': 165, 'resting_hr': 45, 'history': hist})) as t:
            service.ingest(t.paths, t.write('a.json', bundle([activity(np_w=200, avg_hr=140)])))
            res = compute.analyse(master.load(t.paths), config.load(t.paths), date(2026, 2, 28))
        self.assertEqual(res.metrics['measured']['ftp_w'], dict(date='2026-02-01', how='set by you', value=250))


class PlanTests(unittest.TestCase):
    """tl plan tests on the golden plan: a test is put in, the plan written only with apply."""
    def test_a_test_due_is_put_into_the_plan(self):
        from tests.test_dashboard_in_chrome import Folder
        from tests import test_golden as golden
        from trainingload.ops import plan as op_plan
        with Folder() as f:
            today = golden.AS_OF
            r = op_plan.tests(f.paths, today=today)
            self.assertFalse(r['applied'])
            made = [c for c in r['changes'] if c['after'] and 'test' in c['after']['session'].lower()]
            self.assertTrue(made, r)
            self.assertTrue(all(c['after']['key'] and c['after']['date'] >= str(today) for c in made))
            before = files.read_text(os.path.join(f.plan, 'sessions.csv'))
            done = op_plan.tests(f.paths, today=today, apply=True)
            self.assertTrue(done['applied'])
            self.assertNotEqual(files.read_text(os.path.join(f.plan, 'sessions.csv')), before)
            self.assertEqual(op_plan.tests(f.paths, today=today)['changes'], [])   # nothing left to do



class Names(unittest.TestCase):
    def test_a_test_is_named_one_not_only_mentioned(self):
        for name in ('FTP test: 20 min all-out after warm-up', 'TEST: April goal', 'Zwift - FTP Ramp Test',
                     'After work: FTP test', 'FTP ramp test (record it as a test in events.csv)'):
            self.assertTrue(A.names_test(name), name)
        for name in ('Z2 45 min straight after the FTP test', 'Easy spin, day before the test', 'Openers for the FTP test',
                     'Latest route', '', None):
            self.assertFalse(A.names_test(name), name)


if __name__ == '__main__':
    unittest.main()
