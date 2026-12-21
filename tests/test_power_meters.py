"""Two power meters on one ride (ADR 0054): counted once, compared on their best efforts, the preferred one counts."""
import unittest
from datetime import date

from tests.helpers import activity, bundle, CONFIG, TempRoot
from trainingload.analysis import compute
from trainingload.athlete import config, config_checks
from trainingload.cli import analyse
from trainingload.domain import combine, power_meters as pm, schema
from trainingload.ingestion import service
from trainingload.ops import power as op_power
from trainingload.platform.errors import DataError
from trainingload.store import master


def ride(uid, device, start='2026-02-10 07:00:00', hours=1.5, scale=1.0, sport='virtual_ride', **kw):
    """A trainer ride as one device recorded it: its power scaled by how that meter reads."""
    curve = {'60': 330, '300': 260, '1200': 220, '3600': 190}
    return activity(uid, start, sport=sport, hours=hours, device=device, avg_power_w=170 * scale, np_w=180 * scale,
                    mean_max_power={k: v * scale for k, v in curve.items()}, **{'avg_hr': 140, **kw})


class Compare(unittest.TestCase):
    def test_best_efforts_compare_the_meters_even_when_one_started_early(self):
        zwift = ride('garmin:1', 'Zwift')
        edge = ride('garmin:2', 'Edge 840', start='2026-02-10 06:57:00', hours=1.55, scale=1.03, avg_hr=141)
        edge['avg_power_w'] = 170 * 1.03 * 1.5 / 1.55   # three idle minutes pull its whole-ride average down
        self.assertEqual(pm.compare(zwift, edge), (3.0, 'best efforts'))
        del zwift['mean_max_power'], edge['mean_max_power']
        self.assertEqual(pm.compare(zwift, edge), (3.0, 'work'))   # the work done is the same ride's

    def test_the_summary_says_whether_they_agree(self):
        p = lambda d, diff, comparable=True: dict(date=d, devices=['Edge 840', 'Zwift'], diff_pct=diff, comparable=comparable)
        self.assertEqual(pm.summary([p('2026-02-01', 1.0), p('2026-02-08', -0.5)])[0]['level'], 'ok')
        (warn,) = pm.summary([p('2026-02-01', 6.0), p('2026-02-08', 7.0), p('2026-02-09', -20, comparable=False)])
        self.assertEqual((warn['level'], warn['median_pct'], warn['compared'], warn['sessions']), ('warn', 6.5, 2, 3))
        self.assertTrue(warn['text'].startswith('Zwift reads 6.5% higher than Edge 840'), warn['text'])


class Counted(unittest.TestCase):
    def setUp(self):
        self.acts = [ride('garmin:1', 'Zwift', hours=1.5), ride('garmin:2', 'Edge 840', hours=1.49, scale=0.95)]

    def test_power_preference_chooses_which_recording_counts(self):
        _, dropped, _ = combine.one_recording(list(self.acts))
        self.assertEqual(dropped[0]['kept'], 'garmin:1')   # without it, the usual rule: the longer
        for prefer in (['Edge 840'], ['edge'], ['Edge 530', 'Edge']):
            with self.subTest(prefer=prefer):
                kept, dropped, _ = combine.one_recording(list(self.acts), prefer=prefer)
                self.assertEqual(([a['uid'] for a in kept], dropped[0]['dropped']), (['garmin:2'], 'garmin:1'))
        no_power = [self.acts[0], dict(self.acts[1], avg_power_w=None, np_w=None)]
        self.assertEqual(combine.one_recording(no_power, prefer=['Edge'])[1][0]['kept'], 'garmin:1')   # only for power

    def test_the_analysis_counts_the_ride_once_and_compares_its_meters(self):
        m, _ = master.merge(master.Master(), bundle(self.acts), 'e1', '2026-02-11T08:00:00Z')
        for prefer, counted in ((None, 'garmin:1'), (['Edge 840'], 'garmin:2')):
            with self.subTest(prefer=prefer):
                cfg = config.with_calendar({**config.DEFAULTS, **dict(CONFIG, power_preference=prefer)}, [], ())
                res = compute.analyse(m, cfg, date(2026, 2, 28))
                self.assertEqual([a['uid'] for a in res.acts], [counted])
                (s,) = res.metrics['power_meters']['sessions']
                self.assertEqual((s['devices'], s['diff_pct'], s['basis'], s['comparable'], s['counted']),
                                 (['Edge 840', 'Zwift'], 5.3, 'best efforts', True, counted))
                (row,) = res.metrics['power_meters']['summary']
                self.assertEqual(row['level'], 'warn')

    def test_a_part_of_a_long_ride_or_an_unnamed_device_is_not_compared(self):
        whole = ride('garmin:1', 'Edge 840', sport='ride', hours=29)
        part = ride('garmin:2', 'Edge 530', start='2026-02-10 09:00:00', sport='ride', hours=3.5)
        unnamed = [ride('garmin:3', None, start='2026-03-01 07:00:00'), ride('garmin:4', None, start='2026-03-01 07:01:00')]
        for acts in ([whole, part], unnamed):
            with self.subTest(acts=[a['uid'] for a in acts]):
                _, dropped, _ = combine.one_recording(list(acts))
                self.assertTrue(dropped)   # still one session
                self.assertEqual(pm.pairs({a['uid']: a for a in acts}, dropped, schema.sport_group), [])

    def test_an_outdoor_ride_and_a_run_are_not_compared(self):
        acts = [ride('garmin:1', 'Edge 840', sport='ride'), ride('garmin:2', 'Forerunner 255', sport='run', hours=1.49)]
        _, dropped, _ = combine.one_recording(list(acts))
        self.assertEqual(pm.pairs({a['uid']: a for a in acts}, dropped, schema.sport_group), [])


ZWIFT = [{'from': '2026-02-01', 'scale': 0.95, 'against': 'Edge 840', 'sessions': 3}]


class Calibrate(unittest.TestCase):
    def test_a_calibration_scales_the_device_from_its_date(self):
        acts = [ride('garmin:1', 'Zwift', start='2026-01-20 07:00:00', vendor_tss=90),
                ride('garmin:2', 'Zwift', start='2026-02-03 07:00:00', vendor_tss=90, intensity_factor=0.8),
                ride('garmin:3', 'Edge 840', start='2026-02-05 07:00:00', vendor_tss=90)]
        out, n = pm.calibrate(acts, {'zwift': ZWIFT})   # the model name, case ignored
        self.assertEqual(n, 1)
        self.assertEqual((out[0], out[2]), (acts[0], acts[2]))   # before its date; another device
        b = out[1]
        self.assertEqual((round(b['np_w'], 1), round(b['avg_power_w'], 1), round(b['mean_max_power']['1200'], 1)),
                         (171.0, 161.5, 209.0))
        self.assertNotIn('vendor_tss', b)   # scored again from the new NP and your FTP
        self.assertNotIn('intensity_factor', b)
        self.assertEqual(b['_calibrated'], 0.95)
        self.assertEqual(acts[1]['np_w'], 180)   # the master's record is untouched

    def test_the_analysis_scores_the_calibrated_rides_and_compares_them_as_recorded(self):
        dual = [ride('garmin:1', 'Zwift', start='2026-02-10 07:00:00'), ride('garmin:2', 'Edge 840', start='2026-02-10 07:00:00', hours=1.49, scale=0.95)]
        alone = ride('garmin:3', 'Zwift', start='2026-02-12 07:00:00')
        m, _ = master.merge(master.Master(), bundle(dual + [alone]), 'e1', '2026-02-13T08:00:00Z')
        tss = {}
        for cal in (None, {'Zwift': ZWIFT}):
            th = dict(CONFIG['thresholds'], history=[{'from': '2026-01-01', 'ftp_w': 250}])
            cfg = config.with_calendar({**config.DEFAULTS, **dict(CONFIG, thresholds=th, power_calibration=cal)}, [], ())
            res = compute.analyse(m, cfg, date(2026, 2, 28))
            tss[bool(cal)] = next(r['tss'] for r in res.rows if r['a']['uid'] == 'garmin:3')
            self.assertEqual(res.metrics['power_meters']['sessions'][0]['diff_pct'], 5.3)   # as recorded
        self.assertAlmostEqual(tss[True] / tss[False], 0.95 ** 2, places=2)
        (row,) = res.metrics['power_meters']['summary']
        self.assertEqual(row['calibrated'], {'device': 'Zwift', 'scale': 0.95, 'from': '2026-02-01'})
        self.assertIn('Zwift is calibrated x 0.95 from 2026-02-01', row['text'])

    def test_tl_power_calibrate_previews_writes_and_takes_out(self):
        th = {'lthr': 165, 'resting_hr': 45, 'history': [{'from': '2026-01-01', 'ftp_w': 260}]}
        with TempRoot(dict(CONFIG, thresholds=th, power_preference=['Edge 840'])) as t:
            days = ('2026-02-03', '2026-02-05', '2026-02-08')
            acts = [r for i, d in enumerate(days) for r in (ride(f'garmin:{2 * i + 1}', 'Zwift', start=d + ' 07:00:00'),
                                                            ride(f'garmin:{2 * i + 2}', 'Edge 840', start=d + ' 07:00:00', hours=1.49, scale=0.97))]
            service.ingest(t.paths, t.write('a.json', bundle(acts)))
            with self.assertRaises(DataError):
                op_power.calibrate(t.paths)   # no analysis yet
            analyse.run_analysis(t.paths, date(2026, 2, 10))
            self.assertEqual(len(op_power.listing(t.paths)['sessions']), 3)
            r = op_power.calibrate(t.paths)   # against the first in power_preference
            self.assertFalse(r['applied'])
            self.assertNotIn('power_calibration', config.raw(t.paths))
            self.assertEqual(r['changes'][0]['after'], dict(device='Zwift', scale=0.97, against='Edge 840', sessions=3,
                                                            **{'from': '2026-02-03'}))
            self.assertIn('--ftp-w 252', ' '.join(r['warnings']))   # the FTP on the Edge's scale, if Zwift tested it
            op_power.calibrate(t.paths, apply=True)
            self.assertEqual(config.raw(t.paths)['power_calibration']['Zwift'][0]['scale'], 0.97)
            self.assertEqual(config_checks.validate({**config.DEFAULTS, **config.load(t.paths)}), [])
            with self.assertRaises(DataError) as e:
                op_power.calibrate(t.paths, device='Zwift', against='Zwift')
            self.assertEqual(e.exception.code, 'invalid_data')
            op_power.uncalibrate(t.paths, 'zwift', apply=True)
            self.assertNotIn('power_calibration', config.raw(t.paths))

    def test_a_meter_far_off_is_not_calibrated(self):
        row = dict(devices=['Edge 840', 'Zwift'], median_pct=40.0, scale=round(1 / 1.4, 3), compared=3,
                   range_pct=[39.0, 41.0], last='2026-02-08')
        self.assertLess(pm.scale_for(row, 'Zwift'), pm.SCALE_LIMITS[0])
        self.assertEqual(pm.scale_for(dict(row, scale=0.97), 'Edge 840'), round(1 / 0.97, 3))


class Config(unittest.TestCase):
    def test_meter_names_are_by_id(self):
        for names, ok in (({'a3f9': 'P2M'}, True), ({'P2M': 'a3f9'}, False), ({'a3f9': ''}, False), (['P2M'], False)):
            with self.subTest(names=names):
                bad = any('power_meter_names' in x for x in config_checks.validate(dict(CONFIG, power_meter_names=names)))
                self.assertEqual(bad, not ok)

    def test_power_preference_is_a_list_of_device_names(self):
        for bad in ('Edge 840', [''], [840]):
            with self.subTest(bad=bad):
                self.assertTrue(any('power_preference' in x for x in config_checks.validate(dict(CONFIG, power_preference=bad))))
        self.assertFalse(any('power_preference' in x for x in config_checks.validate(dict(CONFIG, power_preference=['Edge']))))

    def test_power_calibration_is_dated_scales(self):
        for bad in ({'Zwift': {'from': '2026-02-01', 'scale': 0.95}}, {'Zwift': [{'from': '2026-02-31', 'scale': 0.95}]},
                    {'Zwift': [{'from': '2026-02-01', 'scale': 1.5}]}, [ZWIFT]):
            with self.subTest(bad=bad):
                self.assertTrue(any('power_calibration' in x for x in config_checks.validate(dict(CONFIG, power_calibration=bad))))
        self.assertFalse(any('power_calibration' in x for x in config_checks.validate(dict(CONFIG, power_calibration={'Zwift': ZWIFT}))))


if __name__ == '__main__':
    unittest.main()
