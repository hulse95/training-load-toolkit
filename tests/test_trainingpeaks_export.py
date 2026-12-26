"""TrainingPeaks' Workout Summary export (synthetic): workouts done, by the day, each counted once with the other sources' (ADR 0105)."""
import csv, io, os, unittest, zipfile

from tests.helpers import TempRoot, activity
from trainingload import sources
from trainingload.domain import checks, combine
from trainingload.ingestion import service
from trainingload.store import extracts, master

HEAD = ['Title', 'WorkoutType', 'WorkoutDescription', 'PlannedDuration', 'PlannedDistanceInMeters', 'WorkoutDay', 'CoachComments',
        'DistanceInMeters', 'PowerAverage', 'PowerMax', 'Energy', 'AthleteComments', 'TimeTotalInHours', 'HeartRateAverage', 'HeartRateMax',
        'IF', 'TSS', 'Rpe', 'Feeling']


def row(day, kind, hours, **more):
    return {'Title': f'{kind} session', 'WorkoutType': kind, 'WorkoutDay': day, 'TimeTotalInHours': hours, 'WorkoutDescription': 'the plan',
            'CoachComments': 'coach secret', 'AthleteComments': 'athlete secret,\nover two lines', **more}


ROWS = [row('2026-01-05', 'Bike', 1.5, PowerAverage=190, HeartRateAverage=138, IF=0.8, TSS=96, Rpe=6, Feeling=3, DistanceInMeters=45000),
        row('2026-01-05', 'Bike', 0.5),
        row('2026-01-06', 'Run', 1.0, HeartRateAverage=150, TSS=71),
        row('2026-01-07', 'Run', '', PlannedDuration=1),
        row('2026-01-08', 'Day Off', '')]


def text(rows=ROWS, sep=','):
    out = io.StringIO()
    w = csv.DictWriter(out, HEAD, restval='', delimiter=sep)
    w.writeheader()
    w.writerows(rows)
    return '\ufeff' + out.getvalue()


class TrainingPeaksExport(unittest.TestCase):
    def setUp(self):
        self.t = TempRoot()
        self.t.__enter__()
        self.addCleanup(self.t.__exit__)

    def put(self, content=None, name='workouts.csv'):
        path = os.path.join(self.t.dir, name)
        with open(path, 'w', encoding='utf-8', newline='') as f:
            f.write(content or text())
        return path

    def held(self):
        return sorted(master.load(self.t.paths).activities.values(), key=lambda a: (a['start_local'], -a['duration_s']))

    def test_reads_what_was_done_and_only_power_based_tss(self):
        self.assertEqual(service.ingest(self.t.paths, self.put())['adapter'], 'trainingpeaks_export')
        ride, short, run = self.held()
        self.assertEqual([a['uid'].rsplit('-', 1)[0] for a in (ride, short, run)],
                         ['trainingpeaks:20260105-bike', 'trainingpeaks:20260105-bike', 'trainingpeaks:20260106-run'])
        self.assertEqual((ride['duration_s'], ride['vendor_tss'], ride['avg_power_w'], ride['day_only']), (5400, 96, 190, True))
        self.assertEqual((ride['rated_effort'], ride['rated_feel']), (6, 4))   # 3 of 1 (strong) to 9 (weak): strong
        self.assertNotIn('vendor_tss', run)   # from heart rate: ours is worked out from the thresholds in force

    def test_stores_no_comments_and_the_zip_is_the_same_export(self):
        eid = service.ingest(self.t.paths, self.put())['extract_id']
        with zipfile.ZipFile(extracts.path_of(self.t.paths, extracts.find(extracts.load_manifest(self.t.paths), eid))) as z:
            held = b''.join(z.read(n) for n in z.namelist())
        self.assertNotIn(b'secret', held)
        self.assertNotIn(b'the plan', held)
        zipped = os.path.join(self.t.dir, 'export.zip')
        with zipfile.ZipFile(zipped, 'w') as z:
            z.writestr('workouts.csv', text())
        with self.assertRaises(service.AlreadyIngested):
            service.ingest(self.t.paths, zipped)

    def test_semicolons_and_decimal_commas(self):
        service.ingest(self.t.paths, self.put(text([row('2026-01-05', 'Bike', '1,25')], ';')))
        self.assertEqual([a['duration_s'] for a in self.held()], [4500])

    def test_a_newer_export_replaces_the_days_it_covers_whichever_is_read_first(self):
        long, short, later = row('2026-01-05', 'Bike', 2, PowerAverage=200, IF=0.8, TSS=128), row('2026-01-05', 'Bike', 0.5), row('2026-01-09', 'Run', 1)
        before = row('2026-01-02', 'Run', 1)
        old, new = self.put(text([before, long, short, later]), 'old.csv'), self.put(text([short, later]), 'new.csv')   # the long ride was deleted there
        os.utime(old, (1767970000, 1767970000))
        os.utime(new, (1768570000, 1768570000))
        for order in ((old, new), (new, old)):
            with self.subTest(first=os.path.basename(order[0])), TempRoot() as t:
                for p in order:
                    service.ingest(t.paths, p)
                got = sorted((a['start_local'][:10], a['duration_s'], a.get('vendor_tss')) for a in master.load(t.paths).activities.values())
                self.assertEqual(got, [('2026-01-02', 3600, None), ('2026-01-05', 1800, None), ('2026-01-09', 3600, None)])

    def test_exports_in_one_zip_that_cover_the_same_weeks_count_a_workout_once(self):
        path = os.path.join(self.t.dir, 'both.zip')
        twice = row('2026-01-06', 'Run', 1)   # two just alike in one file are two
        with zipfile.ZipFile(path, 'w') as z:
            z.writestr('a.csv', text([row('2026-01-05', 'Bike', 2), twice, twice]))
            z.writestr('b.csv', text([twice, twice, row('2026-01-07', 'Bike', 1)]))
        service.ingest(self.t.paths, path)
        self.assertEqual([a['start_local'][:10] for a in self.held()], ['2026-01-05', '2026-01-06', '2026-01-06', '2026-01-07'])

    def test_a_value_that_is_no_number_is_left_out(self):
        service.ingest(self.t.paths, self.put(text([row('2026-01-05', 'Bike', 1, PowerAverage='NaN'), row('2026-01-06', 'Bike', 'inf')])))
        self.assertEqual([(a['duration_s'], a.get('avg_power_w')) for a in self.held()], [(3600, None)])

    def test_another_csv_is_not_taken_for_one(self):
        self.assertFalse(sources.FILE_ADAPTERS['trainingpeaks_export'].claims(self.put('Date,Weight\n2026-01-05,70\n')))


def day(uid, sport, secs, d='2026-01-05'):
    return activity(uid, f'{d} 12:00:00', sport, secs / 3600, day_only=True)


def timed(uid, start, secs, sport='ride'):
    return activity(uid, start, sport, secs / 3600)


class CountedOnce(unittest.TestCase):
    def kept(self, *acts):
        return [a['uid'] for a in combine.dedupe(list(acts), {})[0]]

    def test_the_session_of_that_day_sport_and_length(self):
        ride = timed('garmin:1', '2026-01-05 06:30:00', 5500)
        self.assertEqual(self.kept(ride, day('trainingpeaks:a', 'ride', 5400)), ['garmin:1'])
        self.assertEqual(len(self.kept(ride, day('trainingpeaks:a', 'ride', 1800))), 2)              # another ride
        self.assertEqual(len(self.kept(ride, day('trainingpeaks:a', 'run', 4600))), 2)               # another sport
        self.assertEqual(len(self.kept(ride, day('trainingpeaks:a', 'ride', 5400, '2026-01-06'))), 2)   # another day
        self.assertEqual(self.kept(ride, day('trainingpeaks:a', 'unknown', 5500)), ['garmin:1'])     # the same length exactly

    def test_a_second_ride_of_the_day_is_kept_where_two_sources_hold_the_first(self):
        a = timed('garmin:1', '2026-01-05 06:30:00', 3600)
        b = timed('strava:1', '2026-01-05 06:30:00', 3600)
        kept = self.kept(a, b, day('trainingpeaks:a', 'ride', 3600), day('trainingpeaks:b', 'ride', 3500))
        self.assertEqual(kept, ['garmin:1', 'trainingpeaks:b'])

    def test_a_ride_one_source_has_whole_and_the_other_in_two(self):
        halves = [timed('garmin:1', '2026-01-05 07:00:00', 3600), timed('garmin:2', '2026-01-05 08:10:00', 3500)]
        self.assertEqual(self.kept(*halves, day('trainingpeaks:a', 'ride', 7200)), ['garmin:1', 'garmin:2'])
        whole = timed('garmin:1', '2026-01-05 07:00:00', 7200)
        parts = [day('trainingpeaks:a', 'ride', 3600), day('trainingpeaks:b', 'ride', 3500)]
        self.assertEqual(self.kept(whole, *parts), ['garmin:1'])
        self.assertEqual(self.kept(whole, day('trainingpeaks:a', 'ride', 5400), day('trainingpeaks:b', 'ride', 1800)), ['garmin:1'])   # one alone is alike
        self.assertEqual(len(self.kept(whole, day('trainingpeaks:a', 'ride', 2400), day('trainingpeaks:b', 'ride', 1800))), 3)       # they don't add up

    def test_noon_is_not_a_time_to_compare(self):
        lunch = timed('garmin:1', '2026-01-05 12:00:00', 3600, sport='strength')
        rides = [day('trainingpeaks:a', 'ride', 5400), day('trainingpeaks:b', 'ride', 5000)]
        self.assertEqual(len(self.kept(lunch, *rides)), 3)
        rows = [dict(a=a, hours=1) for a in (lunch, *rides)]
        self.assertEqual(checks.overlaps(rows), [])
        whoop = timed('whoop:1', '2026-01-05 12:10:00', 1200, sport='strength')
        self.assertIn('whoop:1', self.kept(rides[0], whoop))   # a fallback overlaps nothing without a time


if __name__ == '__main__':
    unittest.main()
