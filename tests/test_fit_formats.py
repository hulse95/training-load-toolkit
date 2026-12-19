"""tl fit convert (ADR 0051, phase 4): a FIT file as TCX, GPX or CSV. Each is compared with a golden copy, and the TCX
and GPX are read back with the toolkit's own readers (sources/activity_files), which must find the same activity.

An intended change to an output: regenerate and review the diff of tests/golden_fit/:
  UPDATE_GOLDEN=1 python3 -m unittest tests.test_fit_formats
(tests/golden/ is test_golden's, which it clears when it regenerates.)"""
import csv, io, os, struct, tempfile, unittest
from datetime import timezone

from tests.helpers import T0, FitBuilder, fit_activity
from trainingload.fittools import codec, edit, profile as P, run as fit_run
from trainingload.fittools.formats import csv as csv_format, gpx, tcx
from trainingload.platform import fit
from trainingload.platform.errors import DataError
from trainingload.sources import activity_files

GOLDEN = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'golden_fit')
T = int((T0 - fit.FIT_EPOCH).total_seconds())


def ride(n=70):
    return codec.decode(fit_activity(n=n).build())


def indoors(n=60, sport=2, sub=58):
    """A trainer ride: power, heart rate and cadence, no position; a session, no lap."""
    b = FitBuilder().define(0, 0, [(0, 1, 0x00)]).data(0, 4)
    b.define(1, 20, [(253, 4, 0x86), (7, 2, 0x84), (3, 1, 0x02), (4, 1, 0x02), (5, 4, 0x86)])
    for i in range(n):
        b.data(1, T + i, 200 + i % 10, 140, 90, i * 900)
    b.define(2, 18, [(253, 4, 0x86), (2, 4, 0x86), (5, 1, 0x00), (6, 1, 0x00), (7, 4, 0x86), (8, 4, 0x86),
                     (9, 4, 0x86), (11, 2, 0x84), (16, 1, 0x02), (20, 2, 0x84)])
    b.data(2, T + n - 1, T, sport, sub, (n - 1) * 1000, (n - 1) * 1000, (n - 1) * 900, 321, 140, 204)
    return codec.decode(b.build())


class Golden(unittest.TestCase):
    def test_each_format_is_as_it_was(self):
        f = ride(n=5)
        produced = {'ride.tcx': tcx.write(f)[0], 'ride.gpx': gpx.write(f)[0], 'ride.csv': csv_format.write(f)[0],
                    'indoors.tcx': tcx.write(indoors(n=4))[0], 'indoors.csv': csv_format.write(indoors(n=4))[0]}
        if os.environ.get('UPDATE_GOLDEN'):
            os.makedirs(GOLDEN, exist_ok=True)
            for name, data in produced.items():
                with open(os.path.join(GOLDEN, name), 'wb') as fh:
                    fh.write(data)
        self.assertEqual(sorted(os.listdir(GOLDEN)), sorted(produced), 'a file was added or removed')
        for name, data in produced.items():
            with open(os.path.join(GOLDEN, name), 'rb') as fh:
                self.assertEqual(data.decode(), fh.read().decode(), f'{name} differs from tests/golden_fit/{name}')


class ReadBack(unittest.TestCase):
    """What the toolkit's own TCX and GPX readers make of each output: the same activity."""

    def same(self, act, n, hr, watts):
        self.assertEqual(act['start_utc'][:19], T0.strftime('%Y-%m-%d %H:%M:%S'))
        self.assertEqual(len(act['streams']['time']), n)
        self.assertEqual(act['streams']['heartrate'], hr)
        self.assertEqual(act['streams']['watts'], watts)

    def test_tcx(self):
        act = activity_files.parse_tcx(tcx.write(ride())[0], timezone.utc)[0]
        self.same(act, 70, [130 + i % 20 for i in range(70)], [180 + i % 40 for i in range(70)])
        self.assertEqual(act['sport'], 'ride')
        self.assertEqual(act['distance_m'], 552)
        self.assertEqual(act['duration_s'], 69)

    def test_gpx(self):
        act = activity_files.parse_gpx(gpx.write(ride())[0], timezone.utc)[0]
        self.same(act, 70, [130 + i % 20 for i in range(70)], [180 + i % 40 for i in range(70)])
        self.assertEqual(act['sport'], 'ride')

    def test_an_indoor_ride_as_tcx_keeps_its_session_as_one_lap(self):
        data, meta = tcx.write(indoors())
        act = activity_files.parse_tcx(data, timezone.utc)[0]
        self.same(act, 60, [140] * 60, [200 + i % 10 for i in range(60)])
        self.assertEqual((act['distance_m'], act['calories'], meta['laps']), (59 * 9, 321, 1))
        self.assertFalse(meta['track'])

    def test_each_is_in_its_own_namespace_with_the_extensions_in_theirs(self):
        import xml.etree.ElementTree as ET
        root = ET.fromstring(gpx.write(ride())[0])
        self.assertEqual(root.tag, f'{{{gpx.GPX}}}gpx')
        self.assertIsNotNone(root.find(f'.//{{{gpx.TPX}}}hr'))
        root = ET.fromstring(tcx.write(ride())[0])
        self.assertEqual(root.tag, f'{{{tcx.TCD}}}TrainingCenterDatabase')
        self.assertIsNotNone(root.find(f'.//{{{tcx.AX}}}Watts'))

    def test_every_gpx_type_reads_back_as_the_same_sport(self):
        for name, text in gpx.TYPE.items():
            key = ''.join(c for c in text.lower() if c.isalnum())
            self.assertEqual(activity_files.TEXT_SPORT.get(key), name, text)

    def test_a_point_where_two_laps_meet_is_written_once(self):
        from trainingload.fittools.edits import laps
        f = laps.laps(ride(), every='20s').file   # laps that meet: each ends where the next starts
        data, meta = tcx.write(f)
        self.assertEqual(meta['laps'], 4)
        self.assertEqual(data.count(b'<Trackpoint>'), 70)
        act = activity_files.parse_tcx(data, timezone.utc)[0]
        self.assertEqual(act['streams']['time'], list(range(70)))

    def test_tcx_knows_running_biking_and_other(self):
        self.assertIn(b'Sport="Running"', tcx.write(indoors(sport=1, sub=0))[0])
        self.assertIn(b'Sport="Other"', tcx.write(indoors(sport=4, sub=0))[0])


class Csv(unittest.TestCase):
    def rows(self, f):
        return list(csv.DictReader(io.StringIO(csv_format.write(f)[0].decode())))

    def test_a_row_a_record_with_the_channels_it_has(self):
        rows = self.rows(indoors())
        self.assertEqual(len(rows), 60)
        self.assertEqual(list(rows[1]), ['time_utc', 'elapsed_s', 'heart_rate_bpm', 'cadence_rpm', 'distance_m', 'power_W'])
        self.assertEqual(rows[1], dict(time_utc='2026-01-05T06:00:01Z', elapsed_s='1', heart_rate_bpm='140',
                                       cadence_rpm='90', distance_m='9', power_W='201'))

    def test_developer_fields_are_columns_by_name(self):
        rows = self.rows(ride())
        self.assertEqual(rows[3]['core_temp_C'], '3703')

    def test_a_developer_field_with_a_scale_is_scaled(self):
        decode = __import__('trainingload.fittools.formats', fromlist=['_decoder'])._decoder(0x84, 100, 0)
        self.assertEqual(decode(struct.pack('<H', 3712)), 37.12)
        self.assertIsNone(decode(b'\xff\xff'))

    def test_text_a_spreadsheet_would_run_stays_text(self):
        self.assertEqual(csv_format._cell('=HYPERLINK("x")'), '\'=HYPERLINK("x")')
        self.assertEqual(csv_format._cell('fine'), 'fine')


class Refused(unittest.TestCase):
    def test_gpx_needs_a_track(self):
        with self.assertRaisesRegex(DataError, 'no GPS track'):
            gpx.write(indoors())

    def test_records_without_a_position_are_left_out_of_gpx_and_counted(self):
        f = edit.update(ride(), lambda m: edit.with_values(m, {0: None, 1: None})
                        if m.num == P.RECORD and m.timestamp < T + 10 else m)
        _, meta = gpx.write(f)
        self.assertEqual((meta['points'], meta['left_out']), (60, 10))


class Writing(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(lambda: [os.remove(os.path.join(self.d, x)) for x in os.listdir(self.d)] and os.rmdir(self.d))
        self.path = os.path.join(self.d, 'ride.fit')
        with open(self.path, 'wb') as fh:
            fh.write(fit_activity().build())

    def test_a_preview_writes_nothing_and_apply_writes_beside_it(self):
        r = fit_run.convert_file(self.path, 'tcx')
        self.assertEqual((r['output'], r['applied']), (os.path.join(self.d, 'ride.tcx'), False))
        self.assertFalse(os.path.exists(r['output']))
        self.assertTrue(any('GPS track' in w for w in r['warnings']))
        fit_run.convert_file(self.path, 'tcx', apply=True)
        self.assertTrue(os.path.exists(r['output']))
        with self.assertRaisesRegex(DataError, 'already exists'):
            fit_run.convert_file(self.path, 'tcx', apply=True)

    def test_a_file_with_errors_is_repaired_first(self):
        with open(self.path, 'wb') as fh:
            fh.write(fit_activity().build()[:-60])
        with self.assertRaisesRegex(DataError, 'repair first'):
            fit_run.convert_file(self.path, 'gpx')

    def test_an_unknown_format_is_refused(self):
        with self.assertRaisesRegex(DataError, 'tcx, gpx, csv'):
            fit_run.convert_file(self.path, 'kml')

    def test_a_track_less_file_has_no_warning(self):
        with open(self.path, 'wb') as fh:
            fh.write(codec.encode(indoors()))
        self.assertEqual(fit_run.convert_file(self.path, 'csv')['warnings'], [])


if __name__ == '__main__':
    unittest.main()
