"""The injury list (ADR 0087): kept, previewed and undone like any change, and not shown where it wasn't asked for."""
import json, os, tempfile, unittest, zipfile

from tests.helpers import CONFIG, TempRoot
from trainingload.assist import catalogue
from trainingload.athlete import injuries
from trainingload.ingestion import backup
from trainingload.ops import commands, export, undo
from trainingload.platform import changelog
from trainingload.platform.errors import DataError

ANKLE = dict(area='ankle', side='left', what='sprain', when='2012', sets_off=['long_run', 'run'], helps='balance board')


class Injuries(unittest.TestCase):
    def setUp(self):
        self.t = TempRoot(CONFIG)
        self.t.__enter__()
        self.addCleanup(self.t.__exit__, None, None, None)
        self.p = self.t.paths

    def call(self, op, apply=True, **q):
        r = commands.call(self.p, 'injuries.' + op, dict(q, apply=apply))
        return r['changes'][0]['after'] if r['changes'] else None

    def test_an_entry_is_previewed_added_changed_and_removed(self):
        shown = self.call('add', apply=False, **ANKLE)
        self.assertFalse(os.path.exists(self.p.injuries_file))
        self.assertEqual(self.call('add', **ANKLE), shown)
        self.assertEqual((shown['status'], shown['sets_off']), ('resolved', 'run long_run'))
        again = self.call('add', **ANKLE)
        self.assertNotEqual(again['id'], shown['id'])                    # twice the same is two entries, each with its id
        after = self.call('edit', id=shown['id'], status='recurring', helps='')
        self.assertEqual((after['id'], after['status'], after['helps'], after['what']), (shown['id'], 'recurring', '', 'sprain'))
        self.assertIsNone(self.call('edit', id=shown['id'], status='recurring'))    # nothing to change
        self.call('remove', id=again['id'])
        self.assertEqual(injuries.read(self.p), ([after], []))
        self.call('remove', id=shown['id'])
        self.assertFalse(os.path.exists(self.p.injuries_file))

    def test_what_is_wrong_is_said_and_nothing_written(self):
        for q in (dict(ANKLE, area=''), dict(ANKLE, side='top'), dict(ANKLE, status='gone'), dict(ANKLE, sets_off=['cycling']), dict(ANKLE, notes='x' * 301)):
            with self.assertRaises(DataError):
                self.call('add', **q)
        with self.assertRaises(DataError):
            self.call('remove', id='inj-0')
        self.assertFalse(os.path.exists(self.p.injuries_file))

    def test_a_file_edited_by_hand_loses_nothing(self):
        with open(self.p.injuries_file, 'w', encoding='utf-8') as f:
            f.write('id,area,status\n,knee,\n,,\n,hip,odd\n')
        got, problems = injuries.read(self.p)
        self.assertEqual(([e['area'] for e in got], len(problems)), (['knee'], 1))
        with self.assertRaises(DataError):                               # writing would drop the line it can't read
            self.call('add', **ANKLE)

    def test_undo_brings_it_back_without_showing_what_it_is(self):
        self.call('add', **ANKLE)
        self.call('remove', id=injuries.read(self.p)[0][0]['id'])
        r = undo.undo(self.p)
        self.assertNotRegex(json.dumps(r), 'ankle|sprain')               # an assistant may ask for this preview
        self.assertTrue(undo.undo(self.p, apply=True)['applied'])
        self.assertEqual(injuries.read(self.p)[0][0]['what'], 'sprain')
        self.assertNotRegex(json.dumps(changelog.read(self.p)), 'ankle|sprain')

    def test_it_is_in_a_backup_and_a_full_export_but_not_in_one_to_share(self):
        self.call('add', **ANKLE)
        self.assertIn(self.p.injuries_file, [f for f, _ in backup.own_files(self.p)])
        for tables_only in (False, True):
            out = tempfile.TemporaryDirectory(prefix='trainingload-test-')
            self.addCleanup(out.cleanup)
            with zipfile.ZipFile(export.export(self.p, out.name, tables_only=tables_only)['path']) as z:
                self.assertEqual('your-files/injuries.csv' in z.namelist(), not tables_only)
                self.assertEqual(any(b'balance board' in z.read(n) for n in z.namelist()), not tables_only)

    def test_no_assistant_tool_reads_or_changes_it(self):
        self.assertEqual([t.name for t in catalogue.TOOLS if 'injuries' in t.name], [])


if __name__ == '__main__':
    unittest.main()
