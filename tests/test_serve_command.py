"""tl serve and tl mcp as commands: ports, the private link, the client settings."""
import io, json, os, shutil, socket, subprocess, sys, unittest
from argparse import Namespace
from unittest import mock

from tests.helpers import CONFIG, TempRoot
from trainingload.cli import serve
from trainingload.platform.errors import DataError


class Commands(unittest.TestCase):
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
