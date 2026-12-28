"""Writing files (platform/files.py, rule 13): never half-written, readable by the owner only."""
import os, stat, tempfile, unittest
from unittest import mock

from trainingload.cli import run
from trainingload.platform import files
from tests.helpers import CONFIG, TempRoot, has_mode
from trainingload.athlete import activity_corrections, config, data_reviews, event_links, events
from trainingload.platform.errors import ConfigError


def mode(p):
    return stat.S_IMODE(os.stat(p).st_mode)


class Writes(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def tearDown(self):
        for dirpath, _, names in os.walk(self.d):
            for n in names:
                os.chmod(os.path.join(dirpath, n), 0o600)
        import shutil
        shutil.rmtree(self.d)

    def test_a_write_is_owner_only_and_leaves_no_temporary_file(self):
        p = os.path.join(self.d, 'a.json')
        files.write_json(p, {'x': 1})
        files.write_csv(os.path.join(self.d, 'b.csv'), ['a'], [[1]])
        files.write_text(os.path.join(self.d, 'c.md'), 'hi')
        self.assertEqual(files.read_json(p), {'x': 1})
        self.assertEqual(sorted(os.listdir(self.d)), ['a.json', 'b.csv', 'c.md'])
        self.assertTrue(all(has_mode(os.path.join(self.d, n), 0o600) for n in os.listdir(self.d)))

    def test_a_failed_write_keeps_the_old_file(self):
        p = os.path.join(self.d, 'a.json')
        files.write_json(p, {'old': True})
        with self.assertRaises(TypeError):
            files.write_json(p, {1j: 1})   # not JSON: fails part-way
        self.assertEqual(files.read_json(p), {'old': True})
        self.assertEqual(os.listdir(self.d), ['a.json'])

    def test_a_copy_cut_short_leaves_the_old_file(self):
        with tempfile.TemporaryDirectory() as d:
            a, b = os.path.join(d, 'a'), os.path.join(d, 'b')
            for p, text in ((a, 'new'), (b, 'old')):
                files.write_text(p, text)
            with mock.patch.object(files.shutil, 'copyfileobj', side_effect=lambda f, out: (out.write(b'n'), 1 / 0)), self.assertRaises(ZeroDivisionError):
                files.copy(a, b)
            self.assertEqual((files.read_text(b), sorted(os.listdir(d))), ('old', ['a', 'b']))
            files.copy(a, b)
            self.assertEqual(files.read_text(b), 'new')

    def test_only_whole_new_files(self):
        with self.assertRaises(ValueError):
            with files.atomic_write(os.path.join(self.d, 'x'), 'a'):
                pass

    def test_append_line_and_lock_files_are_owner_only(self):
        log = os.path.join(self.d, 'log.jsonl')
        files.append_line(log, 'one')
        files.append_line(log, 'two\n')
        self.assertEqual(files.read_text(log), 'one\ntwo\n')
        with files.open_lock(os.path.join(self.d, '.lock')) as f:
            f.write('me')
        self.assertTrue(has_mode(log, 0o600) and has_mode(os.path.join(self.d, '.lock'), 0o600))

    @unittest.skipIf(os.name == 'nt', 'Windows has access lists instead: test_windows.py')
    def test_make_private_takes_away_group_and_other_access_only(self):
        sub = os.path.join(self.d, 'runs')
        os.makedirs(sub)
        os.chmod(self.d, 0o750)   # open to the group: as exposed as world-readable, for this purpose
        os.chmod(sub, 0o750)
        for name, m in (('data.csv', 0o640), ('run.py', 0o750), ('extract.json', 0o440)):
            with open(os.path.join(sub, name), 'w', encoding='utf-8') as f:
                f.write('x')
            os.chmod(os.path.join(sub, name), m)
        self.assertTrue(files.exposed(self.d))
        self.assertEqual(files.make_private(self.d), 5)
        self.assertEqual([mode(self.d), mode(sub)], [0o700, 0o700])
        self.assertEqual([mode(os.path.join(sub, n)) for n in ('data.csv', 'run.py', 'extract.json')], [0o600, 0o700, 0o400])
        self.assertFalse(files.exposed(self.d))
        self.assertEqual(files.make_private(self.d), 0)

    def test_the_entry_point_creates_everything_owner_only(self):
        before = os.umask(0o022)
        try:
            with mock.patch('os.umask', wraps=os.umask) as um:
                run(lambda argv: None)
            um.assert_any_call(0o077)
        finally:
            os.umask(before)


HEAD = 'id,name,start,end,type,limits\n'


def put(path, text, encoding='utf-8'):
    with open(path, 'wb') as f:
        f.write(text.encode(encoding))


class NotUtf8(unittest.TestCase):
    """A CSV an older Excel saved in its own encoding is reported, not a traceback."""

    def test_each_file_says_what_to_do(self):
        with TempRoot() as t:
            put(t.paths.events_file, HEAD + ',Côte,2026-07-04,,race,\n', 'cp1252')
            put(t.paths.event_links_file, 'event_id,uid,note\nev-1,garmin:1,Côte\n', 'cp1252')
            put(t.paths.activity_corrections_file, 'uid,name\ngarmin:1,Côte\n', 'cp1252')
            put(t.paths.data_reviews_file, 'id,note,at\nspeed:garmin:1,Côte,\n', 'cp1252')
            for read in (events.read, event_links.read_links, activity_corrections.read):
                rows, problems = read(t.paths)
                self.assertEqual(rows, [])
                self.assertIn('UTF-8', problems[0])
            with self.assertRaisesRegex(ConfigError, 'data_reviews.csv.*UTF-8'):
                data_reviews.read(t.paths)
            self.assertEqual(config.load_optional(t.paths)['goal'], CONFIG['goal'])   # tl status still runs


class Csv(unittest.TestCase):
    def test_csv_is_replaced_whole(self):
        with TempRoot() as t:
            path = os.path.join(t.dir, 'sessions.csv')
            files.write_csv(path, ['a'], [[1]])
            with mock.patch('csv.writer', side_effect=OSError('disk full')), self.assertRaises(OSError):
                files.write_csv(path, ['a'], [[2]])
            self.assertEqual(files.read_csv(path), [{'a': '1'}])   # the old file, whole


if __name__ == '__main__':
    unittest.main()
