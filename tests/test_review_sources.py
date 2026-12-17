"""Regression tests for the findings of the store and sources review (December 2026)."""
import os, struct, tempfile, time, unittest, zipfile
from datetime import datetime, timedelta, timezone
from unittest import mock

from tests.helpers import TempRoot, activity, bundle, fit_file
from trainingload import sources
from trainingload.ingestion import service
from trainingload.platform import fit
from trainingload.platform.errors import DataError
from trainingload.platform.numbers import to_float
from trainingload.sources import apple_health, garmin, strava_export

HEAD = 'Activity ID,Activity Date,Activity Name,Activity Type,Elapsed Time,Distance,Moving Time,Filename\n'
ROW = '1,"Jan 5, 2026, 7:00:00 AM",A,Ride,3600,30,,\n'
ASLEEP = 'HKCategoryValueSleepAnalysisAsleep'


class Scratch(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = d.name

    def zip(self, *files):
        p = os.path.join(self.dir, 'export.zip')
        with zipfile.ZipFile(p, 'w') as z:
            for name, data in files:
                z.writestr(name, data)
        return p


class AppleHealth(unittest.TestCase):
    def night(self, *segments):
        t = datetime(2026, 1, 5, 23, tzinfo=timezone.utc)
        at = lambda h: t + timedelta(hours=h)
        return apple_health.sleep_nights({'app': [(at(a), at(b), v) for a, b, v in segments]})[0]

    def test_sleep_written_twice_counts_once(self):
        core = (0, 8, ASLEEP + 'Core')
        for extra in (core, (0, 8, ASLEEP + 'Unspecified'), (2, 5, ASLEEP + 'Core')):
            n = self.night(core, extra)
            self.assertEqual((n['total_min'], n['light_min']), (480, 480))
        n = self.night((0, 4, ASLEEP + 'Core'), (4, 5, ASLEEP + 'Deep'), (5.5, 8, ASLEEP + 'Core'))
        self.assertEqual((n['total_min'], n['light_min'], n['deep_min']), (450, 390, 60))

    def test_a_long_history_of_workouts_is_quick(self):
        acts = [dict(start_utc=str(datetime(2010, 1, 1) + timedelta(hours=20 * i)), duration_s=3600.0) for i in range(4000)]
        night = dict(start_utc='2030-01-01 23:30:00', duration_s=7200.0)   # over midnight, and another app's copy
        copy = dict(start_utc='2030-01-02 00:10:00', duration_s=4000.0)
        t0 = time.monotonic()
        kept, dropped = apple_health.one_per_session(acts + [night, copy])
        self.assertLess(time.monotonic() - t0, 3)
        self.assertEqual((len(kept), dropped), (4001, 1))


class Numbers(unittest.TestCase):
    def test_commas(self):
        for text, v in (('1,234.5', 1234.5), ('1,234', 1234), ('1,234,567', 1234567), ('12,5', 12.5), ('5,02', 5.02),
                        ('-0,5', -0.5), ('12345,678', 12345.678), ('1.234,5', 1234.5), ('12.5', 12.5), ('a,b', None)):
            self.assertEqual(to_float(text, thousands=True), v, text)
        self.assertIsNone(to_float('12,5'))


class Garmin(unittest.TestCase):
    def test_a_runner_without_a_cycling_lthr_keeps_the_rest(self):
        th = garmin.thresholds(dict(lthr_running=172, resting_hr=48, run_ftp_w=300, lactate_threshold_speed=0.35))
        self.assertEqual((th['run_lthr'], th['resting_hr'], th['run_ftp_w'], th['lthr']), (172, 48, 300, None))
        self.assertIsNone(garmin.thresholds({}))
        self.assertIsNone(garmin.thresholds(dict(weight_kg=70)))   # no threshold


class UnclosedFit(Scratch):
    def test_a_recording_never_closed_is_read(self):
        whole = fit_file(datetime(2026, 1, 5, 7, tzinfo=timezone.utc), [200] * 1800, [140] * 1800)
        body = whole[14:-2]
        for tail in (b'', b'\0' * 500, b'\x01\x02'):   # cut clean, space the device had set aside, half a record
            data = whole[:4] + struct.pack('<I', 0) + whole[8:12] + b'\0\0' + body + tail
            r = fit.read(data)
            self.assertEqual(len(r['record']), 1800)
            self.assertIn('never closed', r['problems'][0])
        p = os.path.join(self.dir, 'dead.fit')
        with open(p, 'wb') as f:
            f.write(data)
        b, _, errs, warns, _ = sources.load(p)
        self.assertEqual((errs, b['activities'][0]['avg_hr'], b['activities'][0]['np_w']), ([], 140, 200))
        self.assertIn('never closed', ' '.join(warns))

    def test_without_a_summary_the_last_distance_counts(self):
        t0 = int((datetime(2026, 1, 5, 7, tzinfo=timezone.utc) - fit.FIT_EPOCH).total_seconds())
        recs = struct.pack('<BBBHB', 0x40, 0, 0, 20, 3) + bytes((253, 4, 0x86, 3, 1, 0x02, 5, 4, 0x86))
        recs += b''.join(struct.pack('<BIBI', 0, t0 + i, 140, i * 800) for i in range(601))   # 8 m/s
        p = os.path.join(self.dir, 'dead.fit')
        with open(p, 'wb') as f:
            f.write(struct.pack('<BBHI4sH', 14, 0x10, 2100, 0, b'.FIT', 0) + recs)
        a = sources.load(p)[0]['activities'][0]
        self.assertEqual((a['duration_s'], a['distance_m'], a['sport']), (600, 4800, 'unknown'))


class StravaExport(Scratch):
    def load(self, *files, **options):
        return sources.load(self.zip(*files), None, options)

    def test_a_blank_elapsed_time_does_not_reject_the_export(self):
        fit_ = fit_file(datetime(2026, 1, 7, 7, tzinfo=timezone.utc), [200] * 1800, [140] * 1800)
        rows = (ROW + '2,"Jan 6, 2026, 7:00:00 AM",B,Ride,,30,1500,\n' + '3,"Jan 7, 2026, 7:00:00 AM",C,Ride,,30,1500,activities/3.fit\n'
                + '4,"Jan 8, 2026, 7:00:00 AM",D,Ride,,30,,\n')
        b, _, errs, warns, _ = self.load(('activities.csv', HEAD + rows), ('activities/3.fit', fit_))
        self.assertEqual(errs, [])
        self.assertEqual({a['uid']: a['duration_s'] for a in b['activities']},
                         {'strava:1': 3600, 'strava:2': 1500, 'strava:3': 1800})   # its moving time; its file
        self.assertIn('1 activities', ' '.join(w for w in warns if 'no duration' in w))

    def test_only_activities_csv_itself_is_the_list(self):
        files = ('export/flagged_activities.csv', 'x,y\n1,2\n'), ('export/activities.csv', HEAD + ROW)
        self.assertEqual([a['uid'] for a in self.load(*files)[0]['activities']], ['strava:1'])
        out = os.path.join(self.dir, 'out.zip')
        strava_export.trim(self.zip(*files), out)
        self.assertEqual([a['uid'] for a in sources.load(out)[0]['activities']], ['strava:1'])

    def test_an_unknown_time_zone_is_named(self):
        for tz in ('Nowhere/Land', 'Europe', '../etc'):
            with self.assertRaisesRegex(DataError, 'time zone'):
                self.load(('activities.csv', HEAD + ROW), tz=tz)


class FailedStore(unittest.TestCase):
    def test_a_copy_that_fails_leaves_no_folder(self):
        def full(src, dest):
            with open(dest, 'w') as f:
                f.write('half')
            raise OSError(28, 'No space left on device')
        with TempRoot() as t:
            src = t.write('a.json', bundle([activity()]))
            with mock.patch('shutil.copy2', full), self.assertRaises(OSError):
                service.ingest(t.paths, src)
            self.assertEqual(os.listdir(t.paths.extracts), [])
            self.assertEqual(service.ingest(t.paths, src)['after'], 1)


if __name__ == '__main__':
    unittest.main()
