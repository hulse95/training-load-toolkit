"""A run's load from its pace, second by second (domain/graded.py, ADR 0091)."""
import unittest
from datetime import date

from tests.helpers import CONFIG, activity, bundle
from trainingload.analysis import compute
from trainingload.domain import graded, load
from trainingload.store import master


def channels(speed, alt=None):
    return dict(time_s=list(range(len(speed))), speed_mps=speed, **({'altitude_m': alt} if alt else {}))


class Measure(unittest.TestCase):
    def test_a_steady_level_run_is_its_own_speed(self):
        m = graded.measure(channels([3.0] * 1200, [10.0] * 1200))
        self.assertEqual((m['s'], m['avg'], m['level'], m['mps']), (1200, 3.0, 3.0, 3.0))

    def test_fast_blocks_count_for_more_than_the_average(self):
        m = graded.measure(channels(([2.5] * 300 + [4.0] * 300) * 3))
        self.assertAlmostEqual(m['avg'], 3.25)
        self.assertGreater(m['level'], 3.4)

    def test_uphill_counts_as_faster_and_downhill_as_slower(self):
        up = graded.measure(channels([3.0] * 1200, [0.06 * i for i in range(1200)]))      # 2%
        down = graded.measure(channels([3.0] * 1200, [100 - 0.06 * i for i in range(1200)]))
        self.assertGreater(up['mps'], 3.2)
        self.assertLess(down['mps'], 2.8)

    def test_hills_a_flat_run_cannot_have_are_not_believed(self):
        phantom = graded.measure(channels([3.0] * 1200, [20.0 * (i // 60 % 2) for i in range(1200)]))
        self.assertGreater(phantom['mps'], graded.HILLS_MOST * phantom['level'])
        self.assertEqual(graded.speed_of(phantom), 3.0)

    def test_standing_is_left_out_and_no_speed_is_nothing(self):
        m = graded.measure(channels([4.0] * 300 + [0.0] * 200 + [4.0] * 300))
        self.assertEqual((m['s'], m['avg']), (600, 4.0))
        self.assertIsNone(graded.measure(dict(time_s=[0, 1], hr_bpm=[100, 100])))
        self.assertIsNone(graded.measure(channels([3.0] * 10)))


class Scoring(unittest.TestCase):
    TH = dict(run_threshold_pace=250, run_ftp_w=300, lthr=170, resting_hr=50)   # 4 m/s
    M = dict(s=3600, avg=3.2, level=3.2, mps=3.2)

    def run_(self, **kw):
        return dict(activity(sport='run', hours=1), distance_m=11520, elev_gain_m=30, np_w=295, **kw)

    def test_a_watchs_power_gives_way_to_pace(self):
        s = load.tss_for(self.run_(), 'run', self.TH, graded=self.M)
        self.assertEqual((s.method, s.uses, round(s.if_, 3), round(s.tss)), ('pace', ('run_threshold_pace',), 0.8, 64))

    def test_power_still_counts_from_a_meter_on_hills_and_without_samples_or_a_threshold_pace(self):
        for a, th, m in ((self.run_(power_meter='Pod'), self.TH, self.M), (dict(self.run_(), elev_gain_m=400), self.TH, self.M),
                         (dict(self.run_(), sport='trail_run'), self.TH, self.M), (self.run_(), self.TH, None),
                         (self.run_(), dict(self.TH, run_threshold_pace=None), self.M)):
            self.assertEqual(load.tss_for(a, 'run', th, graded=m).method, 'np')

    def test_rests_a_watch_counts_as_moving_are_not_scored(self):
        fast = dict(self.M, avg=4.0, level=4.0, mps=4.0, s=2880)      # the 11.52 km took 48 of the 60 minutes
        self.assertEqual(round(load.tss_for(self.run_(), 'run', self.TH, graded=fast).tss), 80)

    def test_the_athletes_own_word_comes_first(self):
        self.assertEqual(load.tss_for(self.run_(rpe=6), 'run', self.TH, graded=self.M).method, 'rpe')

    def test_the_analysis_uses_a_recording_that_covers_the_run(self):
        cfg = dict(CONFIG, thresholds={'lthr': 170, 'resting_hr': 50, 'ftp_override_w': None,
                                       'history': [{'from': '2026-01-01', 'run_ftp_w': 300, 'run_threshold_pace': '4:10'}]})
        a = dict(self.run_(), uid='garmin:1', start_local='2026-01-05 09:00:00', intensity_factor=0.98)
        m, _ = master.merge(master.Master(), bundle([a]), 'e1', '2026-02-01T08:00:00Z')
        for seconds, method in ((3600, 'pace'), (900, 'np')):
            r = compute.analyse(m, cfg, date(2026, 1, 6), {'garmin:1': dict(graded=dict(self.M, s=seconds))}).rows[0]
            self.assertEqual(r['method'], method)
            self.assertEqual(round(r['if_'], 2), 0.8 if method == 'pace' else 0.98)   # the watch's IF goes with its power


if __name__ == '__main__':
    unittest.main()
