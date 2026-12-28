"""config.json and the other hand-written inputs: every problem is reported, none crashes."""
import os, tempfile, unittest, zipfile
from datetime import datetime

from tests.helpers import CONFIG, TempRoot
from trainingload.athlete import config, config_checks
from trainingload.ingestion import backup
from trainingload.ops import health
from trainingload.platform import files
from trainingload.platform.paths import Paths
from trainingload.plan import build as plan_build
from trainingload.platform.errors import ConfigError, DataError
from trainingload.domain import thresholds as th_mod
from trainingload.sources import garmin as garmin_src


class InputShapes(unittest.TestCase):
    """Minor: malformed config.json / plan.json / sessions.csv gave tracebacks."""

    def test_config_shapes(self):
        for bad in ({'events': ['x']}, {'markers': {}}, {'power_curve_windows': 'all'},
                    {'thresholds': {'ftp_history': {'from': '2026-01-01'}}}, {'readiness_rules': []}):
            with TempRoot(dict(CONFIG, **bad)) as t:
                with self.assertRaises(ConfigError, msg=bad):
                    config.load(t.paths)
        with TempRoot([1]) as t:
            with self.assertRaises(ConfigError):
                config.load(t.paths)

    def test_plan_json_and_sessions(self):
        with TempRoot() as t:
            d = os.path.join(t.dir, 'p'); os.makedirs(d)
            for body in ('{"analysis_run": null}', '{oops', '[]', '{"start": "2026-01-05", "analysis_run": 3}'):
                with open(os.path.join(d, 'plan.json'), 'w', encoding='utf-8') as f:
                    f.write(body)
                with self.assertRaises(DataError, msg=body):
                    plan_build.build(t.paths, d)
        from trainingload.plan import projection
        with self.assertRaises(DataError):
            projection.parse_sessions([dict(week='one', phase='', day='Mon', session='x', hours='1', planned_tss='50')])


class ConfigValues(unittest.TestCase):
    def problems(self, **kw):
        return ' '.join(config_checks.validate({**config.DEFAULTS, **CONFIG, **kw}))

    def test_readiness_rules_are_numbers(self):
        for v in (None, '45', True):
            self.assertIn('readiness_rules.hrv_7d_min_ms', self.problems(readiness_rules={'hrv_7d_min_ms': v}))
        self.assertEqual(self.problems(readiness_rules={'tsb_min': -30, 'mine': 'kept'}), '')

    def test_fixed_thresholds_and_ftp_history_are_in_range(self):
        for k, v in (('ftp_override_w', -5), ('run_ftp_w', 5), ('lthr', 20), ('resting_hr', 5), ('run_threshold_pace', '0:04')):
            self.assertIn(f'thresholds.{k}:', self.problems(thresholds={k: v}))
        self.assertIn('ftp_history[0].ftp_w', self.problems(thresholds={'ftp_history': [{'from': '2026-01-01', 'ftp_w': 25}]}))
        self.assertEqual(self.problems(thresholds={'ftp_override_w': 250, 'lthr': 170, 'resting_hr': 45, 'swim_css': '1:45',
                                                   'ftp_history': [{'from': '2026-01-01', 'ftp_w': 240}]}), '')


class ConfigDates(unittest.TestCase):
    def test_a_date_that_doesnt_exist_is_a_problem_not_a_crash_later(self):
        cfg = dict(CONFIG, baseline_window=dict(CONFIG['baseline_window'], start='2026-02-31'),
                   thresholds=dict(CONFIG.get('thresholds') or {}, history=[{'from': '2026-13-01', 'ftp_w': 250}]))
        problems = config_checks.validate({**config.DEFAULTS, **cfg})
        self.assertTrue(any('baseline_window.start' in x for x in problems), problems)
        self.assertTrue(any('history[0].from' in x for x in problems), problems)
        self.assertEqual(config_checks.validate({**config.DEFAULTS, **CONFIG}), [])


class PaceRanges(unittest.TestCase):
    def test_one_table(self):
        self.assertEqual(garmin_src.THRESHOLD_PACE_S_KM, config_checks.RANGES['run_threshold_pace'])
        self.assertEqual(set(th_mod.PACES), set(config_checks.PACE_FIELDS))
        self.assertTrue(set(th_mod.PACES) <= set(config_checks.RANGES))


class KeptInScripts(unittest.TestCase):
    """scripts/config.json, where settings were before config.json (ADR 0048)."""

    def setUp(self):
        self.t = self.enterContext(TempRoot())
        self.old = os.path.join(self.t.dir, 'scripts', 'config.json')
        os.makedirs(os.path.dirname(self.old))
        os.rename(os.path.join(self.t.dir, 'config.json'), self.old)

    def test_is_read_and_written_where_it_is(self):
        self.assertEqual(config.load(self.t.paths)['goal'], CONFIG['goal'])
        config.write_raw(self.t.paths, dict(CONFIG, timezone='Asia/Tokyo'))
        self.assertEqual(files.read_json(self.old)['timezone'], 'Asia/Tokyo')
        self.assertFalse(os.path.exists(os.path.join(self.t.dir, 'config.json')))
        self.assertNotIn('two settings files', str(health._computer(self.t.paths, False)))

    def test_an_older_backup_restores(self):
        with tempfile.TemporaryDirectory() as out, tempfile.TemporaryDirectory() as new:
            made = backup.backup(self.t.paths, out, now=datetime(2026, 1, 5))
            with zipfile.ZipFile(made['path']) as z:
                self.assertIn('scripts/config.json', z.namelist())
                z.extractall(new)
            self.assertEqual(config.load(Paths(new)), config.load(self.t.paths))

    def test_gives_way_to_config_json_and_says_so(self):
        self.t.write('config.json', dict(CONFIG, timezone='Asia/Tokyo'))
        self.assertEqual(config.load(self.t.paths)['timezone'], 'Asia/Tokyo')
        self.assertIn('two settings files', str(health._computer(self.t.paths, False)))
