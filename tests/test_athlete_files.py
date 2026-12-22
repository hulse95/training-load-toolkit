"""The athlete's own files read as a spreadsheet leaves them, and the domain rules around them (the code review of
2026-12-21): decimal commas, blank rows, other encodings, rows kept as written, time zones, lent power."""
import os, unittest
from datetime import date

from tests.helpers import TempRoot, activity, bundle
from trainingload.athlete import activity_corrections, availability, config_checks, events
from trainingload.domain import combine, power_meters, schema, thresholds
from trainingload.platform import files

ZWIFT = [{'from': '2026-02-01', 'scale': 0.95, 'against': 'Edge 840', 'sessions': 3}]


class Events(unittest.TestCase):
    def check(self, **row):
        return events.check([dict(dict(name='Race', start='2027-04-17', type='race'), **row)])

    def test_a_decimal_comma_is_a_problem_not_ten_times_the_number(self):
        evs, problems = self.check(distance_km='42,2')
        self.assertIn('a point for decimals', problems[0])
        self.assertIn('no commas', self.check(distance_km='42,195')[1][0])              # a marathon, not 42,195 km
        self.assertTrue(self.check(distance_km='1,200')[1])                               # and no guessing the other way
        self.assertTrue(self.check(distance_km='nan')[1])                                 # nor not-a-number
        self.assertTrue(self.check(type='travel', limits='max_h:1,5')[1])                 # a limit of 15 h a day, otherwise
        self.assertEqual(self.check(type='travel', limits='max_h:1.5')[0][0]['limits'], 'max_h:1.5')


class YourTime(unittest.TestCase):
    def setUp(self):
        self.t = TempRoot().__enter__()
        self.addCleanup(self.t.__exit__, None, None, None)
        self.path = self.t.paths.availability_file

    def test_a_spreadsheets_blank_rows_and_capitals_are_read(self):
        files.write_text(self.path, 'Date,Max_h,Sport,Slots,Notes\n2027-01-14,0,,,dinner\n,,,,\n#2027-01-15,0,,,\n')
        self.assertEqual(availability.read(self.t.paths), ({'2027-01-14': dict(max_h=0.0, sport='any', slots=2,
                                                                                 notes='dinner')}, []))

    def test_another_encoding_is_a_problem_not_a_crash(self):
        with open(self.path, 'wb') as f:
            f.write('date,max_h,sport,slots,notes\n2027-01-14,0,,,caf\xe9\n'.encode('cp1252'))
        days, problems = availability.read(self.t.paths)
        self.assertEqual(days, {})
        self.assertIn('UTF-8', problems[0])

    def test_it_is_written_for_a_spreadsheet(self):
        availability.write(self.t.paths, {'2027-01-14': dict(max_h=0, notes='café')})
        self.assertTrue(files.read_bytes(self.path).startswith(b'\xef\xbb\xbf'))   # the BOM tells Excel it's UTF-8


class ExampleConfig(unittest.TestCase):
    def test_copying_it_leaves_strava_in_a_refresh_once_connected(self):
        import json
        from trainingload import connectors
        path = os.path.join(os.path.dirname(__file__), '..', 'examples', 'config.example.json')
        chosen = json.loads(files.read_text(path))['connectors'].get('refresh') or connectors.DEFAULT_REFRESH
        self.assertIn('strava', chosen)


class YourTimeCopies(unittest.TestCase):
    def test_a_kept_copy_comes_back_whole_whatever_this_computers_encoding(self):
        from unittest import mock
        import locale
        with TempRoot() as t:
            availability.write(t.paths, {'2027-01-14': dict(max_h=0, notes='café')})
            with mock.patch.object(locale, 'getpreferredencoding', return_value='cp1252'), \
                    mock.patch('locale.getencoding', return_value='cp1252', create=True):
                text = availability.snapshot(t.paths)
            self.assertTrue(text.startswith('date,'))
            availability.put_back(t.paths, text)
            self.assertEqual(availability.read(t.paths)[0]['2027-01-14']['notes'], 'café')
            self.assertEqual(availability.from_text(text)['2027-01-14']['notes'], 'café')


class Corrections(unittest.TestCase):
    def test_a_correction_leaves_the_other_lines_as_written(self):
        with TempRoot() as t:
            p = t.paths.activity_corrections_file
            files.write_text(p, 'uid,sport,tss,race,name,note,at,mine\n#garmin:9,strength,,,,,,\n'
                                'garmin:1,strength,,,,,,keep me\n')
            activity_corrections.put(t.paths, dict(uid='garmin:1', sport='run', note='was a run'))
            activity_corrections.put(t.paths, dict(uid='garmin:2', sport='yoga'))
            text = files.read_user_text(p)
            self.assertIn('#garmin:9', text)                       # commented out, kept
            self.assertIn('garmin:1,run,,,,was a run,,keep me', text)   # their own column kept
            activity_corrections.remove(t.paths, 'garmin:1')
            text = files.read_user_text(p)
            self.assertNotIn('garmin:1,', text)
            self.assertIn('#garmin:9', text)
            self.assertIn('garmin:2,yoga', text)


class Domain(unittest.TestCase):
    def test_a_calibration_applies_to_power_lent_from_its_device(self):
        watch = activity('garmin:1', '2026-02-03 07:00:00', sport='virtual_ride', hours=1.5, device='Forerunner 965',
                         avg_hr=140, start_utc='2026-02-03 06:00:00')
        zwift = activity('strava:1', '2026-02-03 07:00:05', sport='virtual_ride', hours=1.5, device='Zwift',
                         avg_power_w=170, np_w=210, avg_hr=141, start_utc='2026-02-03 06:00:05')
        zwift['source'] = 'strava'
        kept, _ = combine.dedupe([watch, zwift], {'source_priority': ['garmin', 'strava']})
        out, n = power_meters.calibrate(kept, {'zwift': ZWIFT})
        self.assertEqual(n, 1)
        self.assertAlmostEqual(out[0]['np_w'], 199.5)

    def test_a_snapshots_day_is_the_athletes_not_this_computers(self):
        from zoneinfo import ZoneInfo
        at = '2026-12-22T03:00:00Z'   # two zones a day apart, so whatever this computer's zone, one differs from it
        self.assertEqual(thresholds.local_day(at, ZoneInfo('Pacific/Honolulu')), date(2026, 12, 21))
        self.assertEqual(thresholds.local_day(at, ZoneInfo('Pacific/Auckland')), date(2026, 12, 22))

    def test_the_analysis_dates_snapshots_in_the_configured_zone(self):
        from unittest import mock
        from trainingload.analysis import compute
        got = {}

        def build(*a, **k):
            got.update(k)
            raise LookupError('enough')
        with mock.patch.object(compute.thr, 'build', build), self.assertRaises(LookupError):
            compute.thresholds([], {'thresholds': {}, 'timezone': 'Pacific/Auckland'}, date(2026, 12, 22))
        self.assertEqual(str(got['tz']), 'Pacific/Auckland')

    def test_a_time_stream_with_a_gap_in_it_is_refused(self):
        a = activity('garmin:1', streams={'time': [0, None, 2], 'power': [100, 110, 120]})
        self.assertIn('time must be a number', ' '.join(schema.validate(bundle([a]))[0]))

    def test_a_plans_hours_cant_be_infinite(self):
        from trainingload.plan import build
        for v in (float('inf'), float('nan')):
            meta = dict(mode='generate', weekly_hours={'max': v})
            self.assertTrue(build.check_generate_keys(meta), v)

    def test_true_is_not_a_weight_nor_two_and_a_half_a_count_nor_year_nought_a_day(self):
        from trainingload.ops import commands, queries, strength as op_strength
        from trainingload.platform.errors import DataError
        self.assertTrue(op_strength.parse({'back_squat': True})[-1])
        with TempRoot() as t, self.assertRaisesRegex(DataError, 'whole number'):
            commands.plan_new(t.paths, {'max_key': 2.5}, False, date(2026, 12, 21))
        with self.assertRaisesRegex(DataError, 'too early'):
            queries._range(None, date(1, 1, 1), 28, date(2026, 12, 21))

    def test_two_history_entries_on_one_day_are_a_problem(self):
        cfg = {'thresholds': {'history': [{'from': '2026-01-01', 'ftp_w': 250}, {'from': '2026-01-01', 'lthr': 170}]}}
        self.assertTrue(any('put their values in one' in p for p in config_checks.validate(cfg)))
        cfg = {'thresholds': {'history': [{'from': ['2026-12-19'], 'ftp_w': 254}]}}
        self.assertTrue(config_checks.validate(cfg))   # a bad date, said: not a crash


if __name__ == '__main__':
    unittest.main()
