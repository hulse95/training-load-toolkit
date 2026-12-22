"""A WHOOP data export (synthetic, in WHOOP's own layout): daily resting HR, HRV and sleep by the morning they end,
workouts matched with the same session from Garmin, and the journal never stored."""
import csv, io, os, unittest, zipfile
from datetime import date

from tests.helpers import CONFIG, TempRoot, activity, bundle
from trainingload import sources
from trainingload.cli import analyse
from trainingload.ingestion import service
from trainingload.platform import files
from trainingload.store import extracts, master

CYCLE_HEAD = ['Cycle start time', 'Cycle end time', 'Cycle timezone', 'Recovery score %', 'Resting heart rate (bpm)',
              'Heart rate variability (ms)', 'Skin temp (celsius)', 'Blood oxygen %', 'Day Strain', 'Energy burned (cal)',
              'Max HR (bpm)', 'Average HR (bpm)', 'Sleep onset', 'Wake onset', 'Sleep performance %',
              'Respiratory rate (rpm)', 'Asleep duration (min)', 'In bed duration (min)', 'Light sleep duration (min)',
              'Deep (SWS) duration (min)', 'REM duration (min)', 'Awake duration (min)', 'Sleep need (min)',
              'Sleep debt (min)', 'Sleep efficiency %', 'Sleep consistency %']
WORKOUT_HEAD = ['Cycle start time', 'Cycle end time', 'Cycle timezone', 'Workout start time', 'Workout end time',
                'Duration (min)', 'Activity name', 'Activity Strain', 'Energy burned (cal)', 'Max HR (bpm)',
                'Average HR (bpm)', 'HR Zone 1 %', 'HR Zone 2 %', 'HR Zone 3 %', 'HR Zone 4 %', 'HR Zone 5 %', 'GPS enabled']


def cycle(onset, wake, tz, rhr, hrv, asleep=420):
    v = dict.fromkeys(CYCLE_HEAD, '')
    v.update({'Cycle start time': onset, 'Cycle timezone': tz, 'Resting heart rate (bpm)': rhr,
              'Heart rate variability (ms)': hrv, 'Sleep onset': onset, 'Wake onset': wake, 'Sleep performance %': '90',
              'Asleep duration (min)': asleep, 'Deep (SWS) duration (min)': 100, 'REM duration (min)': 90,
              'Light sleep duration (min)': 230, 'Awake duration (min)': 30, 'Sleep need (min)': 480})
    return [v[h] for h in CYCLE_HEAD]


def workout(start, end, tz, name, avg, mx):
    v = dict.fromkeys(WORKOUT_HEAD, '')
    v.update({'Workout start time': start, 'Workout end time': end, 'Cycle timezone': tz, 'Activity name': name,
              'Average HR (bpm)': avg, 'Max HR (bpm)': mx, 'Energy burned (cal)': '800.0'})
    return [v[h] for h in WORKOUT_HEAD]


def table(head, rows):
    b = io.StringIO()
    w = csv.writer(b)
    w.writerow(head)
    w.writerows(rows)
    return b.getvalue()


def export(path):
    cycles = [cycle('2026-01-01 23:10:00', '2026-01-02 07:00:00', 'UTC+01:00', 52, 60),
              cycle('2026-01-03 00:20:00', '2026-01-03 08:00:00', 'UTC+01:00', 50, 66),
              cycle('2026-01-04 00:00:00', '', 'UTC+01:00', '', '')]   # the watch was off: no night
    workouts = [workout('2026-01-02 18:00:00', '2026-01-02 19:30:00', 'UTC+01:00', 'Cycling', 142, 170),
                workout('2026-01-03 07:00:00', '2026-01-03 07:45:00', 'UTC+01:00', 'Running', 150, 175)]
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('physiological_cycles.csv', table(CYCLE_HEAD, cycles))
        z.writestr('workouts.csv', table(WORKOUT_HEAD, workouts))
        z.writestr('sleeps.csv', 'Cycle start time,Nap\n2026-01-01 23:10:00,false\n')
        z.writestr('journal_entries.csv', 'Cycle start time,Question text,Answered yes,Notes\n2026-01-01,Private?,true,secret\n')
    return path


class WhoopExport(unittest.TestCase):
    def test_reads_days_by_the_morning_and_workouts_in_utc(self):
        with TempRoot() as t:
            z = export(os.path.join(t.dir, 'my_whoop_data_2026_01_05.zip'))
            self.assertEqual(sources._file_adapter_for(z), 'whoop_export')
            b, key, errs, warns, _ = sources.load(z)
            self.assertEqual(errs, [])
            self.assertEqual([(r['date'], r['last_night_avg']) for r in b['hrv']], [('2026-01-02', 60.0), ('2026-01-03', 66.0)])
            self.assertEqual([r['resting_hr'] for r in b['rhr']], [52.0, 50.0])
            self.assertEqual((b['sleep'][0]['bedtime'], b['sleep'][0]['wake_time'], b['sleep'][0]['total_min']), ('23:10', '07:00', 420.0))
            self.assertNotIn('sleep_score', b['sleep'][0])   # sleep performance is not a sleep score
            ride = b['activities'][0]
            self.assertEqual((ride['uid'], ride['sport'], ride['start_local'], ride['start_utc'], ride['duration_s']),
                             ('whoop:20260102T170000', 'ride', '2026-01-02 18:00:00', '2026-01-02 17:00:00', 5400.0))

    def test_a_workouts_distance_and_climb_are_read(self):
        head = WORKOUT_HEAD + ['Distance (meters)', 'Altitude gain (meters)']
        row = workout('2026-01-02 18:00:00', '2026-01-02 19:30:00', 'UTC+01:00', 'Cycling', 142, 170) + ['42000', '350']
        with TempRoot() as t:
            z = os.path.join(t.dir, 'my_whoop_data_2026_01_05.zip')
            with zipfile.ZipFile(z, 'w') as f:
                f.writestr('physiological_cycles.csv', table(CYCLE_HEAD, []))
                f.writestr('workouts.csv', table(head, [row]))
            a = sources.load(z)[0]['activities'][0]
        self.assertEqual((a['distance_m'], a['elev_gain_m']), (42000.0, 350.0))

    def test_only_cycles_and_workouts_are_stored_and_a_repeat_is_recognised(self):
        with TempRoot() as t:
            z = export(os.path.join(t.dir, 'my_whoop_data_2026_01_05.zip'))
            r = service.ingest(t.paths, z)
            e = extracts.find(extracts.load_manifest(t.paths), r['extract_id'])
            self.assertEqual(zipfile.ZipFile(extracts.path_of(t.paths, e)).namelist(), ['physiological_cycles.csv', 'workouts.csv'])
            self.assertTrue(e['trimmed'])
            folder = os.path.join(t.dir, 'my_whoop_data')
            zipfile.ZipFile(z).extractall(folder)
            with self.assertRaisesRegex(service.AlreadyIngested, r['extract_id']):
                service.ingest(t.paths, folder)
            self.assertEqual(len(master.load(t.paths).daily['hrv']), 2)

    def test_the_inbox_takes_the_unzipped_folder(self):
        import contextlib
        from unittest import mock
        from trainingload.cli import tl
        with TempRoot() as t:
            z = export(os.path.join(t.dir, 'my_whoop_data_2026_01_05.zip'))
            os.makedirs(t.paths.inbox)
            zipfile.ZipFile(z).extractall(os.path.join(t.paths.inbox, 'my_whoop_data'))
            with mock.patch.dict(os.environ, {'TRAININGLOAD_ROOT': t.dir}), contextlib.redirect_stdout(io.StringIO()):
                tl.main(['pull', 'inbox', '--no-open'], host=mock.Mock(say=lambda m: None))
            self.assertEqual(os.listdir(t.paths.inbox), [])
            self.assertEqual(len(master.load(t.paths).activities), 2)

    def test_a_workout_garmin_also_recorded_is_one_session_and_lends_it_nothing(self):
        cfg = {**CONFIG, 'source_priority': ['garmin', 'strava'], 'thresholds': {'lthr': 170, 'resting_hr': 45, 'ftp_override_w': 250}}
        with TempRoot(cfg) as t:
            service.ingest(t.paths, t.write('g.json', bundle([   # Garmin's ride has no heart rate
                activity('garmin:1', '2026-01-02 18:02:00', 'ride', 1.45, start_utc='2026-01-02 17:02:00', distance_m=40000)])))
            service.ingest(t.paths, export(os.path.join(t.dir, 'w.zip')))
            out, _ = analyse.run_analysis(t.paths, date(2026, 1, 10))
            acts = {a['start'][:10]: a for a in files.read_csv(os.path.join(out, 'activities.csv'))}
            self.assertEqual(len(acts), 2)   # the ride once, the WHOOP-only run added
            ride = acts['2026-01-02']
            # wrist HR is worse than a strap's: WHOOP's 142 bpm is not copied into Garmin's record
            self.assertEqual((ride['uid'], ride['source_ids'], ride['avg_hr']), ('garmin:1', 'garmin:1 whoop:20260102T170000', ''))
            self.assertEqual(acts['2026-01-03']['uid'], 'whoop:20260103T060000')

    def test_a_strava_zip_is_still_strava(self):
        from tests.test_strava_export import StoredExports
        with TempRoot() as t:
            self.assertEqual(sources._file_adapter_for(StoredExports.make(self, t)), 'strava_export')


if __name__ == '__main__':
    unittest.main()
