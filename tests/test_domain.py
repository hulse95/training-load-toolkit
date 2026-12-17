"""The domain core: load model, stream metrics, HRV fill, cross-source dedupe, schema validation."""
import math, unittest
from datetime import date, timedelta

from tests.helpers import activity
from trainingload.domain import combine, load, metrics, schema


def TH(**kw):
    """Thresholds in force on a day, as tss_for takes them."""
    return dict(dict(ftp_w=200, resting_hr=45, lthr=170), **kw)


class LoadModel(unittest.TestCase):
    def test_the_flat_rate_eases_on_a_long_ride(self):
        est = lambda h, sport='ride', group='bike': load.tss_for(
            activity(sport=sport, avg_hr=None, duration_s=h * 3600, moving_s=h * 3600), group, {})
        self.assertEqual(est(6)[:2], (300, 'est'))
        self.assertAlmostEqual(est(12).tss, 12 * 37)
        self.assertAlmostEqual(est(20).tss, 20 * 37)
        scores = [est(h / 4).tss for h in range(1, 160)]
        self.assertEqual(scores, sorted(scores))   # longer never scores less
        self.assertEqual(est(8, 'run', 'run').tss, 480)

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
        self.assertEqual(load.tss_for(a, 'bike', TH(ftp_w=250))[:2], (77, 'power'))
        a.pop('vendor_tss')
        t, m, *_ = load.tss_for(a, 'bike', TH())
        self.assertEqual(m, 'np'); self.assertAlmostEqual(t, 100.0)       # 1 h at IF 1.0
        self.assertEqual(load.tss_for(a, 'bike', TH(), tss_from_np=False)[1], 'hr')
        self.assertEqual(load.tss_for(activity(sport='run', avg_hr=50), 'run', TH())[:2], (60.0, 'est'))

    def test_an_lthr_not_above_resting_hr_falls_back_to_the_estimate(self):
        a = dict(duration_s=3600, avg_hr=150)
        for lthr in (55, 50):   # equal to resting HR (division by zero), and below it
            self.assertEqual(load.tss_for(a, 'bike', TH(lthr=lthr, resting_hr=55)).method, 'est')

    def test_hr_tss_capped_for_low_intensity(self):
        t, m, *_ = load.tss_for(activity(sport='yoga', avg_hr=160), 'low', TH())
        self.assertEqual((t, m), (load.LOW_INTENSITY_CAP_PER_H, 'hr'))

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

    def test_different_times_are_kept(self):
        a = activity('garmin:1', '2026-01-05 07:00:00')
        self.assertEqual(len(combine.dedupe([a, activity('strava:3', '2026-01-05 12:00:00')])[0]), 2)

    def test_a_session_re_typed_in_one_app_is_still_one_session(self):
        # Garmin says hike, Strava says ride: same start, the shorter inside the longer
        g = activity('garmin:1', '2016-08-03 10:02:00', sport='hike', hours=5.4)
        s = activity('strava:2', '2016-08-03 10:02:00', sport='ride', hours=7.8, np_w=210, vendor_tss=180)
        kept, _ = combine.dedupe([g, s], {'source_priority': ['garmin', 'strava']})
        self.assertEqual([(k['uid'], k['sport'], k['merged_from']) for k in kept], [('garmin:1', 'hike', ['strava:2'])])
        self.assertIsNone(kept[0].get('np_w'))   # the ride's power and TSS aren't the hike's
        self.assertIsNone(kept[0].get('vendor_tss'))
        self.assertNotIn('filled', kept[0])
        # different sports that don't start together stay apart, however they overlap
        late = activity('strava:3', '2016-08-03 10:20:00', sport='run', hours=1)
        self.assertEqual(len(combine.dedupe([g, late])[0]), 2)

    def test_a_fallback_source_counts_only_where_nothing_else_recorded(self):
        g = activity('garmin:1', '2026-01-05 16:57:00', hours=1.1, start_utc='2026-01-05 16:57:00')
        s = activity('strava:1', '2026-01-05 16:57:30', hours=1.1, start_utc='2026-01-05 16:57:30')
        w_part = activity('whoop:1', '2026-01-05 15:47:00', hours=1.25, start_utc='2026-01-05 15:47:00', avg_hr=134)
        w_same = activity('whoop:2', '2026-01-06 07:00:00', hours=1, start_utc='2026-01-06 07:00:00', avg_hr=150)
        g2 = activity('garmin:2', '2026-01-06 07:01:00', hours=1, start_utc='2026-01-06 07:01:00')
        w_alone = activity('whoop:3', '2026-01-07 07:00:00', hours=1, start_utc='2026-01-07 07:00:00', avg_hr=140)
        kept, merges = combine.dedupe([g, s, w_part, w_same, g2, w_alone], {'source_priority': ['garmin', 'strava']})
        by = {k['uid']: k for k in kept}
        self.assertEqual(sorted(by), ['garmin:1', 'garmin:2', 'whoop:3'])
        self.assertEqual(by['garmin:1']['merged_from'], ['strava:1', 'whoop:1'])   # a 5-minute overlap is enough
        self.assertIsNone(by['garmin:2'].get('avg_hr'))                           # nothing borrowed from WHOOP
        self.assertEqual(by['whoop:3']['avg_hr'], 140)                           # alone, it counts
        # with fallback_sources [] WHOOP is an ordinary source again
        kept, _ = combine.dedupe([w_same, g2], {'fallback_sources': []})
        self.assertEqual(kept[0]['avg_hr'], 150)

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
