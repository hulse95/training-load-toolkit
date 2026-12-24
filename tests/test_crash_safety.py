"""What a crash, a kill, another operating system or another drive leaves behind: the store and the files it writes
(the code review of 2026-12-21)."""
import errno, os, shutil, stat, tempfile, unittest
from unittest import mock

from tests.helpers import TempRoot, activity, bundle
from trainingload.ingestion import backup, service
from trainingload.platform import files, lock
from trainingload.platform.errors import DataError
from trainingload.store import extracts, master


class Store(unittest.TestCase):
    def setUp(self):
        self.t = TempRoot().__enter__()
        self.addCleanup(self.t.__exit__, None, None, None)
        service.ingest(self.t.paths, self.t.write('a.json', bundle([activity('garmin:1')])))

    def test_a_master_left_part_written_is_refused_not_read_as_current(self):
        m = master.load(self.t.paths)
        with mock.patch.object(files, 'write_dict_csv', side_effect=OSError('killed here')), \
                self.assertRaises(OSError):
            master.save(self.t.paths, m, master.built_from(extracts.load_manifest(self.t.paths)))
        with self.assertRaisesRegex(DataError, 'tl data rebuild'):
            master.load(self.t.paths)
        service.rebuild(self.t.paths)   # and a rebuild puts it right
        self.assertEqual(sorted(master.load(self.t.paths).activities), ['garmin:1'])

    def test_a_damaged_master_file_says_what_to_do_and_a_damaged_cache_is_made_again(self):
        def cut(folder, end):
            for f in os.listdir(folder):
                if f.endswith(end) and f != 'master_meta.json':
                    with files.atomic_write(os.path.join(folder, f), 'wb') as out:
                        out.write(b'[{"uid": "g\xe9')
        cut(self.t.paths.master, '.json')
        with self.assertRaisesRegex(DataError, 'tl data rebuild'):
            master.load(self.t.paths)
        cut(os.path.join(self.t.paths.raw, 'cache'), '.json')
        service.rebuild(self.t.paths)
        cut(self.t.paths.master, 'sleep.csv')
        with self.assertRaisesRegex(DataError, 'tl data rebuild'):
            master.load(self.t.paths)
        service.rebuild(self.t.paths)
        self.assertEqual(sorted(master.load(self.t.paths).activities), ['garmin:1'])

    def test_extract_folders_are_for_their_owner_only(self):
        eid, dest = extracts.store(self.t.paths, self.t.write('b.json', bundle([activity('garmin:2')])), '2026-01-06-07-00')
        self.assertEqual(stat.S_IMODE(os.stat(os.path.dirname(dest)).st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(os.stat(dest).st_mode), extracts.READ_ONLY)
        self.assertEqual(os.listdir(os.path.dirname(dest)), ['bundle.json'])   # no temporary copy left beside it

    def test_a_trim_killed_part_way_puts_the_original_back(self):
        e = extracts.load_manifest(self.t.paths)['extracts'][0]
        p = extracts.path_of(self.t.paths, e)
        original = files.read_bytes(p)
        work = extracts.scratch(self.t.paths, '.trim-')   # killed after the original was moved aside
        files.write_text(os.path.join(work, extracts.TRIM_FOR), e['path'])
        os.chmod(p, extracts.WRITABLE)
        os.replace(p, os.path.join(work, 'untrimmed'))
        service.rebuild(self.t.paths)                      # would refuse: the extract is missing
        self.assertEqual(files.read_bytes(p), original)
        self.assertFalse(os.path.exists(work))

    def test_a_backup_waits_for_a_change_being_written(self):
        taken = []
        real = lock.held

        def held(path, *a, **k):
            taken.append(path)
            return real(path, *a, **k)
        dest = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, dest)
        with mock.patch.object(backup.os_lock, 'held', held):
            backup.backup(self.t.paths, dest)
        self.assertIn(self.t.paths.changes_lock, taken)


class Files(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)

    def test_a_new_file_is_written_on_a_drive_without_hard_links(self):
        p = os.path.join(self.dir, 'out.fit')
        with mock.patch.object(os, 'link', side_effect=OSError(errno.EPERM, 'Operation not permitted')):
            files.write_new(p, b'abc')
        self.assertEqual(files.read_bytes(p), b'abc')
        self.assertEqual(stat.S_IMODE(os.stat(p).st_mode), 0o600)
        with mock.patch.object(os, 'link', side_effect=OSError(errno.EPERM, 'no')), self.assertRaises(DataError):
            files.write_new(p, b'again')   # still never overwrites
        self.assertEqual(files.read_bytes(p), b'abc')

    def test_a_lock_whose_holder_cant_be_read_is_still_busy(self):
        class Locked:   # Windows: the locked byte can't be read by another process
            def seek(self, n): raise PermissionError(13, 'locked')
            def close(self): pass
        with mock.patch.object(files, 'open_lock', lambda path: Locked()), mock.patch.object(lock, '_try', lambda f: False), \
                self.assertRaises(DataError) as e:
            with lock.held(os.path.join(self.dir, '.lock'), wait=0):
                pass
        self.assertEqual(e.exception.code, 'busy')


if __name__ == '__main__':
    unittest.main()
