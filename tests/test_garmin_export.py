"""A Garmin account export (synthetic, in the layout other importers found in real ones): activities, sleep and resting HR read,
nothing else stored, and what Garmin Connect itself gave never replaced (ADR 0105)."""
import json, os, unittest, zipfile
from datetime import datetime, timezone
from unittest import mock

from tests.helpers import TempRoot, activity, bundle
from trainingload import sources
from trainingload.ingestion import service
from trainingload.platform.errors import DataError
from trainingload.sources import garmin_export
from trainingload.store import extracts, master


def ms(text):
    return datetime.fromisoformat(text).replace(tzinfo=timezone.utc).timestamp() * 1000


def summary(i, start, kind='running', secs=3600, metres=10000, **more):
    """One activity in the export's own units: centimetres, milliseconds, 4.19ths of a kcal; times as epoch ms."""
    return dict(activityId=i, name=f'Session {i}', activityType=kind, startTimeGmt=ms(start), startTimeLocal=ms(start) + 3600e3,
                duration=secs * 1000.0, movingDuration=secs * 1000.0, elapsedDuration=secs * 1000.0, distance=metres * 100.0,
                elevationGain=12000.0, avgHr=141.0, maxHr=163.0, calories=2514.0, startLongitude=1.5, startLatitude=2.5,
                locationName='Secretville', **more)


NIGHT = dict(calendarDate='2026-01-06', sleepStartTimestampGMT='2026-01-05T22:30:00.0', sleepEndTimestampGMT='2026-01-06T06:00:00.0',
             deepSleepSeconds=5400, lightSleepSeconds=14400, remSleepSeconds=5400, awakeSleepSeconds=1800, sleepScores={'overallScore': 81, 'feedback': 'private'})


def export(path, acts, under='DI_CONNECT/'):
    fit, well = f'{under}DI-Connect-Fitness/', f'{under}DI-Connect-Wellness/'
    parts = [acts[:1], acts[1:]]   # a long history comes in several files
    with zipfile.ZipFile(path, 'w') as z:
        for n, part in enumerate(parts):
            z.writestr(f'{fit}someone_{n}_summarizedActivities.json', json.dumps([{'summarizedActivitiesExport': part}]))
        z.writestr(f'{well}2026_sleepData.json', json.dumps([NIGHT, dict(calendarDate='2026-01-07')]))
        z.writestr(f'{under}DI-Connect-Aggregator/UDSFile_2026.json', json.dumps([dict(calendarDate='2026-01-06', restingHeartRate=48, totalSteps=9000)]))
        z.writestr(f'{under}DI-Connect-User/user_profile.json', '{"email": "someone@example.com"}')
    return path


class GarminExport(unittest.TestCase):
    def setUp(self):
        self.t = TempRoot()
        self.t.__enter__()
        self.addCleanup(self.t.__exit__)
        self.zip = os.path.join(self.t.dir, 'garmin.zip')
        self.acts = [summary(11, '2026-01-05T07:00:00'), summary(12, '2026-01-06T07:00:00', 'road_biking', 7200, 60000, avgPower=182.0)]

    def ingest(self, **kw):
        return service.ingest(self.t.paths, export(self.zip, self.acts, **kw))

    def test_reads_activities_sleep_and_resting_heart_rate_in_the_right_units(self):
        self.assertEqual(self.ingest()['adapter'], 'garmin_export')
        m = master.load(self.t.paths)
        run = m.activities['garmin:11']
        self.assertEqual((run['start_local'], run['start_utc'], run['sport']), ('2026-01-05 08:00:00', '2026-01-05 07:00:00', 'run'))
        self.assertEqual((run['duration_s'], run['distance_m'], run['elev_gain_m'], round(run['calories'])), (3600, 10000, 120, 600))
        self.assertEqual(m.activities['garmin:12']['avg_power_w'], 182)
        night = m.daily['sleep'][('2026-01-06', 'garmin')]
        self.assertEqual((float(night['total_min']), float(night['awake_min']), float(night['sleep_score'])), (420, 30, 81))
        self.assertEqual(float(m.daily['rhr'][('2026-01-06', 'garmin')]['resting_hr']), 48)
        self.assertEqual(len(m.daily['sleep']), 1)   # the day without a night is no night

    def test_stores_no_places_profile_or_words(self):
        eid = self.ingest()['extract_id']
        man = extracts.load_manifest(self.t.paths)
        with zipfile.ZipFile(extracts.path_of(self.t.paths, extracts.find(man, eid))) as z:
            held = b''.join(z.read(n) for n in z.namelist())
        for word in (b'Longitude', b'Secretville', b'example.com', b'private', b'totalSteps'):
            self.assertNotIn(word, held)

    def test_the_unzipped_folder_is_the_same_export(self):
        self.ingest()
        folder = os.path.join(self.t.dir, 'unzipped')
        with zipfile.ZipFile(self.zip) as z:
            z.extractall(folder)
        self.assertEqual(sources.folder_adapter(folder), 'garmin_export')
        with self.assertRaises(service.AlreadyIngested):
            service.ingest(self.t.paths, folder)

    def test_never_replaces_what_garmin_connect_gave_whichever_came_first(self):
        pulled = bundle([activity('garmin:11', '2026-01-05 08:00:00', 'run', duration_s=3601, distance_m=10012.0)], source='garmin')
        for first in ('export', 'pull'):
            with self.subTest(first=first), TempRoot() as t:
                steps = [lambda t=t: service.ingest(t.paths, export(os.path.join(t.dir, 'g.zip'), self.acts)),
                         lambda t=t: service.ingest(t.paths, t.write('b.json', pulled))]
                for step in steps if first == 'export' else reversed(steps):
                    step()
                for _ in range(2):
                    a = master.load(t.paths).activities['garmin:11']
                    self.assertEqual((a['duration_s'], a['distance_m'], a['elev_gain_m']), (3601, 10012, 120))
                    service.rebuild(t.paths)

    def test_the_first_pull_after_an_export_still_asks_for_all_history(self):
        self.ingest()
        w = service.window(self.t.paths, 'garmin')
        self.assertEqual((w['mode'], w['since']), ('full', None))

    def test_refuses_an_export_whose_units_are_not_the_ones_known(self):
        for a in self.acts:
            a['distance'] /= 100   # metres, as the web gives them
        with self.assertRaisesRegex(Exception, 'Rejected|rejected') as e:
            self.ingest()
        self.assertIn('other units than expected', str(getattr(e.exception, 'details', '')) + str(e.exception))
        self.assertEqual(len(master.load(self.t.paths).activities), 0)

    def test_a_record_of_the_wrong_shape_costs_only_itself(self):
        nan = float('nan')
        self.acts += [dict(summary(13, '2026-01-07T07:00:00'), activityId='abc'), dict(summary(14, '2026-01-08T07:00:00'), activityId=nan),
                      dict(summary(15, '2026-01-09T07:00:00'), avgHr=nan)]
        self.ingest()
        acts = master.load(self.t.paths).activities
        self.assertEqual(sorted(acts), ['garmin:11', 'garmin:12', 'garmin:15'])
        self.assertIsNone(acts['garmin:15'].get('avg_hr'))

    def test_an_export_in_a_layout_not_known_is_refused(self):
        with zipfile.ZipFile(self.zip, 'w') as z:
            z.writestr('DI_CONNECT/DI-Connect-Fitness/x_summarizedActivities.json', json.dumps([[1], 'x', {'summarizedActivitiesExport': 5}]))
        with self.assertRaises(DataError) as e:
            service.ingest(self.t.paths, self.zip)
        self.assertIn('layout', ' '.join(e.exception.details))

    def test_an_adapter_that_trips_over_a_file_refuses_it_by_name(self):
        export(self.zip, self.acts)
        with mock.patch.object(garmin_export, '_night', side_effect=TypeError('odd')), self.assertRaises(DataError) as e:
            service.ingest(self.t.paths, self.zip)
        self.assertIn('malformed', ' '.join(e.exception.details))

    def test_a_strava_or_whoop_zip_is_not_taken_for_one(self):
        with zipfile.ZipFile(self.zip, 'w') as z:
            z.writestr('activities.csv', 'Activity ID\n')
        self.assertEqual(sources.trimmer(self.zip).KEY, 'strava_export')


if __name__ == '__main__':
    unittest.main()
