"""What counts towards readiness: only recovery data that is recent."""
import unittest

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
