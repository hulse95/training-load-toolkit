"""The tl command and the connectors it drives, with a fake host (no clipboard, browser or real waiting)."""
import types, contextlib, io, json, os, shutil, tempfile, time, unittest
from unittest import mock

from tests.helpers import CONFIG, TempRoot, activity, bundle
from trainingload import connectors
from trainingload.cli import pull, tl
from trainingload.cli.host import TerminalHost, open_file
from trainingload.cli import ingest as ingest_cli
from trainingload.connectors import garmin, inbox
from trainingload.ingestion import service
from trainingload.athlete import config, config_checks
from trainingload.platform.errors import DataError, ToolkitError
from trainingload.store import extracts
from trainingload.web import refresh


def files_json(path):
    with open(path, encoding='utf-8') as f:
        return json.load(f)


class FakeHost:
    """Records what a connector asks for; wait_for_file hands back `arrives` (or None, as on a timeout)."""

    def __init__(self, arrives=None):
        self.said, self.copied, self.opened, self.arrives, self.waited = [], [], [], arrives, []

    def say(self, message):
        self.said.append(message)

    def copy(self, text):
        self.copied.append(text)
        return True

    def open_url(self, url):
        self.opened.append(url)
        return True

    def wait_for_file(self, folder, pattern, after, timeout):
        self.waited.append((folder, pattern, timeout))
        return self.arrives

    def text(self):
        return '\n'.join(self.said)


def garmin_bundle(path, acts=1):
    """A minimal garmin_pull.js bundle (raw schema 1)."""
    raw = {'schema': 1, 'meta': {'source': 'Garmin Connect web API via logged-in browser session',
                                 'pulled_at': '2026-03-01T08:00:00.000Z', 'mode': 'incremental', 'n_activities': acts},
           'activities': [{'activityId': 100 + i, 'startTimeLocal': f'2026-02-0{i + 1} 07:00:00',
                           'startTimeGMT': f'2026-02-0{i + 1} 06:00:00', 'activityType': {'typeKey': 'cycling'},
                           'duration': 3600.0} for i in range(acts)],
           'hrv': [], 'rhr': [], 'sleep': [], 'profile': None}
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(raw, f)
    return path


class Registry(unittest.TestCase):
    def test_every_connector_declares_the_contract(self):
        for key, m in connectors.CONNECTORS.items():
            with self.subTest(key):
                self.assertEqual(m.KEY, key)
                self.assertIn(m.KIND, connectors.KINDS)
                self.assertTrue(m.NAME and m.SUMMARY)
                self.assertTrue(callable(m.pull))
        self.assertTrue(set(connectors.DEFAULT_REFRESH) <= set(connectors.CONNECTORS))

    def test_only_a_connector_that_says_so_is_for_a_hosted_service(self):
        self.assertEqual(connectors.for_cloud(), ['inbox'])   # a change here needs the service's terms read (ADR 0048)
        for key, m in connectors.CONNECTORS.items():
            self.assertTrue(m.TERMS, key)
        silent = types.SimpleNamespace(KEY='new', NAME='New', KIND='api', SUMMARY='x')
        with mock.patch.dict(connectors.CONNECTORS, {'new': silent}):
            self.assertNotIn('new', connectors.for_cloud())

    def test_unknown_connector_is_a_clear_error(self):
        with self.assertRaisesRegex(ToolkitError, 'No connector "polar"'):
            connectors.get('polar')

    def test_config_connectors_shape_is_validated(self):
        ok = {**config.DEFAULTS, **CONFIG, 'connectors': {'refresh': ['inbox'], 'garmin': {'downloads': '~/Dl'}}}
        self.assertEqual(config_checks.validate(ok), [])
        bad = {**ok, 'connectors': {'refresh': 'garmin', 'garmin': 'x'}}
        self.assertEqual(len(config_checks.validate(bad)), 2)


class GarminConnector(unittest.TestCase):
    def setUp(self):
        self.dl = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dl)

    def ctx(self, host, window=None):
        return connectors.Context(paths=None, host=host, settings={'downloads': self.dl},
                                  window=window or {'mode': 'incremental', 'since': '2026-02-01', 'hrv_since': '2026-02-20',
                                                    'rhr_since': '2026-02-20', 'sleep_since': '2026-02-20'})

    def test_script_has_the_window_filled_in(self):
        js = garmin.script({'since': '2026-02-01', 'hrv_since': '2026-02-20', 'rhr_since': '2026-02-21', 'sleep_since': '2026-02-22'})
        for line in ("const SINCE = '2026-02-01';", "const HRV_SINCE = '2026-02-20';",
                     "const RHR_SINCE = '2026-02-21';", "const SLEEP_SINCE = '2026-02-22';"):
            self.assertIn(line, js)

    def test_first_pull_leaves_since_open_for_full_history(self):
        js = garmin.script({'mode': 'full', 'since': None, 'hrv_since': '2025-01-01', 'rhr_since': '2016-01-01', 'sleep_since': '2024-01-01'})
        self.assertIn("const SINCE = '__SINCE__';", js)   # the script reads an unfilled placeholder as "full"

    def test_pull_copies_opens_waits_and_returns_the_bundle(self):
        path = os.path.join(self.dl, 'garmin_bundle_2026-03-01T08-00-00.json')
        host = FakeHost(arrives=path)
        [p] = garmin.pull(self.ctx(host))
        self.assertEqual((p.path, p.adapter, p.remove_after_ingest, p.note), (path, 'garmin', True, ''))
        self.assertIn("const SINCE = '2026-02-01';", host.copied[0])
        self.assertEqual(host.opened, [garmin.URL])
        self.assertEqual(host.waited[0][:2], (self.dl, 'garmin_bundle_*.json'))
        self.assertIn('everything since 2026-02-01', host.text())

    def test_partial_download_is_flagged(self):
        [p] = garmin.pull(self.ctx(FakeHost(arrives=os.path.join(self.dl, 'garmin_bundle_x_PARTIAL.json'))))
        self.assertIn('partial', p.note)

    def test_nothing_arrives(self):
        with self.assertRaisesRegex(DataError, 'No Garmin bundle arrived'):
            garmin.pull(self.ctx(FakeHost(arrives=None)))

    def test_missing_downloads_folder(self):
        ctx = self.ctx(FakeHost())
        ctx.settings = {'downloads': os.path.join(self.dl, 'nope')}
        with self.assertRaisesRegex(DataError, 'Downloads folder not found'):
            garmin.pull(ctx)


class InboxConnector(unittest.TestCase):
    def test_oldest_first_skipping_hidden_and_unfinished_downloads(self):
        with TempRoot() as r:
            os.makedirs(r.paths.inbox)
            for i, n in enumerate(['b.json', 'a.fit', '.DS_Store', 'c.zip.crdownload']):
                p = os.path.join(r.paths.inbox, n)
                open(p, 'w', encoding='utf-8').close()
                os.utime(p, (1000 + i, 1000 + i))
            got = inbox.pull(connectors.Context(r.paths, {}, {}, FakeHost()))
            self.assertEqual([os.path.basename(p.path) for p in got], ['b.json', 'a.fit'])


class HostWaitsForCompleteFiles(unittest.TestCase):
    def test_returns_a_new_file_once_its_size_is_stable_and_ignores_older_ones(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        old = os.path.join(d, 'garmin_bundle_old.json')
        with open(old, 'w', encoding='utf-8') as f:
            f.write('{}')
        os.utime(old, (1000, 1000))
        new = os.path.join(d, 'garmin_bundle_new.json')
        with open(new, 'w', encoding='utf-8') as f:
            f.write('{"x": 1}')
        host = TerminalHost(out=io.StringIO(), poll=0.01)
        self.assertEqual(host.wait_for_file(d, 'garmin_bundle_*.json', after=time.time() - 60, timeout=2), new)

    def test_hands_off_host_touches_nothing_on_screen(self):
        h = TerminalHost(out=io.StringIO(), open_browser=False, clipboard=False)
        with mock.patch('subprocess.run') as run, mock.patch('webbrowser.open') as web:
            self.assertFalse(h.copy('x'))
            self.assertFalse(h.open_url('https://example.com'))
        run.assert_not_called(); web.assert_not_called()
        self.assertIn('Open https://example.com', h.out.getvalue())

    def test_the_suite_never_opens_a_file_on_screen(self):
        with mock.patch('subprocess.run') as run, mock.patch('webbrowser.open') as web:
            self.assertFalse(open_file('dashboard.html'))
        run.assert_not_called(); web.assert_not_called()

    def test_no_open_gives_main_a_hands_off_host(self):
        with TempRoot() as r, mock.patch.dict(os.environ, {'TRAININGLOAD_ROOT': r.dir}), \
                mock.patch.object(tl, 'TerminalHost', wraps=TerminalHost) as made:
            with contextlib.redirect_stdout(io.StringIO()):
                tl.main(['pull', 'garmin', '--print-script', '--no-open'])
        self.assertEqual((made.call_args.kwargs['open_browser'], made.call_args.kwargs['clipboard']), (False, False))

    def test_timeout_returns_none(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        host = TerminalHost(out=io.StringIO(), poll=0.01)
        self.assertIsNone(host.wait_for_file(d, '*.json', after=0, timeout=0.05))


class MergeSummary(unittest.TestCase):
    def test_words(self):
        self.assertEqual(ingest_cli.merge_summary({'activities_new': 2, 'activities_unchanged': 1, 'hrv_rows_written': 3}),
                         '2 new activities, 3 HRV nights (1 activity unchanged)')
        self.assertEqual(ingest_cli.merge_summary({'activities_unchanged': 2}), 'nothing new (2 activities already held)')


class LegacyManifest(unittest.TestCase):
    def test_entries_from_before_schema_2_count_as_garmin(self):
        self.assertEqual(service.source_of({'source': 'Garmin Connect web API via logged-in browser session'}), 'garmin')
        self.assertEqual(service.source_of({'source': 'strava', 'adapter': 'strava_export'}), 'strava')


CFG = {**CONFIG, 'thresholds': {**CONFIG.get('thresholds', {}), 'ftp_override_w': 250}}   # the test data carries no FTP


class Refresh(unittest.TestCase):
    """tl refresh end to end, on a temporary root, with the inbox and a faked Garmin pull."""

    def run_tl(self, root, argv, host):
        with mock.patch.dict(os.environ, {'TRAININGLOAD_ROOT': root.dir}):
            tl.main(argv, host=host)

    def drop(self, root, name, obj):
        os.makedirs(root.paths.inbox, exist_ok=True)
        p = os.path.join(root.paths.inbox, name)
        with open(p, 'w', encoding='utf-8') as f:
            json.dump(obj, f)
        return p

    def test_inbox_files_are_ingested_analysed_and_removed(self):
        with TempRoot(CFG) as r:
            self.drop(r, 'a.json', bundle([activity('strava:1', '2026-02-01 07:00:00')], source='strava'))
            host = FakeHost()
            self.run_tl(r, ['refresh', '--source', 'inbox', '--no-open'], host)
            self.assertEqual(os.listdir(r.paths.inbox), [])
            self.assertEqual(len(extracts.load_manifest(r.paths)['extracts']), 1)
            self.assertEqual(len(os.listdir(r.paths.runs)), 1)
            self.assertIn('Readiness:', host.text())
            # again, with nothing new: no second run for the same day
            host2 = FakeHost()
            self.run_tl(r, ['refresh', '--source', 'inbox', '--no-open'], host2)
            self.assertEqual(len(os.listdir(r.paths.runs)), 1)
            self.assertIn('today is already analysed', host2.text())

    def test_a_browser_pull_is_only_waited_for_by_those_who_use_it(self):
        def pulled(source=None, argv=(), cfg=CFG):   # which connectors a refresh pulls from, and what it says
            with TempRoot(cfg) as r, mock.patch.object(garmin, 'method', return_value='browser'), \
                    mock.patch.object(pull, 'pull_and_ingest', return_value=[]) as got:
                for s in source or ():
                    service.ingest(r.paths, r.write(f'{s}.json', bundle([activity(f'{s}:1', '2026-02-01 07:00:00')], source=s)))
                host = FakeHost()
                try:
                    self.run_tl(r, ['refresh', '--no-open', *argv], host)
                except (ToolkitError, SystemExit):   # nothing at all to analyse yet
                    self.assertFalse(source)
                return 'garmin' in [c.args[2] for c in got.call_args_list], host.text()
        went, said = pulled(['whoop'])
        self.assertFalse(went)
        self.assertIn('none of your data is from Garmin Connect. To start using it: tl pull garmin', said)
        for case in (dict(), dict(source=['manual']), dict(source=['whoop', 'garmin']),      # a first refresh; one who uses it
                     dict(source=['whoop'], argv=['--source', 'garmin']),                    # asked for by name
                     dict(source=['whoop'], cfg={**CFG, 'connectors': {'refresh': ['garmin']}}),
                     dict(source=['whoop'], cfg={**CFG, 'connectors': {'garmin': {'method': 'browser'}}})):
            with self.subTest(case=str(case)[:80]):
                self.assertTrue(pulled(**case)[0])

    def test_from_the_dashboard_it_never_waits_for_a_browser(self):
        with TempRoot(CFG) as r, mock.patch.object(garmin, 'method', return_value='browser'):
            self.drop(r, 'g.json', bundle([activity('garmin:9', '2026-01-20 07:00:00')]))
            self.drop(r, 'a.json', bundle([activity('strava:1', '2026-02-01 07:00:00')], source='strava'))
            lines = []
            got = pull.from_dashboard(r.paths, refresh.Host(lines.append))
            by = {x['name']: x for x in got['sources']}
            self.assertEqual(sorted(by), ['Garmin Connect', 'Inbox folder'])      # one not set up isn't mentioned
            self.assertIn('your own browser', by['Garmin Connect']['skipped'])
            self.assertEqual(by['Inbox folder']['came'], ['1 new activity'] * 2)
            self.assertTrue(got['analysed'] and got['readiness'] and lines)
            self.assertFalse(pull.from_dashboard(r.paths, refresh.Host(lines.append))['analysed'])   # nothing new

    def test_from_the_dashboard_one_failure_does_not_hide_the_rest(self):
        with TempRoot(CFG) as r, mock.patch.object(pull, 'pull_and_ingest', side_effect=ToolkitError('No answer')), \
                mock.patch.object(garmin, 'method', return_value='api'):
            service.ingest(r.paths, r.write('b.json', bundle([activity('strava:1', '2026-02-01 07:00:00')], source='strava')))
            got = pull.from_dashboard(r.paths, refresh.Host(lambda m: None))
            self.assertEqual([(x['ok'], x['error']) for x in got['sources']], [(False, 'No answer')] * 2)
            self.assertTrue(got['analysed'])

    def test_a_bad_inbox_file_stays_and_the_rest_are_ingested(self):
        with TempRoot(CFG) as r:
            bad = self.drop(r, 'bad.json', {'hello': 'world'})
            os.utime(bad, (1000, 1000))
            self.drop(r, 'good.json', bundle([activity('strava:1', '2026-02-01 07:00:00')], source='strava'))
            host = FakeHost()
            self.run_tl(r, ['refresh', '--source', 'inbox', '--no-open'], host)
            self.assertEqual(os.listdir(r.paths.inbox), ['bad.json'])
            self.assertIn('Skipped bad.json (left in place)', host.text())
            self.assertEqual(len(extracts.load_manifest(r.paths)['extracts']), 1)

    def test_garmin_pull_is_ingested_and_the_download_removed(self):
        with TempRoot() as r:
            dl = tempfile.mkdtemp()
            self.addCleanup(shutil.rmtree, dl)
            r.write('config.json', {**CFG, 'connectors': {'garmin': {'downloads': dl}}})
            path = garmin_bundle(os.path.join(dl, 'garmin_bundle_2026-03-01T08-00-00.json'), acts=2)
            host = FakeHost(arrives=path)
            self.run_tl(r, ['refresh', '--source', 'garmin', '--no-open'], host)
            self.assertFalse(os.path.exists(path))
            self.assertIn('2 new activities', host.text())
            self.assertEqual(len(os.listdir(r.paths.runs)), 1)

    def test_a_failed_connector_still_analyses_the_rest_then_reports(self):
        with TempRoot() as r:
            dl = tempfile.mkdtemp()
            self.addCleanup(shutil.rmtree, dl)
            r.write('config.json', {**CFG, 'connectors': {'garmin': {'downloads': dl}}})
            self.drop(r, 'a.json', bundle([activity('strava:1', '2026-02-01 07:00:00')], source='strava'))
            host = FakeHost(arrives=None)   # the Garmin download never arrives
            with self.assertRaisesRegex(ToolkitError, 'garmin failed'):
                self.run_tl(r, ['refresh', '--no-open'], host)
            self.assertEqual(len(os.listdir(r.paths.runs)), 1)
            self.assertIn('No Garmin bundle arrived', host.text())

    def test_full_window_asks_for_everything_again(self):
        with TempRoot(CFG) as r:
            self.drop(r, 'a.json', bundle([activity('garmin:1', '2026-02-01 07:00:00')]))
            self.run_tl(r, ['pull', 'inbox'], FakeHost())
            self.assertEqual(service.window(r.paths, 'garmin')['mode'], 'incremental')
            w = service.window(r.paths, 'garmin', full=True)
            self.assertEqual((w['mode'], w['since']), ('full', None))

    def test_print_script_for_agents(self):
        with TempRoot() as r:
            host = FakeHost()
            self.run_tl(r, ['pull', 'garmin', '--print-script'], host)
            self.assertIn('window.__garminPull', host.text())
            self.assertEqual(host.copied, [])

    def test_without_a_clipboard_garmin_points_to_print_script(self):
        with TempRoot() as r:
            dl = tempfile.mkdtemp()
            self.addCleanup(shutil.rmtree, dl)
            host = FakeHost(arrives=None)
            host.copy = lambda text: False
            r.write('config.json', {**CFG, 'connectors': {'garmin': {'downloads': dl}}})
            with self.assertRaises(ToolkitError):
                self.run_tl(r, ['pull', 'garmin', '--no-open'], host)
            self.assertIn('tl pull garmin --print-script', host.text())

    def json_of(self, root, argv):
        out, host = io.StringIO(), FakeHost()
        with contextlib.redirect_stdout(out):
            try:
                self.run_tl(root, argv, host)
            except ToolkitError:
                pass
        return json.loads(out.getvalue()), host

    def test_refresh_json_is_the_only_stdout_and_says_what_happened(self):
        with TempRoot(CFG) as r:
            self.drop(r, 'a.json', bundle([activity('strava:1', '2026-02-01 07:00:00')], source='strava'))
            d, host = self.json_of(r, ['refresh', '--source', 'inbox', '--no-open', '--json'])
            self.assertTrue(d['ok'] and d['analysed'])
            [ing] = d['connectors']['inbox']['ingested']
            self.assertEqual((ing['file'], ing['merge']['activities_new']), ('a.json', 1))
            self.assertIn(d['today']['readiness']['level'], ('neutral', 'good', 'warning', 'serious'))
            self.assertIn('ctl', d['today'])
            self.assertIn('Readiness:', host.text())   # the human lines still went to the host

    def test_plan_json_is_the_only_stdout_and_describes_the_plan(self):
        from datetime import date, timedelta
        from trainingload.plan import build as plan_build
        with TempRoot(CFG) as r:
            self.drop(r, 'a.json', bundle([activity('strava:1', '2026-02-01 07:00:00')], source='strava'))
            self.json_of(r, ['refresh', '--source', 'inbox', '--no-open', '--json'])   # a run to plan from
            monday = date.today() + timedelta(days=7 - date.today().weekday())   # next Monday
            folder = os.path.join(r.paths.plans, f'{date.today():%Y_%m_%d} plan')
            os.makedirs(folder)
            r.write(os.path.relpath(os.path.join(folder, 'plan.json'), r.dir), {'start': str(monday), 'sport': 'bike'})
            rows = 'week,phase,day,session,hours,planned_tss\n1,Base,Tue,Z2,1.5,75\n2,Base,Sat,Long,3,150\n'
            with open(os.path.join(folder, 'sessions.csv'), 'w', encoding='utf-8') as f:
                f.write(rows)
            d, host = self.json_of(r, ['plan', folder, '--no-open', '--json'])
            self.assertTrue(d['ok'])
            self.assertEqual(d['plan_version'], plan_build.PLAN_VERSION)
            self.assertEqual((d['start'], d['gap_days']), (str(monday), (monday - date.today()).days - 1))
            self.assertEqual([(w['week'], w['tss']) for w in d['weeks']], [(1, 75), (2, 150)])
            self.assertEqual(files_json(os.path.join(folder, 'plan_meta.json'))['weeks'], d['weeks'])
            self.assertIn('Readiness:', host.text())   # the dashboard's lines went to the host, not stdout
            with open(os.path.join(folder, 'sessions.csv'), 'a', encoding='utf-8') as f:
                f.write('2,Base,Sat,Strength,0.5,20\n')   # a second row for the same day
            d, _ = self.json_of(r, ['plan', folder, '--no-open', '--json'])
            self.assertFalse(d['ok'])
            self.assertIn('line 4: week 2 Sat already has a session (line 3)', d['error'])

    def test_refresh_json_reports_a_failed_connector(self):
        with TempRoot() as r:
            dl = tempfile.mkdtemp()
            self.addCleanup(shutil.rmtree, dl)
            r.write('config.json', {**CFG, 'connectors': {'garmin': {'downloads': dl}}})
            self.drop(r, 'a.json', bundle([activity('strava:1', '2026-02-01 07:00:00')], source='strava'))
            d, _ = self.json_of(r, ['refresh', '--no-open', '--json'])
            self.assertFalse(d['ok'])
            self.assertFalse(d['connectors']['garmin']['ok'])
            self.assertIn('No Garmin bundle arrived', d['connectors']['garmin']['error'])
            self.assertTrue(d['connectors']['inbox']['ok'])

    def test_refresh_json_still_prints_when_there_is_nothing_to_analyse(self):
        with TempRoot(CFG) as r:
            d, host = self.json_of(r, ['refresh', '--source', 'inbox', '--no-open', '--json'])
            self.assertFalse(d['ok'])
            self.assertIn('No data yet', d['error'])
            self.assertIsNone(d['today'])

    def test_status_json(self):
        with TempRoot(CFG) as r:
            d, _ = self.json_of(r, ['status', '--json'])
            self.assertEqual((d['sources'], d['latest_analysis']), ({}, None))
            self.assertTrue(d['next'].startswith('tl setup'))
            self.drop(r, 'a.json', bundle([activity('strava:1', '2026-02-01 07:00:00')], source='strava'))
            self.run_tl(r, ['refresh', '--source', 'inbox', '--no-open'], FakeHost())
            d, _ = self.json_of(r, ['status', '--json'])
            self.assertEqual(d['sources']['strava']['activities'], 1)
            self.assertEqual(d['sources']['strava']['days_since_pull'], 0)
            self.assertEqual(d['deleted_at_source'], 0)
            self.assertIsNotNone(d['latest_analysis']['readiness']['verdict'])

    def test_status_reports_and_changes_nothing(self):
        with TempRoot() as r:
            host = FakeHost()
            self.run_tl(r, ['status'], host)
            self.assertIn('Nothing ingested yet', host.text())
            self.assertFalse(os.path.exists(r.paths.inbox))


if __name__ == '__main__':
    unittest.main()
