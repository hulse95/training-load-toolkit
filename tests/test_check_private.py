"""tools/check_private.py: a commit holding a fact from the athlete's data folder is stopped, and says only where.
Every value here is made up."""
import contextlib, importlib.util, io, os, shutil, subprocess, tempfile, unittest
from unittest import mock

from tests.helpers import CONFIG, TempRoot, activity, bundle
from trainingload.ingestion import service
from trainingload.platform import files

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EVENTS = ('id,name,start,end,type\nev-1,Hill camp,2026-03-02,2026-03-09,camp\n'
          'ev-2,Knee operation,2026-05-04,2026-05-04,medical\n')


def tool():
    spec = importlib.util.spec_from_file_location('check_private', os.path.join(ROOT, 'tools', 'check_private.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@contextlib.contextmanager
def athlete():
    with TempRoot(CONFIG) as t:
        files.write_text(t.paths.events_file, EVENTS)
        service.ingest(t.paths, t.write('g.json', bundle(
            [activity('garmin:98765432101', '2026-01-06 06:47:00', np_w=237)],
            weight=[dict(date='2026-01-06', weight_kg=61.3)])))
        yield t


class Kinds(unittest.TestCase):
    def test_each_kind_of_fact_is_found_however_it_is_written(self):
        mod = tool()
        with athlete() as t:
            facts = mod.Facts(t.paths, 'someone@private.test')
        for line, kind in (("dict(start='2026-03-02', end='2026-03-09')", "an event's dates"),
                           ('BREAK = [dict(start=D(2026, 3, 2), end=D(2026, 3, 9))]', "an event's dates"),
                           ('away 2 March 2026 to 9 Mar 2026', "an event's dates"),
                           ('the knee operation of 2026-05-04', "an event's dates"),
                           ('see garmin:98765432101', "an activity's number"),
                           ("start_local='2026-01-06 06:47:00'", "an activity's start"),
                           ('datetime(2026, 1, 6, 6, 47, 12)', "an activity's start"),
                           ('20260106T064700', "an activity's start"),
                           ("('2026-01-06', 237)", "an activity's power on its day"),
                           ('W/kg (61.3 kg)', 'a weigh-in'), ("'weight': 61340.0", 'a weigh-in'),
                           ('write to Someone@private.test', 'your email address')):
            self.assertEqual(facts.kinds(line), [kind], line)
        self.assertEqual(facts.kinds("start='2026-03-02',", "end='2026-03-09')"), ["an event's dates"])   # on two lines

    def test_other_dates_and_numbers_are_let_through(self):
        mod = tool()
        with athlete() as t:
            facts = mod.Facts(t.paths, 'x@users.noreply.github.com')
        for line in ("start='2026-03-02', end='2026-03-10'", '2026-03-02', '237 W', '61.3 minutes', '2026-01-06 07:00',
                     '61.0 kg', 'x@users.noreply.github.com', '## 2026-05-04 · v0.1'):
            self.assertEqual(facts.kinds(line), [], line)


@unittest.skipUnless(shutil.which('git'), 'needs git')
class Hooks(unittest.TestCase):
    def setUp(self):
        self.mod, d = tool(), tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.mod.ROOT = self.repo = d.name
        self.git('init', '-q', '-b', 'main')
        self.git('config', 'user.email', 'x@example.com')
        self.git('config', 'user.name', 'x')
        self.git('config', 'commit.gpgsign', 'false')
        self.write('a.py', 'one = 1\n')
        self.git('add', '.')
        self.git('commit', '-q', '-m', 'start')

    def git(self, *a):
        return subprocess.run(['git', '-C', self.repo, *a], check=True, capture_output=True, encoding='utf-8').stdout

    def write(self, name, text):
        with open(os.path.join(self.repo, name), 'w', encoding='utf-8') as f:
            f.write(text)

    def run_tool(self, paths, *argv, stdin=''):
        out = io.StringIO()
        with mock.patch.object(self.mod.paths_mod, 'default', return_value=paths), contextlib.redirect_stdout(out):
            code = self.mod.main(list(argv), io.StringIO(stdin))
        return code, out.getvalue()

    def test_a_commit_and_its_message_are_checked_and_the_value_is_not_shown(self):
        with athlete() as t:
            self.write('a.py', "one = 1\ntwo = 2\nat = '2026-01-06 06:47'\n")
            self.git('add', '.')
            code, out = self.run_tool(t.paths, '--staged')
            self.assertEqual((code, out.split('\n')[0]), (1, "a.py:3: an activity's start"))
            self.assertNotIn('06:47', out)
            msg = os.path.join(self.repo, '.git', 'COMMIT_EDITMSG')
            files.write_text(msg, 'Fix garmin:98765432101\n')
            self.assertEqual(self.run_tool(t.paths, '--message', msg)[0], 1)
            self.write('a.py', 'one = 2\n')
            self.git('add', '.')
            self.assertEqual(self.run_tool(t.paths, '--staged'), (0, ''))

    def test_a_push_checks_every_commit_it_sends_even_one_put_right_later(self):
        with athlete() as t:
            self.write('a.py', "at = '2026-01-06 06:47'\n")
            self.git('commit', '-qam', 'leak')
            self.write('a.py', 'at = None\n')
            self.git('commit', '-qam', 'fixed')
            head, zero = self.git('rev-parse', 'HEAD').strip(), '0' * 40
            ref = f'refs/heads/main {head} refs/heads/main {zero}\n'
            self.assertEqual(self.run_tool(t.paths, '--all')[0], 0)
            code, out = self.run_tool(t.paths, '--push', stdin=ref)
            self.assertEqual(code, 1)
            self.assertIn("a.py:1: an activity's start", out)
            self.git('update-ref', 'refs/remotes/origin/main', head)   # already there: not sent again
            self.assertEqual(self.run_tool(t.paths, '--push', stdin=ref)[0], 0)
            self.assertEqual(self.run_tool(t.paths, '--push', stdin=f'(delete) {zero} refs/heads/x {head}\n')[0], 0)

    def test_data_that_cannot_be_read_stops_the_commit_and_no_data_does_not(self):
        with athlete() as t:
            with open(os.path.join(t.paths.master, 'activities.json'), 'w', encoding='utf-8') as f:
                f.write('{"cut')
            code, out = self.run_tool(t.paths, '--staged')
            self.assertEqual(code, 2)
            self.assertIn("Couldn't check", out)
        with TempRoot(CONFIG) as t:
            self.assertEqual(self.run_tool(t.paths, '--all')[0], 0)

    def test_the_hooks_git_runs_call_it(self):
        for name, flag in (('pre-commit', '--staged'), ('commit-msg', '--message "$1"'), ('pre-push', '--push')):
            path = os.path.join(ROOT, 'tools', 'hooks', name)
            with open(path, encoding='utf-8') as f:
                self.assertIn(f'/tools/check_private.py" {flag}\n', f.read())
            if os.name != 'nt':
                self.assertTrue(os.access(path, os.X_OK), name)


if __name__ == '__main__':
    unittest.main()
