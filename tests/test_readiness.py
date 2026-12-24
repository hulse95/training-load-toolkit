"""What counts towards readiness: only recovery data that is recent."""
import unittest
from datetime import date, timedelta

from trainingload.analysis import compute
from trainingload.dashboard import plan_files
from trainingload.domain import readiness

RULES = {'hrv_7d_min_ms': 40, 'rhr_7d_max_bpm': 55, 'rhr_single_day_max_bpm': 60}


class StaleRecovery(unittest.TestCase):
    def assess(self, hrv_day, rhr):
        m = {'as_of': '2026-02-10', 'now': {'tsb': 0},
             'hrv_latest': {'date': hrv_day, 'weekly_avg': 30, 'baseline': [45, 60]},
             'rhr': {'last_7d_avg': 46, 'baseline_avg': 46}}
        return readiness.assess(m, {'readiness_rules': RULES, 'baseline_window': {'name': 'B'}}, rhr)

    def test_old_hrv_is_shown_but_does_not_count(self):
        sig, level, *_ = self.assess('2026-01-20', [['2026-02-10', 46]])
        self.assertEqual((level, sig[0]['level'], sig[0]['label']), ('good', 'neutral', 'Out of date'))
        self.assertEqual(self.assess('2026-02-09', [['2026-02-10', 46]])[1], 'warning')

    def test_one_high_resting_hr_days_ago_is_not_today(self):
        self.assertEqual(self.assess('2026-02-01', [['2026-02-05', 70]])[1], 'neutral')   # nothing recent at all
        self.assertEqual(self.assess('2026-02-01', [['2026-02-10', 70]])[1], 'serious')

    def test_hours_round_to_whole_minutes(self):
        self.assertEqual(readiness.hm(7.999), '8h 00m')


class AgainstRecentWeeks(unittest.TestCase):
    """HRV and resting HR are judged against recent weeks, not the best period of the year (ADR 0081)."""

    def assess(self, week, lately, best, hrv=52, band=(45, 60), rules=None):
        m = {'as_of': '2026-02-10', 'now': {'tsb': 0}, 'hrv_latest': {'date': '2026-02-10', 'weekly_avg': hrv, 'baseline': list(band)},
             'rhr': {'last_7d_avg': week, 'recent_avg': lately, 'baseline_avg': best}}
        return readiness.assess(m, {'readiness_rules': rules or RULES, 'baseline_window': {'name': 'Best'}}, [['2026-02-10', week]])

    def test_a_resting_hr_that_is_normal_lately_is_green_however_low_it_once_was(self):
        sig, level, *_ = self.assess(50, 49.5, 44)
        self.assertEqual(level, 'good')
        self.assertIn('+0.5 bpm vs your last 60 days (49.5); +6.0 vs Best (44.0)', sig[1]['detail'])
        self.assertEqual(self.assess(50, 46, 50)[1], 'warning')    # up on recent weeks
        self.assertEqual(self.assess(50, None, 44)[1], 'warning')  # too few readings: the window, as before
        self.assertEqual(self.assess(56, 55.5, 44)[1], 'serious')  # the athlete's own limit holds

    def test_hrv_is_judged_by_its_band_and_the_own_mark_only_said(self):
        rules = dict(RULES, hrv_7d_min_ms=55)
        sig, level, *_ = self.assess(46, 46, 46, rules=rules)
        self.assertEqual((level, sig[0]['label']), ('good', 'Within baseline'))
        self.assertIn('own mark of 55 ms', sig[0]['detail'])
        self.assertEqual(self.assess(46, 46, 46, hrv=44)[1], 'warning')
        self.assertEqual(self.assess(46, 46, 46, band=(None, None), rules=rules)[1], 'warning')   # no band yet

    def test_what_to_judge_this_week_by(self):
        day = date(2026, 2, 10)
        rhr = [(day - timedelta(days=n), 60 if n < 7 else 50 if n < 67 else 40) for n in range(100, -1, -1)]
        got = compute.rhr_metrics(rhr, day, day - timedelta(days=100), day - timedelta(days=80))
        self.assertEqual((got['last_7d_avg'], got['recent_avg'], got['baseline_avg']), (60, 50, 40))
        self.assertIsNone(compute.rhr_metrics(rhr[-27:], day, day, day)['recent_avg'])   # 20 readings
        self.assertEqual(compute.rhr_metrics(rhr[-28:], day, day, day)['recent_avg'], 50)


class Clash(unittest.TestCase):
    DAY = date(2026, 2, 10)

    def marked(self, level, events=(), day=0, **s):
        s = dict(dict(sport='bike', session='Threshold 3x10', hours=1.0, key=True, top='z4'), **s)
        plan_files.mark_clashes({str(self.DAY + timedelta(days=day)): [s]}, self.DAY, level, list(events))
        return (s.get('clash') or {}).get('about')

    def test_readiness_marks_what_adapt_would_change_today(self):
        self.assertEqual(self.marked('warning'), 'readiness')
        self.assertEqual(self.marked('warning', kind='test', session='FTP test'), 'test')
        self.assertEqual(self.marked('serious', key=False, top='z2'), 'readiness')
        for level, s in (('good', {}), ('neutral', {}), ('warning', dict(top='z3')), ('warning', dict(key=False)),
                         ('warning', dict(top=None, session='Sweet spot 3x12')), ('serious', dict(top='z1')),
                         ('serious', dict(kind='race')), ('serious', dict(did=dict(uid='x'))), ('serious', dict(day=1))):
            self.assertIsNone(self.marked(level, **s), (level, s))
        self.assertEqual(self.marked('warning', top=None, session='Club ride'), 'readiness')   # doesn't say how hard

    def test_an_event_marks_the_sessions_it_rules_out(self):
        def ev(limits='', **e):
            return [dict(dict(name='Trip', start='2026-02-11', end='2026-02-20', type='holiday', limits=limits), **e)]
        for limits, s, want in (('only:run', {}, 'event'), ('only:run', dict(sport='run'), None), ('only:run', dict(sport='other'), None),
                                ('no:bike', {}, 'event'), ('max_h:0.5', {}, 'event'), ('max_h:1', {}, None),
                                ('cap:z2', {}, 'event'), ('cap:z4', {}, None), ('no:bike', dict(day=0), None),
                                ('no:bike', dict(day=9), 'event'), ('no:bike', dict(kind='race'), None)):
            self.assertEqual(self.marked('good', ev(limits), **dict(dict(day=2), **s)), want, (limits, s))
        self.assertEqual(self.marked('good', ev(type='illness'), day=2), 'event')
        self.assertIsNone(self.marked('good', ev('no:bike', end='2026-04-01'), day=14))   # further than Adapt reaches
