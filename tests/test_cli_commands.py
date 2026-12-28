"""The tl commands end to end: changes and their previews, status and refresh, options and odd values."""
import contextlib, io, json, os, unittest
from datetime import date, timedelta
from unittest import mock

from tests import test_ops
from tests.helpers import activity, bundle, CONFIG, TempRoot
from tests.test_tl import FakeHost
from trainingload.athlete import config, events as events_mod
from trainingload.cli import analyse, status, term, tl
from trainingload.connectors import strava
from trainingload.ingestion import service
from trainingload.ops import commands, plan as op_plan
from trainingload.platform import changelog
from trainingload.platform.errors import DataError, ToolkitError

TODAY = date(2026, 12, 10)


class Base(unittest.TestCase):
    """The plan and events of tests/test_ops.py, analysed as of today (2026-12-10)."""
    def setUp(self):
        test_ops.Plan.setUp(self)
        for p in (mock.patch.dict(os.environ, {'TRAININGLOAD_ROOT': self.t.dir}),
                  mock.patch('trainingload.platform.clock.today', lambda paths=None: TODAY),
                  mock.patch.object(strava, 'ready', lambda: (False, 'not connected'))):
            p.start()
            self.addCleanup(p.stop)
        self.analyse(TODAY)

    def tearDown(self):
        test_ops.Plan.tearDown(self)

    def analyse(self, day):
        return analyse.run_analysis(self.t.paths, day)[0]

    def tl(self, *argv):
        out, host = io.StringIO(), FakeHost()
        with contextlib.redirect_stdout(out):
            tl.main([*argv], host=host)
        return out.getvalue(), host.text()

    def json(self, *argv):
        return json.loads(self.tl(*argv, '--json', '--no-open')[0])

    def failed(self, *argv):
        """The JSON a failing command prints: one object."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(ToolkitError):
            tl.main([*argv, '--json'], host=FakeHost())
        return json.loads(out.getvalue())

    def new_ride(self):
        service.ingest(self.t.paths, self.t.write('n.json', bundle([activity('garmin:900', '2026-12-10 07:00:00', hours=1, np_w=200)])))


class Changes(Base):
    ADD = ('activities', 'add', 'yesterday', '--sport', 'strength', '--minutes', '30', '--rpe', '5', '--no-open', '--apply')

    def test_a_saved_change_whose_analysis_fails_says_it_is_saved(self):
        with mock.patch('trainingload.cli.change.analyse', side_effect=RuntimeError('charts broke')):
            self.assertIn("The change is saved; don't make it again", self.tl(*self.ADD)[1])
            r = self.json('events', 'add', '--name', 'Camp', '--start', '2027-01-04', '--type', 'camp', '--apply')
            self.assertEqual((r['ok'], r['applied'], r['follow_up_error']), (True, True, 'RuntimeError: charts broke'))
            cid = json.loads(self.tl('tools', 'call', 'propose_add_event', '--args',
                                     '{"name": "Trip", "start": "2027-02-04", "type": "travel"}')[0])['result']['change_id']
            self.assertIn('charts broke', self.json('changes', 'apply', cid)['follow_up_error'])

    def test_yes_writes_only_what_was_shown(self):
        day = next(r['date'] for r in self.rows() if r['date'] > '2026-12-10')
        self.tl('plan', 'skip', day, '--no-open', '--apply')
        asked = []

        def confirm(question):
            if not asked:   # meanwhile, another front-end changes the plan
                commands.call(self.t.paths, 'plan.add', dict(date='2026-12-11', sport='run', session='Easy', hours=0.5, apply=True))
            asked.append(question)
            return len(asked) == 1
        with mock.patch.object(term, 'interactive', lambda: True), mock.patch.object(term, 'confirm', confirm):
            _, said = self.tl('plan', 'undo', '--no-open')
        self.assertEqual(len(asked), 2)   # asked again, about the new preview
        self.assertIn('The data changed since the preview', said)
        self.assertTrue(any(r['session'] == 'Easy' for r in self.rows()))

    def test_adapt_is_recorded_like_any_change(self):
        r = self.json('plan', 'adapt', '--apply')
        self.assertTrue(r['applied'])
        self.assertEqual(changelog.read(self.t.paths)[-1]['op'], 'plan.adapt')

    def test_adapt_needs_todays_analysis(self):
        with mock.patch('trainingload.platform.clock.today', lambda paths=None: TODAY + timedelta(days=1)):
            self.assertEqual(self.failed('plan', 'adapt')['code'], 'needs_analysis')


class Status(Base):
    def test_new_data_or_a_new_day_is_something_to_do(self):
        data = lambda: status.status_data(self.t.paths, FakeHost())['next']
        quiet = dict(ok=True, as_of=str(TODAY), actions=[], due=0)   # no test due: only the data decides
        with mock.patch.object(status, 'STALE_DAYS', 999), mock.patch.object(status.op_actions, 'listing', lambda *a: quiet):
            self.assertIsNone(data())
            self.new_ride()
            self.assertIn('tl analyse', data())
            self.analyse(TODAY)
            self.assertIsNone(data())
            with mock.patch('trainingload.platform.clock.today', lambda paths=None: TODAY + timedelta(days=1)):
                self.assertIn('tl refresh', data())

    def test_a_test_due_is_what_to_do_when_the_data_is_up_to_date(self):
        data = lambda: status.status_data(self.t.paths, FakeHost())
        with mock.patch.object(status, 'STALE_DAYS', 999):
            d = data()
        self.assertRegex(d['next'], r'^tl actions \((FTP test|LTHR check): due ')   # never measured
        self.assertEqual(d['actions'][0]['status'], 'due')

    def test_only_what_a_refresh_can_fetch_is_stale(self):
        cfg = config.load_optional(self.t.paths)
        self.assertEqual(status.refreshable(cfg), {'garmin'})
        with mock.patch.object(strava, 'ready', lambda: (True, '')):
            self.assertEqual(status.refreshable(cfg), {'garmin', 'strava'})

    def test_refresh_analyses_what_an_earlier_ingest_left(self):
        self.new_ride()
        self.assertTrue(self.json('refresh', '--source', 'inbox')['analysed'])
        self.assertFalse(self.json('refresh', '--source', 'inbox')['analysed'])

    def test_refresh_reports_the_files_it_skipped(self):
        inbox = os.path.join(self.t.dir, 'raw', 'inbox')
        os.makedirs(inbox, exist_ok=True)
        test_ops.write_text(os.path.join(inbox, 'note.json'), '{"a": 1}')
        left = self.json('refresh', '--source', 'inbox')['connectors']['inbox']['left_in_place']
        self.assertEqual([x['file'] for x in left], ['note.json'])
        self.assertIn('rejected', left[0]['why'])


class Options(Base):
    def test_every_failure_in_json_mode_is_json(self):
        for argv, code in ((['changes', 'apply', 'ch-x'], 'not_found'), (['activities', 'correct'], 'invalid_data'),
                           (['plan', 'move', 'thu'], 'invalid_data'), (['refresh', '--source', 'nope'], None),
                           (['events', 'link', 'x'], 'not_found'), (['thresholds', 'set', '--ftp-w', 'nan'], 'invalid_data'),
                           (['plan', 'add', 'sun', '--sport', 'run', '--session', 'x', '--hours', 'inf'], 'invalid_data'),
                           (['plan', 'no-such-folder'], 'not_found'), (['power', 'calibrate'], 'not_found'),
                           (['power', 'uncalibrate', 'Zwift'], 'not_found'), (['power', '--against', 'x'], 'invalid_data')):
            with self.subTest(argv=argv):
                r = self.failed(*argv)
                self.assertFalse(r['ok'])
                if code:
                    self.assertEqual(r['code'], code)
        out = io.StringIO()
        with mock.patch.object(status, 'status_data', side_effect=KeyError('x')), contextlib.redirect_stdout(out), \
                self.assertRaises(KeyError):   # a bug keeps its traceback
            tl.main(['status', '--json'], host=FakeHost())
        self.assertEqual(json.loads(out.getvalue())['code'], 'internal')

    def test_every_json_answer_says_ok(self):
        eid = events_mod.read(self.t.paths)[0][0]['id']
        for argv in (['status'], ['changes'], ['changes', 'pending'], ['events'], ['thresholds'], ['events', 'import'],
                     ['events', 'link', eid, 'garmin:1'], ['events', 'unlink', eid], ['plan', self.folder], ['power']):
            with self.subTest(argv=argv):
                self.assertIs(self.json(*argv)['ok'], True)

    def test_tl_plan_tests_is_the_action_even_beside_a_tests_folder(self):
        here = os.getcwd()
        os.chdir(self.t.dir)
        self.addCleanup(os.chdir, here)
        os.makedirs('tests', exist_ok=True)   # as in the repository: a folder without a plan in it
        r = self.json('plan', 'tests', '--plan', self.folder)
        self.assertEqual(r['op'], 'plan.tests')
        self.assertFalse(r['applied'])
        self.assertIs(self.json('actions')['ok'], True)

    def test_one_week_from_the_command_line(self):
        from trainingload.cli.change import _week
        today = date(2026, 12, 14)
        day = date(2027, 1, 4)
        for text, want in (('=7', (7.0, None)), ('=7:easy', (7.0, True)), ('=6.5:normal', (6.5, False)), ('=easy', (None, True)),
                           ('=normal', (None, False))):
            self.assertEqual(_week('2027-01-04' + text, today), (day, dict(hours=want[0], easy=want[1])))
        self.assertEqual(_week('2027-01-04=clear', today), (day, None))
        for bad in ('2027-01-04', '=7', '2027-01-04=', '2027-01-04=7:hard', '2027-01-04=easy:easy', '2027-01-04=7:easy:normal', 'soon=7'):
            with self.assertRaises(DataError, msg=bad):
                _week(bad, today)

    def test_an_option_that_does_nothing_is_refused(self):
        for argv, says in ((['thresholds', '--ftp-w', '250', '--apply'], 'did you mean tl thresholds set'),
                           (['events', '--name', 'X'], 'did you mean tl events add or edit'),
                           (['activities', 'add', 'today', '--sport', 'run', '--minutes', '30', '--race', 'yes'], '--race'),
                           (['plan', 'skip', 'sat', '--not-key'], '--not-key'), (['strength', 'list', 'back_squat=1'], 'strength set')):
            with self.subTest(argv=argv), self.assertRaisesRegex(DataError, says):
                self.tl(*argv)

    def test_every_option_has_a_place(self):
        _, commands_ = tl.parsers()
        for cmd, actions in tl.TAKES.items():
            dests = {x.dest for x in commands_[cmd]._actions} - {'help'} - tl.ALWAYS
            self.assertEqual(dests, set().union(*actions.values()), cmd)
            named = next((x.choices for x in commands_[cmd]._actions if x.dest == 'action'), None)
            if named:
                self.assertEqual(set(named), set(actions), cmd)

    def test_analyse_checks_its_date_and_label(self):
        before = os.listdir(self.t.paths.runs)
        for argv in (['--as-of', 'junk'], ['--as-of', '2027-03-01'], ['--label', 'a/b'], ['--label', '../x'], ['--label', '']):
            with self.subTest(argv=argv), self.assertRaises(DataError):
                self.tl('analyse', '--no-open', *argv)
        self.assertEqual(os.listdir(self.t.paths.runs), before)

    def test_a_negative_count_is_refused(self):
        for argv in (['changes', '--last', '-5'], ['activities', '--days', '-1']):
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                self.tl(*argv)


CFG = dict(CONFIG, thresholds={'lthr': 170, 'resting_hr': 45, 'ftp_override_w': 250})


class YourTime(Base):
    def test_tl_availability_marks_a_range_of_days_and_lists_them(self):
        r = self.json('availability', 'set', '2026-12-16..2026-12-18=1:run/1', '--note', 'away')
        self.assertEqual([c['date'] for c in r['changes']], ['2026-12-16', '2026-12-17', '2026-12-18'])
        self.assertEqual(r['changes'][0]['after'], dict(max_h=1.0, sport='run', slots=1, notes='away'))
        self.assertFalse(r['applied'])
        self.json('availability', 'set', '2026-12-16..2026-12-18=1:run/1', '--note', 'away', '--apply')
        self.json('availability', 'set', 'fri=off', '--apply')   # 11 Dec
        got = self.json('availability')
        self.assertEqual(sorted(got['dates']), ['2026-12-11', '2026-12-16', '2026-12-17', '2026-12-18'])
        self.assertEqual([e['name'] for e in got['events']], ['Trip'])
        out = self.tl('availability', 'set', '2026-12-17=clear', '--json', '--no-open')[0]
        self.assertEqual(json.loads(out)['changes'][0]['after'], None)
        self.assertIn("can't train", self.tl('availability', '--no-open')[1])
        self.tl('availability', 'set', '2026-12-16..2026-12-18=1:run/1', '--note', 'away', '--no-open', '--apply')
        self.assertIn('Nothing changes', self.tl('availability', 'set', '2026-12-16..2026-12-18=1:run/1', '--note', 'away',
                                                 '--no-open')[1])   # said again: nothing to change, no crash

    def test_tl_plan_on_an_ended_plan_shows_its_schedule(self):
        from trainingload.cli import plan as cli_plan
        folder = os.path.join(self.t.paths.plans, '2026_11_30 plan')
        op_plan.end(self.t.paths, on=date(2026, 12, 31), today=TODAY, apply=True)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli_plan.main([folder])
        self.assertIn('Start CTL', out.getvalue())


class AfterTheReview(Base):
    """The command line after the code review of 2026-12-21."""

    def test_a_usage_error_under_json_is_one_json_object(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(DataError):
            tl.main(['activities', 'correct', 'garmin:1', '--rpe', 'hard', '--json'], host=FakeHost())
        r = json.loads(out.getvalue())
        self.assertEqual((r['ok'], r['code']), (False, 'invalid_data'))
        self.assertIn('--rpe', r['error'])

    def test_tools_call_wants_an_object(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaisesRegex(DataError, 'a JSON object'):
            tl.main(['tools', 'call', 'get_today', '--args', '[1]'], host=FakeHost())

    def test_mcp_config_has_the_data_folder_in_full(self):
        out = io.StringIO()
        with mock.patch.dict(os.environ, {'TRAININGLOAD_ROOT': 'data2'}), contextlib.redirect_stdout(out):
            tl.main(['mcp', '--print-config'], host=FakeHost())
        self.assertIn(json.dumps(os.path.abspath('data2')), out.getvalue())

    def test_a_weekday_range_runs_over_the_weekend(self):
        r = self.json('availability', 'set', 'sun..fri=off')   # Thu 10 Dec: Sun 13 to the Friday after, not Fri 11
        self.assertEqual([c['date'] for c in r['changes']], [f'2026-12-{d}' for d in range(13, 19)])
        self.assertIn('before it starts', self.failed('availability', 'set', '2026-12-14..2026-12-11=off')['error'])

    def test_no_browser_says_the_address_once_and_a_vanished_download_is_skipped(self):
        import glob, tempfile, webbrowser
        from trainingload.cli.host import TerminalHost
        out = io.StringIO()
        with mock.patch.object(webbrowser, 'open', return_value=False):
            self.assertFalse(TerminalHost(out=out).open_url('https://example.invalid/'))
        self.assertEqual(out.getvalue().count('example.invalid'), 1)
        with tempfile.TemporaryDirectory() as d:
            real = os.path.join(d, 'garmin_bundle_1.json')
            with open(real, 'w', encoding='utf-8') as f:
                f.write('{}')
            gone = os.path.join(d, 'garmin_bundle_0.json')   # renamed by the browser between the glob and the stat
            with mock.patch.object(glob, 'glob', return_value=[gone, real]):
                got = TerminalHost(out=io.StringIO(), poll=0.01).wait_for_file(d, 'garmin_bundle_*.json', 0, 5)
            self.assertEqual(got, real)

    def test_tl_check_ok_writes_only_what_was_asked_about(self):
        from trainingload.cli import check as cli_check
        calls = []

        def review(p, ids, note='', apply=False, today=None):   # the finding changed while the question was up
            calls.append(apply)
            return dict(op='check.ok', summary=f'Mark {len(calls)}', changes=[1], warnings=[], applied=apply, written=[],
                        follow_up=[])
        with mock.patch.object(cli_check.checks, 'review', review), mock.patch.object(term, 'interactive', return_value=True), \
                mock.patch.object(term, 'confirm', return_value=True):
            self.tl('check', 'ok', 'x1', '--no-open')
        self.assertNotIn(True, calls)

    def test_fittools_on_its_own_writes_a_report_and_opens_it(self):
        import tempfile
        from tests.test_fit_compare import EDGE, T, ZWIFT, device
        from trainingload.cli import fit as fit_cli
        from trainingload.fittools import codec
        with tempfile.TemporaryDirectory() as d:
            a, b = os.path.join(d, 'zwift.fit'), os.path.join(d, 'edge.fit')
            for path, dev in ((a, device(*ZWIFT)), (b, device(*EDGE, start=T + 7))):
                with open(path, 'wb') as f:
                    f.write(codec.encode(dev))
            with mock.patch.object(fit_cli.host_mod, 'open_file') as opened, contextlib.redirect_stdout(io.StringIO()):
                fit_cli.main(['compare', a, '--with', b, '--report'])
            opened.assert_called_once()


class OpenByRunName(unittest.TestCase):
    """Important: `tl open <run name>` resolved the name against the current folder and crashed."""

    def test_by_name_and_a_clear_error_for_an_unknown_one(self):
        with TempRoot(CFG) as t:
            service.ingest(t.paths, t.write('a.json', bundle([activity()])))
            out, _ = analyse.run_analysis(t.paths, date(2026, 2, 1))
            host = FakeHost()
            with mock.patch.dict(os.environ, {'TRAININGLOAD_ROOT': t.dir}), mock.patch.object(analyse, 'open_file', return_value=True):
                tl.main(['open', os.path.basename(out)], host=host)
                self.assertIn('  opened ', host.text())
                with self.assertRaisesRegex(DataError, "No analysis run 'nope'"):
                    tl.main(['open', 'nope'], host=FakeHost())


class OddValues(unittest.TestCase):
    def test_bad_values_are_messages_not_crashes(self):
        with TempRoot() as t:
            for name, q in (('plan.skip', {'date': 'tomorrow', 'slot': 'abc'}), ('plan.skip', {'date': 'tomorrow', 'slot': 0}),
                            ('thresholds.set', {'ftp_w': 'nan'}), ('thresholds.set', {'ftp_w': float('inf')}),
                            ('thresholds.set', {'ftp_w': True}), ('plan.new', {'hours_max': 8, 'working': [1, 2]}),
                            ('plan.new', {'hours_max': 'x'})):
                with self.assertRaises(DataError, msg=(name, q)):
                    commands.call(t.paths, name, q)
            self.assertFalse(os.path.exists(t.paths.events_file))

    def test_a_long_day_is_a_day(self):
        with TempRoot() as t:
            with self.assertRaisesRegex(DataError, 'long day'):
                op_plan.new(t.paths, 8, long_day='Funday', today=date(2027, 1, 4))
