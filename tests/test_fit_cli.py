"""tl fit and fittools (ADR 0051): they read the file named, need no data folder, answer --json with one object, and
write an edit only with --apply, to a new file, never into the data folder's raw data."""
import contextlib, gzip, io, json, os, tempfile, unittest
from unittest import mock

from tests.helpers import FAKE_LAT, FAKE_SERIAL, TempRoot, fit_activity
from trainingload.cli import fit as fit_cli, term, tl
from trainingload.platform import paths
from trainingload.platform.errors import ConfigError, DataError


def no_data_folder():
    return mock.patch.object(paths, 'default', side_effect=AssertionError('tl fit must not look for a data folder'))


def installed_without_one():
    """What paths.default() does with no data folder anywhere (tl installed, no TRAININGLOAD_ROOT)."""
    return mock.patch.object(paths, 'default', side_effect=ConfigError('no data folder'))


class FitCommand(unittest.TestCase):
    def setUp(self):
        d = self.enterContext(tempfile.TemporaryDirectory())
        self.path = os.path.join(d, 'ride.fit')
        self.whole = fit_activity().build()
        with open(self.path, 'wb') as fh:
            fh.write(self.whole)

    def run_json(self, main, args):
        out = io.StringIO()
        with no_data_folder(), contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            main(args)
        return json.loads(out.getvalue())

    def test_info_without_a_data_folder(self):
        r = self.run_json(tl.main, ['fit', 'info', self.path, '--json'])
        self.assertEqual((r['ok'], r['op'], r['records']['count'], r['valid']), (True, 'fit.info', 70, True))
        self.assertNotIn(str(FAKE_LAT), json.dumps(r))
        self.assertNotIn(str(FAKE_SERIAL), json.dumps(r))

    def test_validate(self):
        with open(self.path, 'wb') as fh:
            fh.write(self.whole[:-9])
        r = self.run_json(tl.main, ['fit', 'validate', self.path, '--json'])
        self.assertEqual((r['ok'], r['valid']), (True, False))
        self.assertIn('truncated', [x['code'] for x in r['findings']])

    def test_fittools_is_the_same_on_its_own(self):
        self.assertEqual(self.run_json(fit_cli.main, ['info', self.path, '--json'])['records'],
                         self.run_json(tl.main, ['fit', 'info', self.path, '--json'])['records'])

    def test_a_gzipped_file(self):
        gz = self.path + '.gz'
        with open(gz, 'wb') as fh:
            fh.write(gzip.compress(self.whole))
        self.assertEqual(self.run_json(tl.main, ['fit', 'info', gz, '--json'])['records']['count'], 70)

    def test_for_a_person(self):
        out = io.StringIO()
        with no_data_folder(), contextlib.redirect_stdout(out):
            tl.main(['fit', 'info', self.path])
        text = out.getvalue()
        self.assertIn('Edge 830', text)
        self.assertIn('GPS in 70', text)
        self.assertIn('serial number present', text)
        self.assertNotIn(str(FAKE_SERIAL), text)

    def test_no_file_or_not_a_fit_file(self):
        with self.assertRaises(DataError) as e, contextlib.redirect_stdout(io.StringIO()):
            tl.main(['fit', 'info', self.path + '.missing'])
        self.assertEqual(e.exception.code, 'not_found')
        with open(self.path, 'wb') as fh:
            fh.write(b'<gpx/>')
        out = io.StringIO()
        with self.assertRaises(DataError), contextlib.redirect_stdout(out):
            tl.main(['fit', 'validate', self.path, '--json'])
        self.assertEqual(json.loads(out.getvalue())['ok'], False)   # one JSON object, whatever happens


class FitEdits(unittest.TestCase):
    def setUp(self):
        self.d = self.enterContext(tempfile.TemporaryDirectory())
        self.path = os.path.join(self.d, 'ride.fit')
        with open(self.path, 'wb') as fh:
            fh.write(fit_activity().build())

    def tl(self, *args):
        out = io.StringIO()
        with installed_without_one(), contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            tl.main(['fit', *args])
        return json.loads(out.getvalue()) if '--json' in args else out.getvalue()

    def test_preview_then_apply(self):
        r = self.tl('sport', self.path, '--sport', 'trail_run', '--json')
        self.assertEqual((r['ok'], r['op'], r['applied']), (True, 'fit.sport', False))
        self.assertFalse(os.path.exists(r['output']))
        r = self.tl('sport', self.path, '--sport', 'trail_run', '--json', '--apply')
        self.assertTrue(os.path.exists(r['output']))
        self.assertEqual(self.tl('info', r['output'], '--json')['sessions'][0]['sport'], 'trail_run')

    def test_options(self):
        out = os.path.join(self.d, 'mine.fit')
        self.tl('strip', self.path, '--what', 'gps,serial', '-o', out, '--apply')
        r = self.tl('info', out, '--json')
        self.assertEqual((r['records']['gps_points'], [d['serial_number'] for d in r['devices']]), (0, [None, None]))
        for args in (('sport', self.path, '--scale', '0.9', '--sport', 'run'), ('info', self.path, '--apply'),
                     ('validate', self.path, '--sport', 'run')):
            with self.assertRaises(DataError, msg=args), contextlib.redirect_stdout(io.StringIO()):
                tl.main(['fit', *args])

    def test_convert_previews_then_writes_beside_it(self):
        r = self.tl('convert', self.path, '--format', 'tcx', '--json')
        self.assertEqual((r['op'], r['format'], r['applied'], r['points']), ('fit.convert', 'tcx', False, 70))
        self.assertTrue(r['warnings'])
        self.assertFalse(os.path.exists(r['output']))
        r = self.tl('convert', self.path, '--format', 'gpx', '--json', '--apply')
        self.assertEqual(r['output'], os.path.join(self.d, 'ride.gpx'))
        self.assertTrue(os.path.exists(r['output']))
        for args in (('convert', self.path), ('convert', self.path, '--format', 'csv', '--sport', 'run'),
                     ('trim', self.path, '--format', 'gpx')):
            with self.assertRaises(DataError, msg=args), contextlib.redirect_stdout(io.StringIO()):
                tl.main(['fit', *args])

    def test_compare_reads_and_writes_a_report_only_when_asked(self):
        from tests.test_fit_compare import EDGE, T, ZWIFT, device
        from trainingload.fittools import codec
        d = os.path.dirname(self.path)
        a, b = os.path.join(d, 'zwift.fit'), os.path.join(d, 'edge.fit')
        for path, f in ((a, device(*ZWIFT)), (b, device(*EDGE, start=T + 7, scale=1.03))):
            with open(path, 'wb') as fh:
                fh.write(codec.encode(f))
        r = self.tl('compare', a, '--with', b, '--from', '+1m', '--to', '20m', '--json')
        self.assertEqual((r['op'], r['report'], r['range']['start_s'], r['range']['end_s']), ('fit.compare', None, 60, 1200))
        self.assertNotIn('chart', r)
        r = self.tl('compare', a, '--with', b, '--align', f'{b}=-5', '--json')
        self.assertEqual((r['files'][1]['offset_s'], r['files'][1]['aligned_by']), (-5, 'given'))
        self.assertEqual(sorted(os.listdir(d)), ['edge.fit', 'ride.fit', 'zwift.fit'])   # nothing written
        out = io.StringIO()
        with installed_without_one(), contextlib.redirect_stdout(out):
            tl.main(['fit', 'compare', a, '--with', b, '--report', '--no-open'])
        page = os.path.join(d, 'zwift.compare.html')
        self.assertIn('Edge 840 power reads +3.0% against Zwift', out.getvalue())
        self.assertIn(f'Report: {page}', out.getvalue())
        with open(page, encoding='utf-8') as fh:
            self.assertIn('const FC_RESULT', fh.read())
        for args, why in ((['--report'], 'already exists'), (['--scale', '2'], "doesn't take --scale"), ([], None),
                          (['--align', 'edge.fit'], 'is <file name>=<seconds>'), (['--from', '5km'], 'a time after the start')):
            with self.subTest(args=args), installed_without_one(), self.assertRaises(DataError) as e:
                tl.main(['fit', 'compare', a, *(['--with', b] if why else []), *args, '--no-open'])
            self.assertIn(why or 'Compare with what?', str(e.exception))
        with self.assertRaises(DataError) as e:
            tl.main(['fit', 'info', a, '--report'])
        self.assertIn("doesn't take --report", str(e.exception))

    def test_never_into_the_raw_data(self):
        with TempRoot() as t, mock.patch.object(paths, 'default', return_value=t.paths):
            os.makedirs(t.paths.extracts, exist_ok=True)
            with self.assertRaisesRegex(DataError, 'raw data'), contextlib.redirect_stdout(io.StringIO()):
                tl.main(['fit', 'sport', self.path, '--sport', 'run', '-o', os.path.join(t.paths.extracts, 'x.fit'),
                         '--apply'])
            self.assertEqual(os.listdir(t.paths.extracts), [])

    def test_at_a_terminal_it_asks(self):
        for answer, written in ((False, False), (True, True)):
            with mock.patch.object(term, 'interactive', lambda: True), mock.patch.object(term, 'confirm', lambda q, a=answer: a):
                text = self.tl('sport', self.path, '--sport', 'run')
            self.assertEqual(os.path.exists(os.path.join(self.d, 'ride.sport.fit')), written)
            self.assertIn('Written' if written else 'Nothing written', text)

    def test_for_a_person(self):
        text = self.tl('power', self.path, '--percent', '-10')
        self.assertIn('power x 0.9 (-10.0%)', text)
        self.assertIn('Nothing written', text)


if __name__ == '__main__':
    unittest.main()
