"""tl fit and fittools (ADR 0051): they read the file named, need no data folder, and answer --json with one object."""
import contextlib, gzip, io, json, os, tempfile, unittest
from unittest import mock

from tests.helpers import FAKE_LAT, FAKE_SERIAL, fit_activity
from trainingload.cli import fit as fit_cli, tl
from trainingload.platform import paths
from trainingload.platform.errors import DataError


def no_data_folder():
    return mock.patch.object(paths, 'default', side_effect=AssertionError('tl fit must not look for a data folder'))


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


if __name__ == '__main__':
    unittest.main()
