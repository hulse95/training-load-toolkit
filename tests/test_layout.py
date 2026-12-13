"""The data folder's format version (store/layout.py, ADR 0033)."""
import os, unittest
from unittest import mock

from tests.helpers import CONFIG, TempRoot, activity, bundle
from trainingload.ingestion import backup, service
from trainingload.platform import changelog, files
from trainingload.platform.errors import DataError
from trainingload.store import layout, lock, master


class Layout(unittest.TestCase):
    def setUp(self):
        self.t = TempRoot(CONFIG).__enter__()
        service.ingest(self.t.paths, self.t.write('a.json', bundle([activity()])))
        self.file = os.path.join(self.t.paths.raw, 'layout.json')

    def tearDown(self):
        self.t.__exit__(None, None, None)

    def test_the_first_write_stamps_the_folder(self):
        self.assertEqual(files.read_json(self.file), {'layout': layout.LAYOUT_VERSION})
        os.remove(self.file)
        self.assertEqual(layout.version(self.t.paths), 1)   # before versioning = layout 1
        master.load(self.t.paths)                            # a read doesn't stamp
        self.assertFalse(os.path.exists(self.file))

    def test_a_folder_from_a_newer_toolkit_is_refused(self):
        files.write_json(self.file, {'layout': layout.LAYOUT_VERSION + 1})
        with self.assertRaisesRegex(DataError, 'newer version'):
            master.load(self.t.paths)

    def test_an_older_folder_is_refused_until_migrated_then_recorded(self):
        ran = []
        steps = {layout.LAYOUT_VERSION + 1: ('rename a thing', lambda p: ran.append(p))}
        with mock.patch.object(layout, 'LAYOUT_VERSION', layout.LAYOUT_VERSION + 1), \
                mock.patch.object(layout, 'MIGRATIONS', steps):
            self.assertEqual(layout.pending(self.t.paths), [(layout.LAYOUT_VERSION, 'rename a thing')])
            with self.assertRaisesRegex(DataError, 'tl data migrate'):
                master.load(self.t.paths)
            done = layout.migrate(self.t.paths, lambda: lock.held_for_migration(self.t.paths))
            self.assertEqual(done, [(layout.LAYOUT_VERSION, 'rename a thing')])
            self.assertEqual(len(ran), 1)
            self.assertEqual(layout.pending(self.t.paths), [])
            master.load(self.t.paths)   # readable again
        self.assertEqual([e['op'] for e in changelog.read(self.t.paths)], ['data.migrate'])

    def test_a_backup_keeps_the_version(self):
        names = [n for _, n in backup.members(self.t.paths)]
        self.assertIn(os.path.join(os.path.basename(self.t.paths.raw), 'layout.json'), names)


if __name__ == '__main__':
    unittest.main()
