"""The command line end to end: each command group run as a person (or an agent with --json) would, on a temporary
project with two months of synthetic rides. Checks what is printed and what is written, not how."""
import contextlib, io, json, os, shutil, stat, unittest
from datetime import date, timedelta
from unittest import mock

from tests.helpers import CONFIG, TempRoot, activity, bundle, hold_today
from tests.test_tl import FakeHost
from trainingload.cli import analyse, ingest as ingest_cli, plan as plan_cli, run, tl
from trainingload.ingestion import service
from trainingload.athlete import events as events_mod
from trainingload.platform import changelog
from trainingload.platform.errors import DataError

TODAY = date.today()


def setUpModule():
    hold_today(TODAY)


def wipe(path):
    """Remove a project copy, read-only extracts included."""
    for dirpath, dirs, names in os.walk(path):
        for n in dirs:
            os.chmod(os.path.join(dirpath, n), 0o700)
        for n in names:
            os.chmod(os.path.join(dirpath, n), 0o600)
    shutil.rmtree(path)


class Cli(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = TempRoot(CONFIG).__enter__()
        acts = [activity(f'garmin:{i}', f'{TODAY - timedelta(days=i)} 07:00:00', hours=1.0 + (i % 3) * 0.5,
                         np_w=200, avg_hr=140, tss=60 + (i % 3) * 20) for i in range(1, 60, 2)]
        service.ingest(cls.root.paths, cls.root.write('a.json', bundle(acts)))
        analyse.run_analysis(cls.root.paths, TODAY)
        cls.base = os.path.join(os.path.dirname(cls.root.dir), os.path.basename(cls.root.dir) + '-base')
        shutil.copytree(cls.root.dir, cls.base)

    @classmethod
    def tearDownClass(cls):
        wipe(cls.root.dir)
        wipe(cls.base)

    def setUp(self):   # each test starts from the analysed project, not from what an earlier test changed
        wipe(self.root.dir)
        shutil.copytree(self.base, self.root.dir)
        self.env = mock.patch.dict(os.environ, {'TRAININGLOAD_ROOT': self.root.dir})
        self.env.start()
        self.addCleanup(self.env.stop)

    def tl(self, *argv):
        """Run tl; return (stdout, what the host was told)."""
        out, host = io.StringIO(), FakeHost()
        with contextlib.redirect_stdout(out):
            tl.main(list(argv), host=host)
        return out.getvalue(), host.text()

    def tl_json(self, *argv):
        return json.loads(self.tl(*argv, '--json')[0])

    def add_race(self):
        r = self.tl_json('events', 'add', '--name', 'Fondo', '--start', str(TODAY + timedelta(days=70)), '--type', 'race',
                         '--priority', 'A', '--sport', 'bike', '--no-open', '--apply')
        return r['event']['id']

    def test_events_preview_then_apply_then_list(self):
        r = self.tl_json('events', 'add', '--name', 'Fondo', '--start', str(TODAY + timedelta(days=70)), '--type', 'race',
                         '--no-open')
        self.assertTrue(r['ok'])
        self.assertFalse(r['applied'])
        self.assertEqual(events_mod.read(self.root.paths)[0], [])
        eid = self.add_race()
        listed = self.tl_json('events')
        self.assertEqual([e['id'] for e in listed['events']], [eid])
        self.assertEqual([e['op'] for e in changelog.read(self.root.paths)], ['events.add'])

    def test_a_failure_in_json_mode_is_one_parseable_object_with_a_code(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(DataError):
            tl.main(['events', 'edit', 'no-such-event', '--name', 'X', '--json', '--no-open'], host=FakeHost())
        r = json.loads(out.getvalue())
        self.assertEqual((r['ok'], r['code']), (False, 'not_found'))

    def test_the_entry_point_turns_an_error_into_a_message_and_exit_status_1(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as cm:
            run(tl.main, ['events', 'edit', 'no-such-event', '--name', 'X', '--no-open'])
        self.assertEqual(cm.exception.code, 1)
        self.assertIn('Error: ', err.getvalue())

    def test_thresholds_set_rescores_and_lists(self):
        r = self.tl_json('thresholds', 'set', '--from', str(TODAY - timedelta(days=7)), '--ftp-w', '250', '--no-open')
        self.assertFalse(r['applied'])
        r = self.tl_json('thresholds', 'set', '--from', str(TODAY - timedelta(days=7)), '--ftp-w', '250', '--no-open', '--apply')
        self.assertTrue(r['applied'])
        listed = self.tl_json('thresholds')
        self.assertIn(250, [e.get('ftp_w') for e in listed['history']])

    def test_a_plan_is_previewed_made_and_rebuilt(self):
        eid = self.add_race()
        r = self.tl_json('plan', 'new', '--hours', '6-8', '--event', eid, '--no-open')
        self.assertFalse(r['applied'])
        self.assertTrue(r['weeks'])
        r = self.tl_json('plan', 'new', '--hours', '6-8', '--event', eid, '--no-open', '--apply')
        self.assertTrue(r['applied'])
        folder = next(w for w in r['written'] if w.endswith(' plan') or w.endswith(' plan/'))
        sessions = json.loads(self.tl('tools', 'call', 'get_plan')[0])
        self.assertTrue(sessions['ok'])
        if TODAY.weekday() != 0:   # the plan starts next Monday: nothing to adapt yet
            with self.assertRaises(DataError) as cm:
                self.tl('plan', 'adapt', '--no-open', '--json')
            self.assertEqual(cm.exception.code, 'not_found')
        out, _ = self.tl('plan', folder if os.path.isabs(folder) else os.path.join(self.root.dir, folder), '--no-open')
        self.assertIn('Wrote', out + _)

    def test_tools_list_and_call(self):
        tools = json.loads(self.tl('tools')[0])
        self.assertIn('get_today', json.dumps(tools))
        r = json.loads(self.tl('tools', 'call', 'get_today')[0])
        self.assertTrue(r['ok'])
        self.assertEqual(r['result']['as_of'], str(TODAY))
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            tl.main(['tools', 'call', 'get_activities', '--args', '{"start": "not a date"}'], host=FakeHost())
        self.assertFalse(json.loads(out.getvalue())['ok'])

    def test_a_proposal_from_an_assistant_is_settled_in_the_terminal(self):
        prop = lambda name: json.loads(self.tl('tools', 'call', 'propose_add_event', '--args', json.dumps(
            {'name': name, 'start': str(TODAY + timedelta(days=60)), 'type': 'race'}))[0])['result']['change_id']
        a, b = prop('Fondo'), prop('Gravel')
        waiting = self.tl_json('changes', 'pending')['pending']
        self.assertEqual([(w['id'], w['via']) for w in waiting], [(a, 'assistant'), (b, 'assistant')])
        self.assertIn('2 proposed change(s) waiting for your yes', self.tl('status')[1])
        r = self.tl_json('changes', 'apply', a, '--no-open')
        self.assertTrue(r['applied'])
        self.assertEqual([e['name'] for e in events_mod.read(self.root.paths)[0]], ['Fondo'])
        self.assertEqual(changelog.read(self.root.paths, 1)[0]['via'], 'cli')   # approved here, so recorded as the CLI's
        self.assertEqual(self.tl_json('changes', 'discard', b)['discarded'], b)
        self.assertEqual(self.tl_json('changes', 'pending')['pending'], [])
        with self.assertRaises(DataError) as e:
            self.tl('changes', 'apply', a)   # already applied
        self.assertEqual(e.exception.code, 'not_found')

    def test_status_and_sources(self):
        s = self.tl_json('status')
        self.assertTrue({'sources', 'health'} <= set(s))
        _, said = self.tl('sources')
        self.assertIn('unattended', said)

    def test_every_command_an_agent_runs_accepts_no_open(self):
        # CLAUDE.md tells agents to always pass --no-open, so no command may refuse it
        for argv in (['status'], ['status', '--json'], ['sources'], ['prune'], ['tools'], ['data', 'status']):
            with self.subTest(argv=argv), contextlib.redirect_stdout(io.StringIO()), \
                    contextlib.redirect_stderr(io.StringIO()):
                self.tl(*argv, '--no-open')

    def test_data_commands(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            ingest_cli.main(['status'])
            os.chmod(self.root.dir, 0o750)
            ingest_cli.main(['private'])
        self.assertIn('readable by you only', out.getvalue())
        self.assertEqual(stat.S_IMODE(os.stat(self.root.dir).st_mode), 0o700)

    def test_rebuilding_the_dashboard_and_a_written_plan(self):
        before = os.path.getmtime(self.root.paths.dashboard_copy)
        os.utime(self.root.paths.dashboard_copy, (before - 60, before - 60))
        self.tl('open', '--no-open')   # rebuilds the dashboard, opens nothing
        self.assertGreater(os.path.getmtime(self.root.paths.dashboard_copy), before - 60)
        out = io.StringIO()
        folder = os.path.join(self.root.dir, 'example plan')
        shutil.copytree(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'examples', 'plan'), folder)
        with contextlib.redirect_stdout(out):
            plan_cli.main([folder])
        self.assertIn('Wrote', out.getvalue())


if __name__ == '__main__':
    unittest.main()
