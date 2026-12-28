"""tl menu: what each answer runs, and the file to double-click."""
import io, os, re, subprocess, sys, tempfile, unittest
from argparse import Namespace
from unittest import mock

from tests.helpers import CONFIG, TempRoot
from trainingload.cli import menu, tl
from trainingload.cli.host import TerminalHost
from trainingload.platform.errors import DataError


class Menu(unittest.TestCase):
    def answers(self, *said, codes=()):
        """What the menu runs for these answers, then q."""
        codes = iter(codes)
        with TempRoot(CONFIG) as t, mock.patch.object(menu.term, 'interactive', return_value=True), \
                mock.patch('builtins.input', side_effect=[*said, 'q']), mock.patch.object(menu, '_unattended', return_value=True), \
                mock.patch.object(menu, 'run', side_effect=lambda argv: next(codes, 0)) as ran:
            out = io.StringIO()
            menu.cmd_menu(t.paths, Namespace(launcher=None), TerminalHost(out=out, open_browser=False, clipboard=False))
        return [c.args[0] for c in ran.call_args_list], out.getvalue()

    def test_a_number_enter_or_a_command_typed_out(self):
        self.assertEqual(self.answers('')[0], [['serve']])
        self.assertEqual(self.answers('2')[0], [['refresh', '--no-open'], ['serve']])
        self.assertEqual(self.answers('tl plan move thu sat', 'events add --name "Big ride"')[0],
                         [['plan', 'move', 'thu', 'sat'], ['events', 'add', '--name', 'Big ride']])

    def test_a_wrong_answer_asks_again(self):
        ran, said = self.answers('9', 'menu', '"open', '3')
        self.assertEqual(ran, [['status']])
        self.assertIn('No choice 9', said)

    def test_a_failed_refresh_does_not_open_the_dashboard(self):
        self.assertEqual(self.answers('2', codes=[1])[0], [['refresh', '--no-open']])

    def test_every_choice_is_a_command(self):
        ap, _ = tl.parsers()
        for label, _, todo in menu.CHOICES:
            for argv in todo:
                with self.subTest(label=label):
                    self.assertTrue(ap.parse_args(argv).f)

    def test_the_panel_is_one_width_with_or_without_an_analysis(self):
        summary = dict(as_of='2026-03-31', readiness=dict(level='good', verdict='Green light'), ctl=60.2, atl=55.0, tsb=5.2,
                       form_zone='Fresh', goal_ctl=80)
        run = mock.Mock(folder='x', rows=lambda name: [dict(tss='50'), dict(tss='0'), dict(tss='120')] if name == 'daily'
                        else [dict(name='Spring sportive', days_to_go='12'), dict(name='Old race', days_to_go='-30')])
        with TempRoot(CONFIG) as t, mock.patch.object(menu.term, 'color_enabled', return_value=False):
            empty = menu.panel(t.paths, 60)
            with mock.patch.object(menu.runs, 'latest', return_value=run), mock.patch.object(menu.queries, 'run_summary', return_value=summary):
                full = menu.panel(t.paths, 60)
        for lines in (empty, full):
            self.assertEqual({len(x) for x in lines}, {60})
        text = '\n'.join(full)
        for said in ('Green light', 'Fitness  60', 'Form +5 Fresh', 'Spring sportive in 12 days', '2026-03-31'):
            self.assertIn(said, text)
        self.assertIn('No analysis yet', '\n'.join(empty))

    def test_the_banner_is_one_width_and_falls_back_to_a_line(self):
        from trainingload.cli import banner
        strip = lambda x: re.sub(r'\x1b\[[0-9;]*m', '', x)
        for color in (True, False):
            lines = banner.banner('v9.9', 76, color=color)
            self.assertEqual({len(strip(x)) for x in lines}, {76}, color)
            self.assertIn('v9.9', ''.join(lines))
        self.assertEqual(banner.banner('v9.9', 60), ['Training load toolkit v9.9'])   # no room
        with mock.patch.dict(os.environ, NO_UNICODE='1'):
            self.assertEqual(len(banner.banner('v9.9', 76)), 1)
        self.assertRegex(menu.version(), r'^v\d+\.\d+$')

    def test_without_a_terminal_it_says_so(self):
        with mock.patch.object(menu.term, 'interactive', return_value=False), self.assertRaisesRegex(DataError, 'terminal'):
            menu.cmd_menu(None, Namespace(launcher=None), mock.Mock())

    @unittest.skipIf(os.name == 'nt', 'a POSIX script')
    def test_a_macs_launcher_opens_the_menu(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(menu.sys, 'platform', 'darwin'), \
                mock.patch.dict(os.environ, TRAININGLOAD_ROOT='/my data/x'):
            show = os.path.join(d, 'a b.py')
            with open(show, 'w', encoding='utf-8') as f:
                f.write('import os, sys; print(os.environ["TRAININGLOAD_ROOT"], sys.argv[1:])')
            with mock.patch.object(menu, 'tl_command', lambda: (sys.executable, [show])):
                path = menu.make_launcher(d)
                self.assertEqual(menu.make_launcher(d), path)     # its own is replaced
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o700)
            out = subprocess.run([path], capture_output=True, text=True, check=True, env={**os.environ, "TERM": "xterm"}).stdout
            self.assertIn("/my data/x ['menu']", out)
            with open(path, 'w', encoding='utf-8') as f:
                f.write('mine')
            with self.assertRaisesRegex(DataError, 'not one of these'):
                menu.make_launcher(d)

    @unittest.skipUnless(os.name == 'nt', 'needs Windows')
    def test_windows_launcher_opens_the_menu(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, TRAININGLOAD_ROOT='C:\\my é data\\100% x'):
            show = os.path.join(d, 'a b.py')
            with open(show, 'w', encoding='utf-8') as f:
                f.write('import os, sys; print(ascii(os.environ["TRAININGLOAD_ROOT"]), sys.argv[1:])')
            with mock.patch.object(menu, 'tl_command', lambda: (sys.executable, [show])):
                path = menu.make_launcher(d)
            out = subprocess.run(['cmd', '/c', path], capture_output=True, text=True, check=True).stdout
            self.assertIn("'C:\\\\my \\xe9 data\\\\100% x' ['menu']", out)

    def test_a_linux_desktops_launcher(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(menu.sys, 'platform', 'linux'), \
                mock.patch.dict(os.environ, TRAININGLOAD_ROOT='/my/100% $x'), mock.patch.object(menu, 'tl_command', lambda: ('/py', ['/a b/tl.py'])):
            path = menu.make_launcher(d)
            self.assertEqual(menu.make_launcher(d), path)
            with open(path, encoding='utf-8') as f:
                text = f.read()
        self.assertTrue(path.endswith('.desktop'))
        self.assertIn('Terminal=true', text)
        root = os.path.abspath('/my/100% $x') if os.name != 'nt' else None
        if root:
            self.assertIn(r'Exec="env" "TRAININGLOAD_ROOT=/my/100%% \\$x" "/py" "/a b/tl.py" "menu"', text)

    def test_the_launcher_goes_in_the_toolkit_folder_unless_told_otherwise(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(menu.sys, 'platform', 'darwin'), \
                mock.patch.object(menu.paths_mod, 'REPO_ROOT', d), mock.patch.object(menu, 'make_launcher', wraps=menu.make_launcher) as made:
            a = tl.parsers()[0].parse_args(['menu', '--launcher'])
            menu.cmd_menu(None, a, mock.Mock())
            made.assert_called_once_with(d)
            self.assertTrue(os.path.exists(os.path.join(d, 'Training dashboard.command')))
