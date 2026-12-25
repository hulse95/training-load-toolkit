"""Durability and heart-rate drift of long rides (ADR 0086)."""
import unittest
from datetime import date
from unittest import mock

from tests.helpers import CONFIG, TempRoot, activity, bundle
from tests.test_zones import pull
from trainingload.analysis import compute, runs
from trainingload.cli import analyse
from trainingload.domain import durability
from trainingload.ingestion import samples, service
from trainingload.store import master


def ride(parts, hr=140):
    """parts: [(seconds, watts[, bpm])] -> channels, second by second."""
    w = [p[1] for p in parts for _ in range(p[0])]
    return dict(time_s=list(range(len(w))), power_w=w, hr_bpm=[p[2] if len(p) > 2 else hr for p in parts for _ in range(p[0])])


class Measure(unittest.TestCase):
    def test_the_best_after_work_is_kept_apart_from_the_best_fresh(self):
        m = durability.measure(ride([(600, 150), (1200, 260), (6300, 200), (1200, 230), (300, 100)]))
        self.assertEqual((m['best']['1200'], m['best']['300']), ([260, 230], [260, 230]))
        self.assertEqual(m['kj'], 90 + 312 + 1260 + 276 + 30)
        short = durability.measure(ride([(5400, 200)]))                # 1,080 kJ: never tired
        self.assertEqual(short['best']['1200'], [200, None])

    def test_an_effort_does_not_reach_across_a_stop(self):
        ch = ride([(5400, 150), (240, 300), (240, 300), (600, 150)])
        cut = lambda gap: dict(ch, time_s=[s if s < 5640 else s + gap for s in ch['time_s']])
        self.assertEqual(durability.measure(cut(0))['best']['300'][0], 300)
        self.assertEqual(durability.measure(cut(900))['best']['300'][0], 270)

    def test_drift_is_the_power_a_heartbeat_loses(self):
        m = durability.measure(ride([(600, 100, 100), (3000, 200, 140), (3000, 200, 154)]))
        self.assertAlmostEqual(m['drift']['pct'], 100 * (1 - 140 / 154), delta=0.1)
        self.assertEqual((m['drift']['np'], m['drift']['hr']), ([200, 200], [140, 154]))

    def test_a_stop_left_running_is_not_part_of_the_drift(self):
        ch = ride([(3600, 200, 140), (1500, 0, 90), (3000, 200, 140)])
        ch['speed_mps'] = [0.0 if w == 0 else 8.0 for w in ch['power_w']]
        self.assertAlmostEqual(durability.measure(ch)['drift']['pct'], 0, delta=0.6)

    def test_what_cannot_be_measured_is_none(self):
        long = ride([(6000, 200)])
        for ch in ({}, dict(long, power_w=[0] * 6000), {k: v for k, v in long.items() if k != 'time_s'}, ride([(4000, 200)])):
            self.assertIsNone(durability.measure(ch))
        gone = dict(long, hr_bpm=[140] * 3000 + [None] * 3000)
        for ch in (gone, {k: v for k, v in long.items() if k != 'hr_bpm'}):
            self.assertIsNone(durability.measure(ch)['drift'])


class Rows(unittest.TestCase):
    def rows(self, acts, late, **cfg):
        m, _ = master.merge(master.Master(), bundle(acts), 'e1', '2026-02-01T08:00:00Z')
        return compute.analyse(m, {**CONFIG, **cfg}, date(2026, 2, 1), late).durability

    late = dict(s=7200, kj=1600, best={'300': [300, 250], '1200': [260, None]}, drift=dict(pct=4.0, np=[200, 195], hr=[140, 143]))

    def test_rides_only_and_drift_only_of_steady_ones(self):
        easier = dict(self.late, drift=dict(self.late['drift'], np=[200, 170]))
        got = self.rows([activity('garmin:1', '2026-01-10 08:00:00', hours=2), activity('garmin:2', '2026-01-11 08:00:00', hours=2),
                         activity('garmin:3', '2026-01-12 08:00:00', 'run', 2)],
                        {'garmin:1': dict(late=self.late), 'garmin:2': dict(late=easier), 'garmin:3': dict(late=self.late)})
        self.assertEqual([(r['uid'], r['best'][1200], r['drift'] and r['drift']['pct']) for r in got],
                         [('garmin:1', [260, None], 4.0), ('garmin:2', [260, None], None)])

    def test_a_recording_of_part_of_the_ride_is_passed_over(self):
        self.assertEqual(self.rows([activity('garmin:1', hours=4)], {'garmin:1': dict(late=self.late)}), [])

    def test_a_calibrated_meter_is_on_the_trusted_scale(self):
        a = activity('garmin:1', hours=2, device='Kickr', avg_power_w=200, np_w=200)
        got = self.rows([a], {'garmin:1': dict(late=self.late)}, power_calibration={'Kickr': [{'from': '2026-01-01', 'scale': 1.1}]})[0]
        self.assertEqual((got['kj'], got['best'][300], got['drift']['np'], got['drift']['pct']), (1760, [330, 275], [220, 215], 4.0))


class Stored(unittest.TestCase):
    def test_each_recording_is_measured_once_and_the_run_has_them(self):
        ch = ride([(600, 150), (1200, 260), (6300, 200), (1200, 230), (300, 100)])
        garmin = dict(time=ch['time_s'], watts=ch['power_w'], heartrate=ch['hr_bpm'])
        with TempRoot(dict(CONFIG, timezone='UTC')) as t:
            p = t.paths
            service.ingest(p, t.write('a.json', pull({1: garmin, 2: dict(garmin, watts=[0] * 9600)})), keep=True)
            got = samples.sync(p)
            self.assertEqual((got['garmin:1']['late']['best']['1200'], 'late' in got['garmin:2']), ([260, 230], False))
            with mock.patch.object(samples, '_measure', side_effect=AssertionError('measured already')):
                self.assertEqual(samples.sync(p), got)
            with mock.patch.object(durability, 'VERSION', 99), mock.patch.object(samples, '_read', side_effect=AssertionError('no import is read')):
                self.assertEqual(samples.sync(p)['garmin:1']['late']['v'], 99)      # another way of measuring: from the store
            out, _ = analyse.run_analysis(p, date(2026, 2, 1))
            row = runs.Run(out).rows('durability')
            self.assertEqual([(r['uid'], r['fresh_1200s_w'], r['tired_1200s_w']) for r in row], [('garmin:1', '260', '230')])


if __name__ == '__main__':
    unittest.main()
