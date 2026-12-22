"""A lost or damaged manifest never empties the master, and is put back together (ADR 0070)."""
import contextlib, io, json, os, shutil, unittest, unittest.mock

from tests.helpers import CONFIG, TempRoot, activity, bundle
from trainingload.cli import ingest as cli
from trainingload.ingestion import backup, health, lifecycle, service
from trainingload.platform import files
from trainingload.platform.errors import DataError
from trainingload.store import extracts, master


class Recovery(unittest.TestCase):
    def setUp(self):
        self.t = TempRoot(CONFIG).__enter__()
        self.p = self.t.paths
        self.ids = [service.ingest(self.p, self.t.write(f'{i}.json', bundle([activity(f'garmin:{i}', f'2026-11-0{i} 08:00:00')])))['extract_id']
                    for i in (1, 2, 3)]
        lifecycle.forget(self.p, ['garmin:2'])
        lifecycle.retire(self.p, self.ids[2], 'test')
        self.man = extracts.load_manifest(self.p)
        self.prev = os.path.join(self.p.raw, extracts.PREVIOUS)

    def tearDown(self):
        self.t.__exit__(None, None, None)

    def acts(self):
        return sorted(master.load(self.p).activities)

    def test_each_extract_says_what_it_is(self):
        for e in self.man['extracts']:
            self.assertEqual(files.read_json(os.path.join(self.p.extracts, e['id'], extracts.ABOUT)), e)
        self.assertEqual(self.man['extracts'][2]['retired']['reason'], 'test')
        self.assertIn(extracts.PREVIOUS, [n for _, n in extracts.backup_members(self.p)])
        self.assertTrue(any(n.endswith(extracts.ABOUT) for _, n in backup.members(self.p)))

    def test_a_rebuild_records_which_reader_an_old_import_needed(self):
        man = extracts.load_manifest(self.p)
        was = man['extracts'][0].pop('adapter')
        extracts.save_manifest(self.p, man)
        before = files.read_bytes(os.path.join(self.p.master, 'activities.json'))
        shutil.rmtree(os.path.join(self.p.raw, 'cache'))
        service.rebuild(self.p)
        self.assertEqual(extracts.load_manifest(self.p)['extracts'][0]['adapter'], was)
        self.assertEqual(files.read_json(os.path.join(self.p.extracts, self.ids[0], extracts.ABOUT))['adapter'], was)
        self.assertEqual(files.read_bytes(os.path.join(self.p.master, 'activities.json')), before)
        with unittest.mock.patch.object(service, 'load_bundle', side_effect=AssertionError('read again')):
            service.rebuild(self.p)      # its conversion is kept under its reader

    def test_a_missing_or_damaged_manifest_stops_everything(self):
        master_file = os.path.join(self.p.master, 'activities.json')
        before = files.read_bytes(master_file)
        for spoil in (os.remove, lambda f: files.write_text(f, '{"extracts": [{"id"'), lambda f: files.write_text(f, '{}'),
                      lambda f: files.write_text(f, '')):
            spoil(self.p.manifest)
            for run in (lambda: service.rebuild(self.p), lambda: master.load(self.p), lambda: health.manifest(self.p),
                        lambda: service.ingest(self.p, self.t.write('9.json', bundle([activity('garmin:9', '2026-11-09 08:00:00')])))):
                with self.assertRaisesRegex(DataError, 'tl data recover'):
                    run()
            self.assertEqual(files.read_bytes(master_file), before)

    def test_recovered_from_the_one_before(self):
        files.write_text(self.p.manifest, '{"extr')
        r = lifecycle.recover(self.p)
        self.assertEqual((r['base'], r['extracts'], r['applied']), ('previous', 3, False))
        self.assertEqual(files.read_text(self.p.manifest), '{"extr')   # a preview writes nothing
        r = lifecycle.recover(self.p, apply=True)
        self.assertEqual(files.read_text(os.path.join(self.p.raw, r['aside'])), '{"extr')
        self.assertEqual(extracts.load_manifest(self.p), self.man)   # the retired one too: its own copy is newer
        self.assertEqual(self.acts(), ['garmin:1'])
        self.assertFalse(lifecycle.recover(self.p, apply=True)['needed'])

    def test_recovered_from_the_extracts_alone(self):
        os.remove(self.p.manifest)
        os.remove(self.prev)
        self.assertEqual(extracts.recovered(self.p)[0], self.man)   # what was forgotten too
        os.remove(os.path.join(self.p.raw, extracts.FORGOTTEN))
        out = io.StringIO()
        with contextlib.redirect_stdout(out), unittest.mock.patch.dict(os.environ, {'TRAININGLOAD_ROOT': self.p.root}):
            cli.main(['recover', '--apply'])
        self.assertIn('count again', out.getvalue())   # nothing says what was forgotten any more
        self.assertEqual(extracts.load_manifest(self.p)['extracts'], self.man['extracts'])
        self.assertEqual(self.acts(), ['garmin:1', 'garmin:2'])

    def test_what_was_forgotten_or_brought_back_last_holds(self):
        lifecycle.forget(self.p, ['garmin:1'])
        lifecycle.unforget(self.p, ['garmin:2'])
        os.remove(self.p.manifest)
        lifecycle.recover(self.p, apply=True)
        self.assertEqual(self.acts(), ['garmin:2'])

    def test_an_older_manifest_put_back_does_not_lose_what_came_since(self):
        files.write_json(self.p.manifest, dict(self.man, extracts=self.man['extracts'][:1]))
        with self.assertRaisesRegex(DataError, r'2 extract\(s\) in extracts/ are not in the manifest'):
            service.rebuild(self.p)
        self.assertEqual(health.lost_extracts(self.p, extracts.load_manifest(self.p))[0]['fix'], 'tl data recover')
        self.assertEqual(lifecycle.recover(self.p, apply=True)['added'], self.ids[1:])
        self.assertEqual(extracts.load_manifest(self.p), self.man)

    def test_a_changed_or_unknown_file_is_never_taken_for_what_was_stored(self):
        os.remove(self.p.manifest)
        os.remove(self.prev)
        one, two = (extracts.path_of(self.p, e) for e in self.man['extracts'][:2])
        os.chmod(one, 0o600)
        files.write_text(one, '{}')
        os.remove(os.path.join(os.path.dirname(two), extracts.ABOUT))
        r = lifecycle.recover(self.p, apply=True)
        self.assertEqual((r['damaged'], r['unknown'], r['added']), (self.ids[:1], self.ids[1:2], self.ids[2:]))
        self.assertTrue(os.path.exists(one) and os.path.exists(two))

    def test_a_new_folder_and_an_ingest_that_stopped_part_way(self):
        with TempRoot(CONFIG) as t:
            self.assertEqual(extracts.load_manifest(t.paths)['extracts'], [])
            self.assertEqual(service.rebuild(t.paths)[1], 0)
        d = os.path.join(self.p.extracts, '2026-12-01-10-00_x')   # stored, then killed before anything listed it
        os.makedirs(d)
        shutil.copy(self.t.write('z.json', bundle([])), os.path.join(d, 'bundle.json'))
        service.rebuild(self.p)
        self.assertEqual(self.acts(), ['garmin:1'])

    def test_a_full_disk_leaves_the_manifest_as_it_was(self):
        with unittest.mock.patch.object(extracts, 'describe', side_effect=OSError('disk full')), self.assertRaises(OSError):
            service.ingest(self.p, self.t.write('9.json', bundle([activity('garmin:9', '2026-11-09 08:00:00')])))
        self.assertEqual(extracts.load_manifest(self.p), self.man)
        self.assertEqual((self.acts(), extracts.unlisted(self.p, self.man)), (['garmin:1'], []))
        self.assertEqual(json.loads(files.read_text(self.prev))['extracts'][2]['id'], self.ids[2])


if __name__ == '__main__':
    unittest.main()
