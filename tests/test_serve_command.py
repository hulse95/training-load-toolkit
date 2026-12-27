"""tl serve and tl mcp as commands: ports, the private link, the client settings."""
import io, json, os, shutil, signal, socket, subprocess, sys, unittest
from argparse import Namespace
from datetime import date
from unittest import mock

from tests.helpers import CONFIG, TempRoot
from trainingload.cli import pull, serve
from trainingload.platform.errors import DataError


class Commands(unittest.TestCase):
    def test_opening_analyses_only_a_new_day(self):
        for last, runs in (('2026-03-09', 1), ('2026-03-10', 0), ('2026-03-11', 0), (None, 0)):   # 11: analysed before a flight west
            with self.subTest(last=last), mock.patch.object(pull, 'latest_as_of', return_value=last), \
                    mock.patch.object(pull.clock, 'today', return_value=date(2026, 3, 10)), mock.patch.object(pull, 'analyse') as analyse:
                pull.analyse_new_day(None, mock.Mock())
                self.assertEqual(analyse.call_count, runs)

    def test_the_server_is_given_the_new_day_check(self):
        with TempRoot(CONFIG) as t, mock.patch.object(serve, 'latest_run'), mock.patch.object(serve.dashboard, 'build'), \
                mock.patch.object(serve.web_server, 'make_server', return_value=(mock.Mock(), 1)) as made, \
                mock.patch.object(serve, '_serve'), mock.patch.object(serve, 'analyse_new_day') as check:
            serve.cmd_serve(t.paths, Namespace(port=0, no_open=True), mock.Mock())
            made.call_args[0][0].opened()
            check.assert_called_once()

    def test_a_port_in_use_or_impossible_is_a_message(self):
        with TempRoot(CONFIG) as t, socket.socket() as s, mock.patch.object(serve, 'latest_run'):
            s.bind(('127.0.0.1', 0))
            s.listen()
            for port in (s.getsockname()[1], 99999):
                with self.assertRaisesRegex(DataError, f'port {port}'):
                    serve.cmd_serve(t.paths, Namespace(port=port, no_open=True), mock.Mock())

    def test_the_link_is_never_an_argument_and_its_file_goes(self):
        url, seen = 'http://127.0.0.1:1/?t=k3y', []
        def opened(path):
            with open(path, encoding='utf-8') as f:
                seen.append((path, f.read(), os.stat(path).st_mode & 0o077))
            return True
        with TempRoot(CONFIG) as t, mock.patch.object(serve, 'open_file', opened):
            serve._serve(t.paths, Namespace(no_open=False), mock.Mock(), mock.Mock(), url)
            (path, text, others), = seen
            self.assertNotIn('k3y', path)
            self.assertIn(url, text)
            if os.name != 'nt':
                self.assertEqual(others, 0)   # nobody else can read it
            self.assertFalse(os.path.exists(path))

    def test_a_second_start_opens_the_one_running(self):
        with TempRoot(CONFIG) as t, socket.socket() as s, mock.patch.object(serve, 'latest_run'), \
                mock.patch.object(serve, 'open_file', return_value=True) as opened:
            s.bind(('127.0.0.1', 0))
            s.listen()
            port = s.getsockname()[1]
            a = Namespace(port=port, no_open=False)
            with self.assertRaisesRegex(DataError, 'port'):     # something else has the port
                serve.cmd_serve(t.paths, a, mock.Mock())
            with open(t.paths.serve_link, 'w', encoding='utf-8') as f:
                f.write(f'http://127.0.0.1:{port}/?t=k3y')
            serve.cmd_serve(t.paths, a, mock.Mock())
            opened.assert_called_once_with(t.paths.serve_link)

    @unittest.skipUnless(hasattr(signal, 'SIGHUP'), 'no SIGHUP here')
    def test_closing_the_window_stops_it_and_its_link_goes(self):
        srv = mock.Mock()
        srv.serve_forever = lambda: os.kill(os.getpid(), signal.SIGHUP) or signal.pause()
        before = signal.getsignal(signal.SIGHUP)
        with TempRoot(CONFIG) as t, mock.patch.object(serve, 'open_file', return_value=True):
            with serve._stopped_by_closing():
                serve._serve(t.paths, Namespace(no_open=False), mock.Mock(), srv, 'http://127.0.0.1:1/?t=k')
            self.assertFalse(os.path.exists(t.paths.serve_link))
        self.assertEqual(signal.getsignal(signal.SIGHUP), before)

    @unittest.skipIf(os.name == 'nt', 'a POSIX shell line')
    def test_the_claude_code_line_survives_a_shell(self):
        with mock.patch.dict(os.environ, TRAININGLOAD_ROOT='/my data/x'), \
                mock.patch.object(serve, 'tl_command', lambda: ('/a b/python', ['/c d/tl.py'])), \
                mock.patch('sys.stdout', io.StringIO()) as out:
            serve.cmd_mcp(None, Namespace(print_config=True), None)
        line = next(x for x in out.getvalue().splitlines() if 'claude mcp add' in x).strip()
        show = [sys.executable, '-c', 'import sys, json; print(json.dumps(sys.argv[1:]))']
        sh = shutil.which('sh')
        got = subprocess.run([sh, '-c', '"$0" "$@" ' + line, *show], capture_output=True, text=True, check=True).stdout
        self.assertEqual(json.loads(got)[4:], ['--env=TRAININGLOAD_ROOT=/my data/x', '--', '/a b/python', '/c d/tl.py', 'mcp'])
