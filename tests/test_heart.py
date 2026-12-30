"""A session's load from its heart rate, second by second (domain/heart.py, ADR 0115)."""
import unittest
from datetime import date

from tests.helpers import CONFIG, activity, bundle
from trainingload.analysis import compute
from trainingload.domain import heart, load
from trainingload.store import master


def channels(hr, speed=None):
    return dict(time_s=list(range(len(hr))), hr_bpm=hr, **({'speed_mps': speed} if speed else {}))


class Measure(unittest.TestCase):
    def test_a_stop_counts_for_its_first_minute(self):
        m = heart.measure(channels([150] * 600 + [120] * 300 + [150] * 600, [3.0] * 600 + [0.0] * 300 + [3.0] * 600))
        self.assertEqual(m, dict(s=1200, hr={'150': 1200, '120': heart.STOP_S}))

    def test_without_a_speed_everything_counts_and_without_heart_rate_nothing(self):
        self.assertEqual(heart.measure(channels([110] * 500)), dict(s=500, hr={'110': 500}))
        self.assertIsNone(heart.measure(dict(time_s=[0, 1], speed_mps=[3.0, 3.0])))
        self.assertEqual(heart.measure(channels([110] * 300 + [None] * 200))['s'], 300)

    def test_a_trainer_without_a_speed_counts_whole_but_a_long_wait_does_not(self):
        m = heart.measure(channels([140] * 1000, [3.0] * 100 + [0.0] * 900))
        self.assertEqual(heart.counted(m, 1000), {'140': 1000})
        self.assertEqual(heart.counted(m, 100), {'140': 160})

    def test_a_recording_has_to_cover_the_session(self):
        m = heart.measure(channels([140] * 900))
        self.assertIsNone(heart.counted(m, 1200))
        self.assertEqual(heart.counted(m, 1000), {'140': 900})


class Scoring(unittest.TestCase):
    TH = dict(lthr=170, resting_hr=50)

    def score(self, counts, avg, group='other', **kw):
        a = dict(activity(sport='nordic_ski', hours=1), avg_hr=avg, moving_s=3600, **kw)
        return load.tss_for(a, group, self.TH, heart=counts)

    def test_a_steady_session_scores_as_its_average_does(self):
        self.assertAlmostEqual(self.score({'140': 3600}, 140).tss, self.score(None, 140).tss)

    def test_hard_parts_count_for_more_than_their_average(self):
        s = self.score({'110': 1800, '170': 1800}, 140)
        self.assertEqual((s.method, s.uses), ('hr', ('lthr', 'resting_hr')))
        self.assertAlmostEqual(s.tss, 62.5)          # the average alone: 56.25

    def test_below_resting_is_nothing_and_a_gap_stands_for_the_rest(self):
        self.assertAlmostEqual(self.score({'40': 1800, '170': 1800}, 105).tss, 50)
        self.assertAlmostEqual(self.score({'170': 3000}, 170).tss, 100)

    def test_light_activity_keeps_its_cap_and_the_athletes_word_comes_first(self):
        self.assertEqual(self.score({'170': 3600}, 170, 'low').tss, load.LOW_INTENSITY_CAP_PER_H)
        self.assertEqual(self.score({'170': 3600}, 170, rpe=3).method, 'rpe')

    def test_the_analysis_uses_a_recording_that_covers_the_session(self):
        cfg = dict(CONFIG, thresholds={'lthr': 170, 'resting_hr': 50, 'ftp_override_w': None})
        a = dict(activity(sport='nordic_ski', hours=1), uid='garmin:1', start_local='2026-01-05 09:00:00', avg_hr=140,
                 moving_s=3600)
        m, _ = master.merge(master.Master(), bundle([a]), 'e1', '2026-02-01T08:00:00Z')
        for seconds, tss in ((3600, 100), (900, 56.25)):
            r = compute.analyse(m, cfg, date(2026, 1, 6), {'garmin:1': dict(heart=dict(s=seconds, hr={'170': seconds}))}).rows[0]
            self.assertAlmostEqual(r['tss'], tss)


if __name__ == '__main__':
    unittest.main()
