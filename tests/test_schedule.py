"""tl schedule: the daily refresh. launchd, systemd, the Task Scheduler, notifications and the network are stood in for; nothing of this computer's is touched."""
import io, json, os, plistlib, subprocess, tempfile, unittest
from contextlib import redirect_stdout
from datetime import datetime
from types import SimpleNamespace
from unittest import mock
from xml.etree import ElementTree

from tests.helpers import CONFIG, TempRoot, has_mode
from trainingload.cli import schedule, schedulers, tl
from trainingload.cli.host import TerminalHost
from trainingload.platform import files
from trainingload.platform.errors import DataError, ToolkitError


class Base(unittest.TestCase):
    def setUp(self):
        self.t = TempRoot(CONFIG)
        self.t.__enter__()
        self.addCleanup(self.t.__exit__)
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home, self.p = home.name, self.t.paths
        self.now = datetime(2026, 3, 10, 8, 0)
        self.launchctl = mock.Mock(return_value=(0, 'state = running'))
        self.told = mock.Mock()
        self.plist = os.path.join(home.name, 'agents', 'job.plist')
        for target, name, new in ((schedulers, 'this', schedulers.Launchd),
                                  (schedulers.Launchd, 'path', lambda s: self.plist),
                                  (schedulers.Launchd, 'log_path', lambda s: os.path.join(home.name, 'logs', 'tl.log')),
                                  (schedulers.Launchd, '_domain', lambda s: 'gui/1'),
                                  (schedulers.Launchd, '_launchctl', lambda s, *a: self.launchctl(*a)), (schedule, 'notify', self.told),
                                  (schedule.time, 'sleep', lambda s: None),
                                  (schedule.clock, 'now', lambda: self.now), (schedule.pull, 'refreshable', lambda cfg: {'garmin'}),
                                  (schedule.pull, 'connector_notes', lambda: {}),
                                  (schedule.connectors, 'unattended', lambda k, settings=None: True)):
            m = mock.patch.object(target, name, new)
            m.start()
            self.addCleanup(m.stop)

    def tl(self, *argv):
        out = io.StringIO()
        with mock.patch.object(tl.paths_mod, 'default', return_value=self.p), redirect_stdout(out):
            tl.main(['schedule', *argv, '--json'], TerminalHost(out=io.StringIO(), open_browser=False, clipboard=False))
        return json.loads(out.getvalue())


class OnAndOff(Base):
    def test_nothing_is_written_without_a_yes(self):
        r = self.tl('on')
        self.assertFalse(r['applied'])
        self.assertIn('08:00', r['summary'])
        self.assertFalse(os.path.exists(self.plist))
        self.launchctl.assert_not_called()

    def test_on_writes_a_private_job_for_this_data_folder(self):
        self.assertTrue(self.tl('on', '--at', '6:45', '--apply')['applied'])
        with open(self.plist, 'rb') as f:
            job = plistlib.load(f)
        self.assertEqual(job['StartCalendarInterval'], dict(Hour=6, Minute=45))
        self.assertEqual(job['ProgramArguments'][-2:], ['schedule', 'run'])
        self.assertEqual(job['EnvironmentVariables'], dict(TRAININGLOAD_ROOT=os.path.abspath(self.p.root)))
        self.assertFalse(job['RunAtLoad'])
        self.assertTrue(has_mode(self.plist, 0o600))
        self.assertEqual((self.tl()['on'], self.tl()['at']), (True, '06:45'))
        self.assertIn('06:45', self.tl('on')['summary'])   # the time stays unless another is given

    def test_off_removes_it(self):
        self.tl('on', '--apply')
        self.launchctl.side_effect = lambda *a: (113, 'not found') if a[0] == 'print' else (0, '')
        self.assertTrue(self.tl('off', '--apply')['applied'])
        self.assertFalse(os.path.exists(self.plist))
        self.assertFalse(self.tl('off', '--apply')['applied'])

    def test_a_job_macos_refuses_leaves_things_as_they_were(self):
        self.launchctl.side_effect = lambda *a: (5, 'Input/output error') if a[0] == 'bootstrap' else (0, '')
        with self.assertRaisesRegex(ToolkitError, 'did not accept'):
            self.tl('on', '--apply')
        self.assertFalse(os.path.exists(self.plist))

    def test_a_job_of_another_data_folder_is_not_ours(self):
        self.tl('on', '--apply')
        with TempRoot(CONFIG) as other:
            self.assertIsNone(schedule.current(other.paths))
            self.assertEqual(schedule.health(other.paths), [])
            warned = schedule._proposal(other.paths, SimpleNamespace(action='on', at=None))[2]
        self.assertIn('another data folder', warned[0])

    def test_it_says_when_nothing_can_be_fetched_alone(self):
        with mock.patch.object(schedule.connectors, 'unattended', lambda k, settings=None: False):
            self.assertIn('tl connect garmin', self.tl('on')['warnings'][0])

    def test_a_wrong_time_or_option_is_refused(self):
        for argv in (('on', '--at', '25:00'), ('on', '--at', '8'), ('off', '--at', '08:00')):
            with self.subTest(argv=argv), redirect_stdout(io.StringIO()), self.assertRaises(DataError):
                self.tl(*argv)


class Run(Base):
    def go(self, *reports):
        """Run it with fetch() giving these reports in turn. Returns the fetches' keys."""
        asked, reports, self.waits = [], iter(reports), []

        def fetch(p, cfg, keys, chosen, host, unattended=False):
            self.assertTrue(unattended)
            asked.append(list(keys))
            r = next(reports)
            return 0, [k for k, v in r.items() if not v['ok']], r
        self.out = io.StringIO()
        with mock.patch.object(schedule.pull, 'fetch', fetch), mock.patch.object(schedule.pull, 'analyse_if_needed') as self.analysed:
            schedule.run(self.p, TerminalHost(out=self.out, open_browser=False, clipboard=False), sleep=self.waits.append)
        return asked

    def last(self):
        return schedule.facts(self.p)['last']

    def test_a_good_run_is_silent(self):
        self.assertEqual(len(self.go({'garmin': dict(ok=True)})), 1)
        self.told.assert_not_called()
        self.assertTrue(self.last()['ok'])
        self.analysed.assert_called_once()

    def test_no_network_yet_is_tried_again_for_what_failed_only(self):
        down = dict(ok=False, code='unreachable', error='Could not reach Garmin')
        asked = self.go({'inbox': dict(ok=True), 'garmin': down}, {'garmin': dict(ok=True)})
        self.assertEqual(asked[1:], [['garmin']])
        self.assertEqual(self.waits, [schedule.RETRY_S])
        self.told.assert_not_called()

    def test_a_refused_key_is_told_at_once_and_the_rest_is_analysed(self):
        self.tl('on', '--apply')
        asked = self.go({'garmin': dict(ok=False, code='needs_connect', error='Garmin refused the API key')})
        self.assertEqual((len(asked), self.waits), (1, []))
        self.assertIn('refused the API key', self.told.call_args.args[0])
        self.analysed.assert_called_once()
        self.assertFalse(self.last()['ok'])
        self.assertIn('refused', schedule.health(self.p)[0]['message'])

    def test_a_crash_is_recorded_and_told(self):
        with mock.patch.object(schedule, '_refresh', side_effect=RuntimeError('x')), self.assertRaises(RuntimeError):
            schedule.run(self.p, mock.Mock())
        self.assertFalse(self.last()['ok'])
        self.told.assert_called_once()

    def test_a_key_about_to_expire_is_told_every_few_days(self):
        note = {'garmin': ('warn', 'the Garmin API key expires on 2026-03-18', 'fix')}
        with mock.patch.object(schedule.pull, 'connector_notes', lambda: note):
            for day, times in ((10, 1), (11, 1), (13, 2)):
                self.now = datetime(2026, 3, day, 8, 0)
                self.go({'garmin': dict(ok=True)})
                self.assertEqual(self.told.call_count, times, day)

    def test_status_says_when_it_has_stopped_running(self):
        self.tl('on', '--apply')
        self.assertEqual(schedule.health(self.p), [])
        self.now = datetime(2026, 3, 12, 9, 0)
        self.assertIn('not run for 2 days', schedule.health(self.p)[0]['message'])
        self.go({'garmin': dict(ok=True)})
        self.assertEqual(schedule.health(self.p), [])


class Test(Base):
    def test_it_is_run_by_macos_and_its_outcome_reported(self):
        self.tl('on', '--apply')

        def launchctl(*args):
            if args[0] == 'kickstart':
                schedule._keep(self.p, last=dict(at='2026-03-10T08:00:05', ok=True, message=None))
            return 0, 'state = running'
        self.launchctl.side_effect = launchctl
        self.assertTrue(self.tl('test')['last']['ok'])

    def test_a_job_that_cannot_read_its_folder_says_why(self):
        self.tl('on', '--apply')
        with open(schedule.log_path(), 'w', encoding='utf-8') as f:
            f.write('old line\n')

        def launchctl(*args):
            if args[0] == 'kickstart':
                with open(schedule.log_path(), 'a', encoding='utf-8') as f:
                    f.write("can't open file: [Errno 1] Operation not permitted\n")
            return 0, 'state = not running'
        self.launchctl.side_effect = launchctl
        with redirect_stdout(io.StringIO()), self.assertRaisesRegex(ToolkitError, 'Errno 1.*Privacy & Security'):
            self.tl('test')

    def test_off_there_is_nothing_to_test(self):
        with redirect_stdout(io.StringIO()), self.assertRaisesRegex(DataError, 'is off'):
            self.tl('test')


class Elsewhere(unittest.TestCase):
    """What systemd and the Task Scheduler are given. CI has each of them run a job (tests/test_schedulers_live.py)."""
    ROOT = os.path.join(os.sep, 'my data', '100% "x"')

    def setUp(self):
        self.home = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(mock.patch.dict(os.environ, XDG_CONFIG_HOME=self.home, XDG_STATE_HOME=self.home, LOCALAPPDATA=self.home))
        self.enterContext(mock.patch.object(schedulers.shutil, 'which', lambda x: x))
        self.enterContext(mock.patch.object(schedulers.windows, 'account', lambda: 'S-1-5-21-1-2-3-1001'))
        self.asked, self.refuse = [], ()

    def ran(self, args, **kw):
        self.asked.append(args)
        bad = any(r in args for r in self.refuse)
        return subprocess.CompletedProcess(args, int(bad), '', 'no' if bad else '')

    def systemd(self):
        self.enterContext(mock.patch.object(schedulers.subprocess, 'run', self.ran))
        return schedulers.Systemd()

    def test_systemd_on_off_and_what_it_is_told(self):
        s = self.systemd()
        self.assertIsNone(s.installed())
        s.turn_on(self.ROOT, '06:45')
        self.assertEqual(s.installed(), dict(root=self.ROOT, at='06:45'))
        with open(s._unit('timer'), encoding='utf-8') as f:
            self.assertRegex(f.read(), r'OnCalendar=\*-\*-\* 06:45:00\nPersistent=true')
        with open(s._unit('service'), encoding='utf-8') as f:
            text = f.read()
        self.assertIn('100%% \\"x\\""', text)
        self.assertIn('"schedule" "run"', text)
        self.assertTrue(has_mode(s._unit('service'), 0o600))
        s.turn_off()
        self.assertEqual([s.installed(), os.path.exists(s._unit('service'))], [None, False])

    def test_a_job_systemd_refuses_leaves_the_one_there_was(self):
        s = self.systemd()
        s.turn_on(self.ROOT, '06:45')
        self.refuse = ('enable',)
        with self.assertRaisesRegex(ToolkitError, 'did not accept'):
            s.turn_on(self.ROOT, '09:00')
        self.assertEqual(s.installed()['at'], '06:45')
        self.refuse = ('disable',)
        with self.assertRaisesRegex(ToolkitError, 'did not stop'):
            s.turn_off()
        self.assertTrue(s.installed())

    def test_without_systemd_it_says_what_to_do(self):
        s = self.systemd()
        self.refuse = ('show-environment',)
        with self.assertRaisesRegex(DataError, 'cron'):
            s.turn_on(self.ROOT, '06:45')
        self.assertIsNone(s.installed())

    def test_the_task_windows_is_given(self):
        t, specs = schedulers.TaskScheduler(), []

        def run(args, **kw):
            if '/create' in args:
                specs.append(ElementTree.fromstring(files.read_bytes(args[args.index('/xml') + 1])))
            return subprocess.CompletedProcess(args, 0, files.read_bytes(t.log_path()).decode('utf-16') if '/query' in args else '', '')
        with mock.patch.object(schedulers.windows, 'run', run):
            t.turn_on(self.ROOT, '06:45')
            find = lambda tag: specs[0].find('.//{*}' + tag).text
            self.assertEqual([find('StartBoundary')[-8:], find('StartWhenAvailable'), find('LogonType'), find('UserId')],
                             ['06:45:00', 'true', 'InteractiveToken', 'S-1-5-21-1-2-3-1001'])
            self.assertIn('-m trainingload.cli.scheduled', find('Arguments'))
            self.assertEqual(os.listdir(os.path.dirname(t.log_path())), [])   # the file it was read from is gone
            with open(t.log_path(), 'wb') as f:
                f.write(t._xml(self.ROOT, '06:45').encode('utf-16'))   # what a query answers
            self.assertEqual(t.installed(), dict(root=self.ROOT, at='06:45'))

    def test_the_task_runs_the_refresh_for_its_folder_and_logs_what_it_says(self):
        from trainingload.cli import scheduled
        log, seen = os.path.join(self.home, 'refresh.log'), []

        def main(argv):
            seen.append((argv, os.environ['TRAININGLOAD_ROOT']))
            print('ok é')
        out = schedule.term.sys.stdout
        try:
            with mock.patch.object(tl, 'main', main):
                scheduled.main([self.ROOT, log])
        finally:
            schedule.term.sys.stdout = out
            schedule.term.sys.stderr = schedule.term.sys.__stderr__
        self.assertEqual(seen, [(['schedule', 'run'], self.ROOT)])
        self.assertEqual(files.read_bytes(log).decode('utf-8').strip(), 'ok é')

    def test_each_system_has_its_own(self):
        for platform, windows, kind in (('darwin', False, schedulers.Launchd), ('linux', False, schedulers.Systemd), ('win32', True, schedulers.TaskScheduler)):
            with mock.patch.object(schedulers.sys, 'platform', platform), mock.patch.object(schedulers.windows, 'here', windows):
                self.assertIsInstance(schedulers.this(), kind)

    def test_a_notification_that_cannot_be_shown_is_no_failure(self):
        with mock.patch.object(schedulers.Systemd, 'notify', side_effect=OSError), mock.patch.object(schedulers, 'this', schedulers.Systemd):
            schedule.notify('x')


if __name__ == '__main__':
    unittest.main()
