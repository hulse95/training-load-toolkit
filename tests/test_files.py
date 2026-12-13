"""Writing files (platform/files.py, rule 13): never half-written, readable by the owner only."""
import os, stat, tempfile, unittest
from unittest import mock

from trainingload.cli import run
from trainingload.platform import files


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
        self.assertTrue(all(mode(os.path.join(self.d, n)) == 0o600 for n in os.listdir(self.d)))

    def test_a_failed_write_keeps_the_old_file(self):
        p = os.path.join(self.d, 'a.json')
        files.write_json(p, {'old': True})
        with self.assertRaises(TypeError):
            files.write_json(p, {1j: 1})   # not JSON: fails part-way
        self.assertEqual(files.read_json(p), {'old': True})
        self.assertEqual(os.listdir(self.d), ['a.json'])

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
        self.assertEqual((mode(log), mode(os.path.join(self.d, '.lock'))), (0o600, 0o600))

    def test_make_private_takes_away_group_and_other_access_only(self):
        sub = os.path.join(self.d, 'runs')
        os.makedirs(sub)
        os.chmod(self.d, 0o750)   # open to the group: as exposed as world-readable, for this purpose
        os.chmod(sub, 0o750)
        for name, m in (('data.csv', 0o640), ('run.py', 0o750), ('extract.json', 0o440)):
            with open(os.path.join(sub, name), 'w') as f:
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


if __name__ == '__main__':
    unittest.main()
