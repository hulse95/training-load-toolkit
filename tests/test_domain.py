"""The domain core: load model, stream metrics, HRV fill, cross-source dedupe, schema validation."""
import math, unittest
from datetime import date, timedelta

from tests.helpers import activity
from trainingload.domain import combine, load, metrics, schema


class LoadModel(unittest.TestCase):
    def test_step_is_the_exponential_model(self):
        ctl, atl, tsb = load.step(40.0, 50.0, 100.0)
        self.assertAlmostEqual(ctl, 40 + 60 * (1 - math.exp(-1 / 42)))
        self.assertAlmostEqual(atl, 50 + 50 * (1 - math.exp(-1 / 7)))
        self.assertEqual(tsb, -10.0)   # form going into the day: yesterday's CTL - ATL

    def test_series_fills_rest_days(self):
        s = load.series({date(2026, 1, 1): 100.0}, date(2026, 1, 1), date(2026, 1, 3))
        self.assertEqual([r[1] for r in s], [100.0, 0.0, 0.0])
        self.assertLess(s[2][2], s[0][2])   # fitness decays without training

    def test_steady_load_converges_to_daily_tss(self):
        s = load.series({date(2026, 1, 1) + timedelta(days=i): 60.0 for i in range(400)}, date(2026, 1, 1), date(2027, 2, 4))
        self.assertAlmostEqual(s[-1][2], 60.0, places=2)

    def test_tss_method_order(self):
        a = activity(np_w=200, avg_hr=150, vendor_tss=77)
        self.assertEqual(load.tss_for(a, 'bike', 250, 45, 170), (77, 'power'))
        a.pop('vendor_tss')
        t, m = load.tss_for(a, 'bike', 200, 45, 170)
        self.assertEqual(m, 'np'); self.assertAlmostEqual(t, 100.0)       # 1 h at IF 1.0
        self.assertEqual(load.tss_for(a, 'bike', 200, 45, 170, tss_from_np=False)[1], 'hr')
        self.assertEqual(load.tss_for(activity(sport='run', avg_hr=50), 'run', 200, 45, 170), (60.0, 'est'))

    def test_hr_tss_capped_for_low_intensity(self):
        t, m = load.tss_for(activity(sport='yoga', avg_hr=160), 'low', 200, 45, 170)
        self.assertEqual((t, m), (load.LOW_INTENSITY_CAP_PER_H, 'hr'))

    def test_ftp_on_the_day(self):
        h = [(date(2026, 1, 1), 250), (date(2026, 3, 1), 270)]
        self.assertEqual(load.ftp_on(date(2025, 12, 31), h, 260), 260)
        self.assertEqual(load.ftp_on(date(2026, 2, 1), h, 260), 250)
        self.assertEqual(load.ftp_on(date(2026, 3, 1), h, 260), 270)


class StreamMetrics(unittest.TestCase):
    def test_np_of_constant_power_is_that_power(self):
        self.assertAlmostEqual(metrics.normalized_power([200.0] * 600), 200.0)
        self.assertIsNone(metrics.normalized_power([200.0] * 29))

    def test_np_exceeds_average_for_variable_power(self):
        w = [100.0] * 60 + [300.0] * 60
        self.assertGreater(metrics.normalized_power(w * 5), 200)

    def test_mean_max(self):
        mm = metrics.mean_max([100.0] * 10 + [400.0] * 5 + [100.0] * 10)
        self.assertEqual(mm['5'], 400.0)
        self.assertEqual(mm['10'], 250.0)
        self.assertNotIn('30', mm)   # longer than the ride

    def test_resample_fills_short_gaps_and_drops_pauses(self):
        self.assertEqual(metrics.resample_1hz([1, 2], [0, 3]), [1.0, 1.0, 1.0, 2.0])   # 3 s gap: held
        self.assertEqual(metrics.resample_1hz([1, 2], [0, 60]), [1.0, 2.0])            # pause: not filled

    def test_derive_fills_only_missing_fields(self):
        a = metrics.derive_activity(dict(np_w=999, avg_hr=None,
                                         streams={'watts': [200] * 60, 'heartrate': [150] * 60}))
        self.assertEqual(a['np_w'], 999)          # the source's value wins
        self.assertEqual(a['avg_hr'], 150)        # None counts as missing
        self.assertEqual(a['avg_power_w'], 200)
        self.assertNotIn('streams', a)            # samples never reach the master

    def test_hrv_fill(self):
        d0 = date(2026, 1, 1)
        rows = [(d0 + timedelta(days=i), 50.0 + (i % 5), None, None, None) for i in range(60)]
        out, nw, nb = metrics.hrv_fill(rows)
        self.assertIsNone(out[2][2])               # under 4 nights: no 7-day average
        self.assertIsNotNone(out[3][2])
        self.assertGreater(nw, 50)
        first_band = next(i for i, r in enumerate(out) if r[3] is not None)
        self.assertGreaterEqual(first_band, metrics.HRV_BASELINE_MIN)
        self.assertLess(out[-1][3], out[-1][4])


class Dedupe(unittest.TestCase):
    def test_same_ride_from_two_sources_counted_once(self):
        g = activity('garmin:1', '2026-01-05 07:00:00', hours=2, avg_hr=140)
        s = activity('strava:9', '2026-01-05 07:01:00', hours=2, np_w=210)
        kept, merges = combine.dedupe([g, s], {'source_priority': ['strava', 'garmin']})
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0]['uid'], 'strava:9')
        self.assertEqual(kept[0]['avg_hr'], 140)                 # filled from the other record
        self.assertEqual(kept[0]['merged_from'], ['garmin:1'])
        self.assertEqual(len(merges), 1)

    def test_different_sports_or_times_are_kept(self):
        a = activity('garmin:1', '2026-01-05 07:00:00')
        self.assertEqual(len(combine.dedupe([a, activity('strava:2', '2026-01-05 07:00:00', sport='run')])[0]), 2)
        self.assertEqual(len(combine.dedupe([a, activity('strava:3', '2026-01-05 12:00:00')])[0]), 2)

    def test_pick_daily_prefers_priority_source_with_values(self):
        rows = [dict(date='2026-01-01', source='garmin', resting_hr='45'),
                dict(date='2026-01-01', source='oura', resting_hr='47'),
                dict(date='2026-01-02', source='oura', resting_hr='')]
        out = combine.pick_daily(rows, {'source_priority': ['oura', 'garmin']}, 'rhr')
        self.assertEqual([(r['date'], r['source']) for r in out], [('2026-01-01', 'oura')])


class Schema(unittest.TestCase):
    def test_valid_bundle(self):
        from tests.helpers import bundle
        self.assertEqual(schema.validate(bundle([activity()]))[0], [])

    def test_problems_are_reported(self):
        from tests.helpers import bundle
        errs, _ = schema.validate(bundle([dict(activity(), duration_s='long', sport=None)]))
        self.assertTrue(errs)

    def test_sport_groups(self):
        self.assertEqual(schema.sport_group('ride'), 'bike')
        self.assertEqual(schema.sport_group('yoga', {'yoga': 'other'}), 'other')
