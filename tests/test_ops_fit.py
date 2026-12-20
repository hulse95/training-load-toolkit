"""FIT files by name, for an assistant (ops/fit.py; ADR 0051, phase 4): files in fit/ only, proposed like any change,
written beside the original once the athlete approves it."""
import gzip, json, os, unittest
from datetime import timedelta

from tests.helpers import CONFIG, FAKE_LAT, FAKE_SERIAL, T0, TempRoot, fit_activity
from trainingload.assist import catalogue
from trainingload.fittools import codec, profile as P
from trainingload.ops import commands, pending
from trainingload.platform import changelog, files
from trainingload.platform.errors import DataError

RIDE = fit_activity().build()


class FitFiles(unittest.TestCase):
    def setUp(self):
        self.t = TempRoot(CONFIG).__enter__()
        self.addCleanup(self.t.__exit__, None, None, None)
        self.dir = self.t.paths.fit_files
        os.makedirs(os.path.join(self.dir, 'old'))
        self.put('ride.fit', RIDE)
        self.ai = catalogue.Assistant(self.t.paths, today=lambda: T0.date())

    def put(self, name, data):
        with open(os.path.join(self.dir, name), 'wb') as f:
            f.write(data)

    def call(self, name, **args):
        r, err = self.ai.call(name, args)
        self.assertFalse(err, r)
        return r

    def test_only_fit_files_inside_the_folder_are_listed_or_opened(self):
        self.put('old/b.fit.gz', gzip.compress(RIDE))
        self.put('.hidden.fit', RIDE)
        self.put('notes.txt', b'x')
        outside = os.path.join(self.t.paths.root, 'secret.fit')
        with open(outside, 'wb') as f:
            f.write(RIDE)
        os.symlink(outside, os.path.join(self.dir, 'link.fit'))
        self.assertEqual([x['name'] for x in self.call('list_fit_files')['files']], ['old/b.fit.gz', 'ride.fit'])
        for name in ('../secret.fit', outside, 'link.fit', '.hidden.fit', 'notes.txt', 'old/../../secret.fit', ''):
            r, err = self.ai.call('get_fit_file', {'file': name})
            self.assertTrue(err, name)
            if name:
                self.assertIn(r.get('code'), ('not_found', None), r)

    def test_what_a_file_holds_has_no_place_or_serial_number(self):
        r = self.call('get_fit_file', file='ride.fit')
        self.assertEqual((r['file'], len(r['sessions']), r['valid']), ('ride.fit', 1, True))
        text = json.dumps(r)
        self.assertNotIn(str(FAKE_SERIAL), text)
        self.assertNotIn(str(FAKE_LAT), text)
        self.assertNotIn('latitude', text)

    def test_an_assistant_proposes_and_the_athlete_applies(self):
        r = self.call('propose_fit_edit', file='ride.fit', tool='sport', options={'sport': 'virtual_ride'})
        self.assertIn('change_id', r)
        self.assertIn('Write ride.sport.fit', r['summary'])
        self.assertEqual(os.listdir(self.dir).count('ride.sport.fit'), 0)   # nothing written yet
        r2, err = self.ai.call('apply_change', {'change_id': r['change_id']})
        self.assertTrue(err)
        self.assertEqual(r2['code'], 'needs_approval')
        with changelog.via('cli'):
            done = pending.Pending(self.t.paths).apply(r['change_id'], T0.date())
        self.assertTrue(done['applied'], done)
        new = codec.decode(files.read_bytes(os.path.join(self.dir, 'ride.sport.fit')))
        self.assertEqual(new.first(P.SESSION).get('sub_sport'), 58)
        self.assertEqual(files.read_bytes(os.path.join(self.dir, 'ride.fit')), RIDE)   # the original is kept
        log = changelog.read(self.t.paths, 1)[0]
        self.assertEqual((log['op'], log['via']), ('fit.edit', 'cli'))

    def test_a_file_changed_since_the_preview_is_not_written(self):
        r = self.call('propose_fit_edit', file='ride.fit', tool='power', options={'scale': 0.9})
        self.put('ride.fit', fit_activity(start=T0 + timedelta(hours=1)).build())   # the same edit, another ride
        done = pending.Pending(self.t.paths).apply(r['change_id'], T0.date())
        self.assertFalse(done['applied'])
        self.assertIn('change_id', done)   # a new preview, for the file as it is now
        self.assertFalse(os.path.exists(os.path.join(self.dir, 'ride.power.fit')))

    def test_join_convert_and_what_is_refused(self):
        self.put('old/later.fit', fit_activity(start=T0 + timedelta(minutes=3)).build())
        r = commands.call(self.t.paths, 'fit.edit', {'file': 'ride.fit', 'tool': 'join', 'with': ['old/later.fit'], 'apply': True})
        self.assertEqual((r['applied'], r['after']['sessions'][0]['total_distance']), (True, 1104))
        self.assertTrue(os.path.isfile(os.path.join(self.dir, 'ride.join.fit')))
        with self.assertRaisesRegex(DataError, 'never write over a file|already'):
            commands.call(self.t.paths, 'fit.edit', {'file': 'ride.fit', 'tool': 'join', 'with': ['old/later.fit']})
        r = commands.call(self.t.paths, 'fit.convert', {'file': 'old/later.fit', 'format': 'tcx', 'apply': True})
        self.assertTrue(os.path.isfile(os.path.join(self.dir, 'old', 'later.tcx')))
        self.assertEqual(r['written'], [os.path.join(self.dir, 'old', 'later.tcx')])
        for q, why in [({'file': 'ride.fit', 'tool': 'sport', 'with': ['old/later.fit']}, 'one file'),
                       ({'file': 'ride.fit', 'tool': 'power', 'options': {'scale': 'lots'}}, 'not a number'),
                       ({'file': 'ride.fit', 'tool': 'merge', 'with': ['../x.fit']}, 'No FIT file'),
                       ({'tool': 'repair'}, 'file:')]:
            with self.assertRaisesRegex(DataError, why):
                commands.call(self.t.paths, 'fit.edit', q)

    def test_an_assistant_compares_devices_and_gets_no_chart(self):
        from tests.test_fit_compare import EDGE, T, ZWIFT, device
        self.put('zwift.fit', codec.encode(device(*ZWIFT)))
        self.put('old/edge.fit', codec.encode(device(*EDGE, start=T + 7, scale=1.03)))
        before = sorted(os.listdir(self.dir))
        r = self.call('compare_fit_files', files=['zwift.fit', 'old/edge.fit'], from_s=60)
        self.assertEqual([(f['device'], f['offset_s']) for f in r['files']], [('Zwift', 0), ('Edge 840', -7)])
        self.assertEqual(r['range']['start_s'], 60)
        self.assertNotIn('chart', r)
        self.assertEqual(sorted(os.listdir(self.dir)), before)   # reads only
        for files_ in (['zwift.fit'], ['zwift.fit', '../x.fit'], ['zwift.fit', 3]):
            with self.subTest(files=files_):
                _, err = self.ai.call('compare_fit_files', {'files': files_})
                self.assertTrue(err)

    def test_no_folder_yet_is_an_empty_list(self):
        os.rename(self.dir, self.dir + '-gone')
        r = self.call('list_fit_files')
        self.assertEqual(r['files'], [])
        self.assertIn('folder called fit', r['note'])


if __name__ == '__main__':
    unittest.main()
