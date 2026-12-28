"""Analysis compute (pure), readiness verdicts, plan projection, config validation, architecture rules."""
import unittest
from datetime import date, timedelta

from tests.helpers import CONFIG, activity, bundle, hold_today
from trainingload.analysis import compute
from trainingload.domain import readiness
from trainingload.domain import load
from trainingload.plan import projection
from trainingload.athlete import config, config_checks
from trainingload.platform.errors import ConfigError, DataError
from trainingload.store import master


def cfg(**kw):
    return {**config.DEFAULTS, **CONFIG, **kw}


def history(days=60):
    acts = [activity(f'garmin:{i}', f'{date(2026, 1, 1) + timedelta(days=i)} 07:00:00', hours=1.0, np_w=200,
                     avg_hr=150, mean_max_power={'5': 600, '60': 400, '300': 300, '1200': 250})
            for i in range(0, days, 2)]
    m, _ = master.merge(master.Master(), bundle(acts, thresholds={'ftp_w': 250, 'lthr': 170, 'resting_hr': 45},
                                                rhr=[{'date': str(date(2026, 1, 1) + timedelta(days=i)), 'resting_hr': 45 + i % 3}
                                                     for i in range(days)]), 'e1', '2026-02-01T08:00:00Z')
    return m


class Compute(unittest.TestCase):
    def test_full_analysis(self):
        res = compute.analyse(history(), cfg(), date(2026, 2, 28))
        m = res.metrics
        self.assertEqual(m['tss_method_counts'], {'power': 0, 'np': 30, 'pace': 0, 'hr': 0, 'est': 0})
        self.assertAlmostEqual(res.rows[0]['tss'], 64.0)            # 1 h at IF 200/250
        self.assertEqual(len(res.pmc), 59)                           # every day, rest days included
        self.assertAlmostEqual(m['now']['ctl'], round(res.pmc[-1]['ctl'], 1))
        self.assertEqual(m['power_curve']['All-time']['20min'], 250)
        self.assertEqual(m['thresholds']['sources']['ftp_w'], 'garmin')
        self.assertIsNotNone(m['rhr']['last_7d_avg'])
        self.assertIsNone(m['hrv_latest'])

    def test_pmc_continues_the_shared_model(self):
        res = compute.analyse(history(), cfg(), date(2026, 2, 28))
        s = load.series({r['date']: r['tss'] for r in res.rows}, res.pmc[0]['date'], date(2026, 2, 28))
        self.assertEqual([p['ctl'] for p in res.pmc], [x[2] for x in s])

    def test_as_of_cuts_later_activities(self):
        self.assertEqual(len(compute.analyse(history(), cfg(), date(2026, 1, 10)).acts), 5)

    def test_config_wins_and_missing_thresholds_fail_clearly(self):
        res = compute.analyse(history(), cfg(thresholds={'lthr': 170, 'resting_hr': 45, 'ftp_override_w': 200}), date(2026, 2, 28))
        self.assertEqual((res.th.ftp, res.th.sources['ftp_w']), (200, 'config'))
        bare, _ = master.merge(master.Master(), bundle([activity()]), 'e1', '2026-02-01T08:00:00Z')
        with self.assertRaises(ConfigError):
            compute.analyse(bare, cfg(thresholds={}), date(2026, 2, 28))

    def test_no_activities_before_as_of(self):
        with self.assertRaises(DataError):
            compute.analyse(history(), cfg(), date(2025, 1, 1))


class Readiness(unittest.TestCase):
    RULES = {'hrv_7d_min_ms': 40, 'rhr_7d_max_bpm': 55, 'rhr_single_day_max_bpm': 60, 'tsb_min': -30}

    def metrics(self, tsb=0, hrv=50, rhr=46):
        return {'now': {'tsb': tsb}, 'hrv_latest': {'weekly_avg': hrv, 'baseline': [45, 60]},
                'rhr': {'last_7d_avg': rhr, 'baseline_avg': 46}}

    def level(self, **kw):
        return readiness.assess(self.metrics(**kw), {'readiness_rules': self.RULES, 'baseline_window': {'name': 'B'}},
                                [['2026-01-01', 46]])[1]

    def test_levels(self):
        self.assertEqual(self.level(), 'good')
        self.assertEqual(self.level(hrv=42), 'warning')          # below the personal band
        self.assertEqual(self.level(rhr=56), 'serious')          # plan threshold
        self.assertEqual(self.level(tsb=-35), 'serious')

    def test_tsb_zones(self):
        self.assertEqual(readiness.tsb_zone(30)[0], 'Transition')
        self.assertEqual(readiness.tsb_zone(-20)[0], 'Productive')


class Plan(unittest.TestCase):
    SESSIONS = [dict(week='1', phase='Base', day='Tue', session='Z2', hours='1', planned_tss='60'),
                dict(week='2', phase='Build', day='Sat', session='FTP test', hours='1', planned_tss='80')]

    def test_projection_uses_the_shared_model(self):
        rows = projection.project(projection.parse_sessions(self.SESSIONS), date(2026, 1, 5), 40.0, 30.0)
        self.assertEqual(len(rows), 14)
        ctl, atl = 40.0, 30.0
        for r in rows:
            ctl, atl, tsb = load.step(ctl, atl, r[6])
        self.assertEqual(rows[-1][7], round(ctl, 1))

    def test_bad_inputs(self):
        with self.assertRaises(DataError):
            projection.project(projection.parse_sessions(self.SESSIONS), date(2026, 1, 6), 40, 30)   # a Tuesday
        with self.assertRaises(DataError):
            projection.parse_sessions([dict(self.SESSIONS[0], day='Monday')])


class Config(unittest.TestCase):
    def test_example_config_is_valid(self):
        import json, os
        ex = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'examples', 'config.example.json')
        with open(ex, encoding='utf-8') as f:
            self.assertEqual(config_checks.validate({**config.DEFAULTS, **config._strip(json.load(f))}), [])

    def test_every_problem_reported(self):
        bad = {**cfg(), 'goal': {'name': 'x'}, 'sport_groups': {'yoga': 'zen'}}
        self.assertEqual(len(config_checks.validate(bad)), 2)
        self.assertEqual(config_checks.validate({**cfg(), 'chart_start': 'any'}), [])   # an old setting nothing reads (ADR 0084)

    def test_a_date_without_its_zeros_is_still_read(self):
        self.assertEqual([str(compute.d(x)) for x in ('2026-1-5', '2026-01-05 07:00:00')], ['2026-01-05'] * 2)


class Architecture(unittest.TestCase):
    def test_architecture_rules_hold(self):
        import importlib.util, os
        p = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'tools', 'check_architecture.py')
        spec = importlib.util.spec_from_file_location('check_architecture', p)
        mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
        problems, n = mod.check()
        self.assertEqual(problems, [])
        self.assertGreater(n, 30)


TODAY = date.today()


def setUpModule():
    hold_today(TODAY)


def ago(n):
    return str(TODAY - timedelta(days=n))


class HrvLabel(unittest.TestCase):
    def test_above_the_band_is_called_that(self):
        m = {'as_of': ago(0), 'now': {'tsb': 0}, 'hrv_latest': {'date': ago(0), 'weekly_avg': 90, 'baseline': [50, 65]}}
        signals, level, *_ = readiness.assess(m, {'baseline_window': {'name': 'B'}}, [])
        self.assertEqual((signals[0]['label'], level), ('Above baseline', 'good'))
