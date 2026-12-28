"""tl setup (ADR 0105): from an empty folder to a dashboard, with invented data from each kind of source."""
import contextlib, io, json, os, shlex, tempfile, unittest
from datetime import date, timedelta
from types import SimpleNamespace
from unittest import mock

from tests import test_garmin_export, test_trainingpeaks_export, test_whoop_export
from tests.helpers import TempRoot, activity, bundle, hold_today, strava_zip
from trainingload.analysis import runs, starting
from trainingload.athlete import config
from trainingload.cli import setup as cli, tl
from trainingload.cli.host import TerminalHost
from trainingload.ingestion import service
from trainingload.ops import setup
from trainingload.platform.errors import DataError
from trainingload.store import master

TODAY = date(2026, 12, 20)


def setUpModule():
    hold_today(TODAY)


def rides(weeks, hours=1.0, end=TODAY, **more):
    """A ride every other day for so many weeks up to end."""
    return [activity(f'garmin:{n}', f'{end - timedelta(days=2 * n)} 07:00:00', 'ride', hours, avg_hr=140, max_hr=180, **more) for n in range(weeks * 7 // 2)]


class Fresh(unittest.TestCase):
    """A data folder without settings."""
    def setUp(self):
        self.t = TempRoot()
        self.t.__enter__()
        self.addCleanup(self.t.__exit__)
        self.p = self.t.paths
        os.remove(self.p.config_file)

    def held(self, acts, **kw):
        service.ingest(self.p, self.t.write('b.json', bundle(acts, **kw)))
        return master.load(self.p)

    def path(self, name):
        return os.path.join(self.t.dir, name)


class Suggestions(Fresh):
    def test_the_baseline_is_the_hardest_twelve_weeks_and_the_goal_the_best_fitness(self):
        hard = rides(12, 2.0, TODAY - timedelta(days=200))
        easy = [dict(a, uid=a['uid'] + 'e', source_id=a['source_id'] + 'e') for a in rides(70, 0.5)]   # before it and after it
        s = starting.suggest(self.held(hard + easy), TODAY)
        bw = s['config']['baseline_window']
        end = date.fromisoformat(bw['end'])
        self.assertEqual((end - date.fromisoformat(bw['start'])).days, 83)
        self.assertLessEqual(abs((end - (TODAY - timedelta(days=200))).days), 2)
        self.assertGreater(s['config']['goal']['ctl'], s['ctl'] + 10)

    def test_only_what_no_source_gives_is_suggested(self):
        s = starting.suggest(self.held(rides(10)), TODAY)
        self.assertEqual(s['config']['thresholds'], {'lthr': 162, 'resting_hr': 55})   # 90% of 180, and a guess that says so
        self.assertIn('a guess', s['why']['resting_hr'])
        m = self.held(rides(11), thresholds=dict(lthr=171, resting_hr=47, ftp_w=255))
        self.assertEqual(starting.suggest(m, TODAY)['config']['thresholds'], {})

    def test_one_heart_rate_spike_does_not_set_the_threshold(self):
        acts = rides(10)
        acts[3]['max_hr'] = 219
        self.assertEqual(starting.suggest(self.held(acts), TODAY)['config']['thresholds']['lthr'], 162)

    def test_a_day_or_two_of_resting_heart_rate_is_enough(self):
        m = self.held(rides(10), rhr=[dict(date='2026-10-01', resting_hr=48), dict(date='2026-10-02', resting_hr=48)])
        s = starting.suggest(m, TODAY)
        self.assertEqual(s['config']['thresholds']['resting_hr'], 48)

    def test_a_power_estimate_is_kept_when_resting_heart_rate_is_short(self):
        self.held([dict(a, mean_max_power={'1200': 250}) for a in rides(10)], rhr=[dict(date='2026-01-05', resting_hr=48)])
        th = starting.suggest(master.load(self.t.paths), TODAY)['config']['thresholds']
        self.assertEqual((th['estimate'], th['resting_hr']), (['ftp_w'], 48))

    def test_a_maximum_too_low_to_be_one_is_not_used(self):
        self.held([dict(a, avg_hr=80, max_hr=95) for a in rides(10)])
        self.assertEqual(setup.propose(master.load(self.t.paths), TODAY)['config']['thresholds']['lthr'], starting.GUESS['lthr'])

    def test_with_nothing_lately_the_baseline_is_from_when_there_was(self):
        self.held(rides(20, end=TODAY - timedelta(days=1200)))
        span = starting.suggest(master.load(self.t.paths), TODAY)['config']['baseline_window']
        self.assertLess(span['start'], str(TODAY - timedelta(days=1200)))

    def test_answers_replace_suggestions_and_impossible_ones_are_refused(self):
        m = self.held(rides(10))
        s = setup.propose(m, TODAY, goal_ctl=70, baseline='2026-11-01..2026-11-30', lthr=165, resting_hr=50, ftp_w=230)
        c = s['config']
        self.assertEqual((c['goal']['ctl'], c['baseline_window']['start'], c['thresholds']['lthr'], c['thresholds']['history'][0]['ftp_w']),
                         (70, '2026-11-01', 165, 230))
        for bad in (dict(lthr=20), dict(ftp_w=5), dict(baseline='June'), dict(baseline='2026-11-30..2026-11-01')):
            with self.subTest(bad), self.assertRaises(DataError):
                setup.propose(m, TODAY, **bad)


def downloads(folder):
    """An export from each kind of source, as someone would have it: {what they choose in tl setup: its path}."""
    days = [str(TODAY - timedelta(days=n)) for n in range(2, 60, 3)]
    at = lambda name: os.path.join(folder, name)
    test_garmin_export.export(at("it's garmin.zip"), [test_garmin_export.summary(n, f'{d}T07:00:00') for n, d in enumerate(days, 1)])
    strava_zip(at('strava.zip'), [dict(id=1, date='Dec 1, 2026, 6:00:00 AM', type='Ride', elapsed=3600, metres=30000, hr=140)])
    with open(at('workouts.csv'), 'w', encoding='utf-8') as f:
        f.write(test_trainingpeaks_export.text([test_trainingpeaks_export.row(d, 'Run', 1, HeartRateAverage=140, HeartRateMax=175) for d in days]))
    test_whoop_export.export(at('whoop.zip'))
    os.mkdir(at('my rides'))
    with open(at('my rides/one.gpx'), 'w', encoding='utf-8') as f:
        points = ''.join(f'<trkpt lat="0" lon="{n / 1000}"><time>2026-12-01T07:{n:02d}:00Z</time></trkpt>' for n in range(40))
        f.write(f'<gpx xmlns="http://www.topografix.com/GPX/1/1"><trk><type>cycling</type><trkseg>{points}</trkseg></trk></gpx>')
    return {('1', '3'): at("it's garmin.zip"), ('2', '1'): at('strava.zip'), ('3',): at('workouts.csv'), ('4',): at('whoop.zip'), ('6',): at('my rides')}


class FromNothing(Fresh):
    def answer(self, *answers):
        """tl setup at a terminal with these answers; what it said."""
        out, left = io.StringIO(), list(answers)
        a = SimpleNamespace(json=False, apply=False, no_open=True, **dict.fromkeys(cli.ANSWERS))
        with mock.patch('builtins.input', lambda q='': left.pop(0)), mock.patch.object(cli.term, 'interactive', lambda: True), \
                mock.patch.object(cli.term, 'confirm', lambda q, default=False: {'': default, 'n': False}[left.pop(0)]):
            cli.cmd_setup(self.p, a, TerminalHost(out=out, open_browser=False, clipboard=False))
        self.assertEqual(left, [])
        return out.getvalue()

    def test_each_kind_of_source_ends_in_a_dashboard(self):
        with tempfile.TemporaryDirectory() as folder:
            for choices, path in downloads(folder).items():
                with self.subTest(os.path.basename(path)), TempRoot() as t:
                    self.p = t.paths
                    os.remove(self.p.config_file)
                    said = self.answer(*choices, path, '', '')
                    self.assertTrue(os.path.exists(self.p.dashboard_copy), said)
                    self.assertTrue(os.path.exists(path))   # their own file stays where it is
                    config.load(self.p)

    def test_without_data_nothing_is_written_and_it_can_be_run_again(self):
        self.assertIn('run tl setup again', self.answer('4', ''))
        self.assertFalse(config.exists(self.p))

    def test_answers_that_contradict_each_other_are_all_asked_again(self):
        self.held(rides(10))
        said = self.answer('', 'n', '', '100', '100', '', '', '', '165', '50', '', '', '')
        self.assertIn('must be well above', said)
        self.assertEqual({k: config.load(self.p)['thresholds'][k] for k in ('lthr', 'resting_hr')}, {'lthr': 165, 'resting_hr': 50})

    def test_settings_already_there_are_kept(self):
        self.held(rides(10))
        self.answer('', '')
        with open(self.p.config_file, encoding='utf-8') as f:
            before = f.read()
        self.assertIn('they stay as they are', self.answer(''))
        with open(self.p.config_file, encoding='utf-8') as f:
            self.assertEqual(f.read(), before)
        with self.assertRaises(DataError):
            setup.write(self.p, {})

    def test_an_agent_sees_the_settings_before_they_are_written(self):
        self.held(rides(10))

        def run(*args):
            out = io.StringIO()
            with mock.patch.dict(os.environ, TRAININGLOAD_ROOT=self.t.dir), contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                tl.main(['setup', '--json', '--no-open', *args])
            return json.loads(out.getvalue())
        r = run('--goal-ctl', '61')
        self.assertEqual((r['applied'], r['config']['goal']['ctl'], config.exists(self.p)), (False, 61, False))
        r = run('--goal-ctl', '61', '--apply')
        self.assertEqual((r['applied'], config.load(self.p)['goal']['ctl'], r['today']['goal_ctl']), (True, 61, 61))
        self.assertTrue(runs.latest_run(self.p))

    def test_dragged_paths_are_understood(self):
        name = self.path("my 'big' export.zip")
        open(name, 'w', encoding='utf-8').close()
        terminal = () if os.name == 'nt' else (shlex.quote(name), name.replace(' ', '\\ ').replace("'", "\\'"))
        for said in (name, f'"{name}"', *terminal):
            with self.subTest(said):
                self.assertEqual(cli.paths_in(said), [name])
        self.assertEqual(cli.paths_in('/no/such file'), [])
        two = [self.path('a 1.fit'), self.path('b.fit')]
        for p in two:
            open(p, 'w', encoding='utf-8').close()
        self.assertEqual(cli.paths_in(' '.join(f'"{p}"' for p in two)), two)


if __name__ == '__main__':
    unittest.main()
