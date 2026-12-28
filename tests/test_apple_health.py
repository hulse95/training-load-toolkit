"""The Apple Health export adapter (ADR 0038) against a synthetic export shaped like the Health app's: weigh-ins,
resting HR, sleep and workouts read; HRV, steps, routes, ECGs, clinical records and the profile neither read nor
stored; several apps writing one session or weigh-in counted once."""
import hashlib, os, shutil, time, unittest, zipfile
from datetime import datetime, timedelta, timezone

from tests.helpers import TempRoot
from trainingload import sources
from trainingload.connectors import inbox
from trainingload.ingestion import service
from trainingload.platform.errors import DataError
from trainingload.sources import apple_health, apple_health as ah
from trainingload.store import extracts, master

HK = 'HKQuantityTypeIdentifier'
DTD = '''<!DOCTYPE HealthData [
<!ELEMENT HealthData (ExportDate,Me,(Record|Correlation|Workout|ActivitySummary)*)>
<!ATTLIST HealthData locale CDATA #REQUIRED>
<!ELEMENT Record ((MetadataEntry|HeartRateVariabilityMetadataList)*)>
]>'''


def rec(typ, app, start, value, unit='', end=None):
    return (f'<Record type="{typ}" sourceName="{app}" sourceVersion="17.1" device="&lt;&lt;HKDevice&gt;&gt;" '
            f'unit="{unit}" creationDate="{start}" startDate="{start}" endDate="{end or start}" value="{value}"/>')


def sleep(app, start, end, stage):
    return rec('HKCategoryTypeIdentifierSleepAnalysis', app, start, f'HKCategoryValueSleepAnalysis{stage}', end=end)


def wo(typ, app, start, end, minutes, stats='', meta=''):
    return (f'<Workout workoutActivityType="HKWorkoutActivityType{typ}" duration="{minutes}" durationUnit="min" '
            f'sourceName="{app}" sourceVersion="1" creationDate="{end}" startDate="{start}" endDate="{end}">'
            f'{meta}{stats}<WorkoutEvent type="HKWorkoutEventTypeSegment" date="{start}"/>'
            f'<WorkoutRoute sourceName="{app}"><FileReference path="/workout-routes/route_1.gpx"/></WorkoutRoute>'
            '</Workout>')


def stat(typ, unit, **kw):
    return f'<WorkoutStatistics type="{HK}{typ}" startDate="x" endDate="x" ' + \
        ' '.join(f'{k}="{v}"' for k, v in kw.items()) + f' unit="{unit}"/>'


def meta(key, value):
    return f'<MetadataEntry key="{key}" value="{value}"/>'


Z = '+0000'
BODY = [
    '<ExportDate value="2026-12-15 08:00:00 +0000"/>',
    '<Me HKCharacteristicTypeIdentifierDateOfBirth="1990-01-02" HKCharacteristicTypeIdentifierBiologicalSex="X"/>',
    # weigh-ins: kg from the scale's app, the same weigh-in again from another app, a later one in lb; body fat
    rec(f'{HK}BodyMass', 'Withings', f'2026-12-14 07:00:10 {Z}', '70.0', 'kg'),
    rec(f'{HK}BodyMass', 'Connect', f'2026-12-14 07:00:40 {Z}', '70.02', 'kg'),
    rec(f'{HK}BodyMass', 'Withings', f'2026-12-14 21:00:00 {Z}', '156.528', 'lb'),
    rec(f'{HK}BodyFatPercentage', 'Withings', f'2026-12-14 07:00:10 {Z}', '0.142', '%'),
    rec(f'{HK}BodyMassIndex', 'Withings', f'2026-12-14 07:00:10 {Z}', '23.4', 'count'),
    rec(f'{HK}BodyMass', 'Health', f'2026-12-10 08:00:00 {Z}', '75.0', 'kg'),
    # resting HR: the watch has more days, so it is the primary app; the other fills a day the watch lacks
    rec(f'{HK}RestingHeartRate', 'Watch', f'2026-12-11 10:00:00 {Z}', '47', 'count/min'),
    rec(f'{HK}RestingHeartRate', 'Watch', f'2026-12-13 10:00:00 {Z}', '48', 'count/min'),
    rec(f'{HK}RestingHeartRate', 'Watch', f'2026-12-14 10:00:00 {Z}', '50', 'count/min'),
    rec(f'{HK}RestingHeartRate', 'Oura', f'2026-12-14 10:00:00 {Z}', '44', 'count/min'),
    rec(f'{HK}RestingHeartRate', 'Oura', f'2026-12-12 10:00:00 {Z}', '46', 'count/min'),
    # never read: HRV (SDNN), steps, a weigh-in nested in a correlation
    rec(f'{HK}HeartRateVariabilitySDNN', 'Watch', f'2026-12-14 03:00:00 {Z}', '62', 'ms'),
    rec(f'{HK}StepCount', 'iPhone', f'2026-12-14 12:00:00 {Z}', '900', 'count'),
    f'<Correlation type="HKCorrelationTypeIdentifierBloodPressure" sourceName="Omron" startDate="2026-12-14 08:00:00 {Z}" '
    f'endDate="2026-12-14 08:00:00 {Z}">' + rec(f'{HK}BodyMass', 'Omron', f'2026-12-14 08:00:00 {Z}', '99', 'kg') +
    '</Correlation>',
    # a night: core, deep, REM and a short wake, ending the morning of the 14th; a nap that afternoon is no night
    sleep('Watch', f'2026-12-13 23:00:00 {Z}', f'2026-12-14 01:00:00 {Z}', 'AsleepCore'),
    sleep('Watch', f'2026-12-14 01:00:00 {Z}', f'2026-12-14 02:30:00 {Z}', 'AsleepDeep'),
    sleep('Watch', f'2026-12-14 02:30:00 {Z}', f'2026-12-14 02:45:00 {Z}', 'Awake'),
    sleep('Watch', f'2026-12-14 02:45:00 {Z}', f'2026-12-14 04:15:00 {Z}', 'AsleepREM'),
    sleep('Watch', f'2026-12-14 04:15:00 {Z}', f'2026-12-14 06:30:00 {Z}', 'AsleepCore'),
    sleep('Watch', f'2026-12-14 14:00:00 {Z}', f'2026-12-14 14:40:00 {Z}', 'AsleepCore'),
    sleep('Watch', f'2026-12-12 15:00:00 {Z}', f'2026-12-12 16:30:00 {Z}', 'AsleepCore'),   # a nap on a day with no night
    sleep('Watch', f'2026-12-13 22:30:00 {Z}', f'2026-12-14 06:40:00 {Z}', 'InBed'),
    # the iPhone's own (unspecified) sleep for the same night: the watch is primary
    sleep('iPhone', f'2026-12-13 23:30:00 {Z}', f'2026-12-14 06:00:00 {Z}', 'AsleepUnspecified'),
    # a ride in Zwift, written again by Strava with less data: one session, Zwift's kept
    wo('Cycling', 'Zwift', f'2026-12-15 08:00:00 {Z}', f'2026-12-15 09:45:00 {Z}', 105,
       stat('HeartRate', 'count/min', average='139', minimum='90', maximum='162')
       + stat('DistanceCycling', 'km', sum='52.3') + stat('CyclingPower', 'W', average='182', maximum='410')
       + stat('ActiveEnergyBurned', 'kcal', sum='1105'), meta('HKIndoorWorkout', '1')),
    wo('Cycling', 'Strava', f'2026-12-15 08:00:05 {Z}', f'2026-12-15 09:44:50 {Z}', 104.75,
       stat('HeartRate', 'count/min', average='139')),
    # a run in New York, on the watch: local time from its time zone; elevation in cm; distance in miles
    wo('Running', 'Watch', f'2026-12-12 14:00:00 {Z}', f'2026-12-12 14:35:00 {Z}', 34,
       stat('HeartRate', 'count/min', average='152', maximum='171') + stat('DistanceWalkingRunning', 'mi', sum='4.04'),
       meta('HKTimeZone', 'America/New_York') + meta('HKElevationAscended', '4520 cm') + meta('HKWeatherTemperature', '50 degF')),
    wo('TraditionalStrengthTraining', 'Watch', f'2026-12-14 17:05:00 {Z}', f'2026-12-14 17:50:00 {Z}', 45),
]


def health_zip(path, body=BODY, dtd=DTD, folder=False):
    xml = f'<?xml version="1.0" encoding="UTF-8"?>\n{dtd}\n<HealthData locale="en_GB">\n' + '\n'.join(body) + '\n</HealthData>\n'
    files = {'apple_health_export/export.xml': xml, 'apple_health_export/export_cda.xml': '<ClinicalDocument>secret</ClinicalDocument>',
             'apple_health_export/workout-routes/route_1.gpx': '<gpx><trkpt lat="51.5" lon="-0.1"/></gpx>',
             'apple_health_export/electrocardiograms/ecg_2026-12-01.csv': 'Name,secret'}
    if folder:
        for n, text in files.items():
            p = os.path.join(path, *n.split('/')[1:])
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, 'w', encoding='utf-8') as f:
                f.write(text)
        return path
    with zipfile.ZipFile(path, 'w') as z:
        for n, text in files.items():
            z.writestr(n, text)
    return path


class Read(unittest.TestCase):
    def setUp(self):
        self.t = TempRoot().__enter__()
        self.addCleanup(self.t.__exit__, None, None, None)
        self.zip = health_zip(os.path.join(self.t.dir, 'export.zip'))
        self.b, errs, self.warns = ah.read(self.zip, {})
        self.assertEqual(errs, [])

    def test_weigh_ins_one_row_a_day_the_same_weigh_in_once_and_pounds_in_kg(self):
        w = {r['date']: r for r in self.b['weight']}
        self.assertEqual(sorted(w), ['2026-12-10', '2026-12-14'])   # not the 99 kg inside the blood-pressure reading
        d = w['2026-12-14']
        self.assertEqual((d['weight_kg'], d['min_kg'], d['max_kg'], d['entries']), (71.0, 70.0, 71.0, 2))
        self.assertEqual((d['body_fat_pct'], d['bmi']), (14.2, 23.4))

    def test_resting_hr_from_the_primary_app_and_others_where_it_has_none(self):
        self.assertEqual([(r['date'], r['resting_hr']) for r in self.b['rhr']],
                         [('2026-12-11', 47), ('2026-12-12', 46), ('2026-12-13', 48), ('2026-12-14', 50)])

    def test_a_night_from_its_segments_dated_by_the_morning_and_no_nap(self):
        self.assertEqual(len(self.b['sleep']), 1)
        n = self.b['sleep'][0]
        self.assertEqual((n['date'], n['bedtime'], n['wake_time']), ('2026-12-14', '23:00', '06:30'))
        self.assertEqual((n['total_min'], n['light_min'], n['deep_min'], n['rem_min'], n['awake_min']),
                         (435, 255, 90, 90, 15))

    def test_workouts_one_per_session_with_their_statistics(self):
        acts = {a['sport']: a for a in self.b['activities']}
        self.assertEqual(sorted(acts), ['indoor_ride', 'run', 'strength'])
        ride = acts['indoor_ride']
        self.assertEqual((ride['uid'], ride['avg_hr'], ride['avg_power_w'], ride['distance_m'], ride['calories']),
                         ('apple_health:20261215T080000', 139.0, 182.0, 52300.0, 1105.0))
        run = acts['run']
        self.assertEqual((run['start_local'], run['start_utc']), ('2026-12-12 09:00:00', '2026-12-12 14:00:00'))
        self.assertEqual((run['distance_m'], run['elev_gain_m'], run['max_hr'], run['moving_s']), (6501.7, 45.2, 171.0, 2040.0))
        self.assertEqual((acts['strength']['name'], acts['strength']['sport_raw']), ('Strength training', 'TraditionalStrengthTraining'))
        self.assertTrue(any('1 workouts that another app' in w for w in self.warns), self.warns)
        self.assertTrue(any('SDNN' in w for w in self.warns))
        self.assertNotIn('hrv', {k for k, v in self.b.items() if v})

    def test_progress_is_reported_through_the_file(self):
        seen = []
        ah.read(self.zip, {}, progress=lambda done, total: seen.append((done, total)))
        self.assertTrue(seen)
        self.assertEqual(seen[-1][0], seen[-1][1])

    def test_a_document_declaring_entities_is_refused(self):
        bomb = '<!DOCTYPE HealthData [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;">]>'
        p = health_zip(os.path.join(self.t.dir, 'bomb.zip'), body=['<ExportDate value="&b;"/>'], dtd=bomb)
        b, errs, _ = ah.read(p, {})
        self.assertIsNone(b)
        self.assertIn('declares entities', errs[0])
        with self.assertRaisesRegex(ValueError, 'declares entities'):
            ah.trim(p, os.path.join(self.t.dir, 'out.zip'))


class Store(unittest.TestCase):
    def test_only_what_is_read_is_stored_the_same_bytes_every_time_and_it_reads_the_same(self):
        with TempRoot() as t:
            src = health_zip(os.path.join(t.dir, 'export.zip'))
            a, b = os.path.join(t.dir, 'a.zip'), os.path.join(t.dir, 'b.zip')
            info = ah.trim(src, a)
            ah.trim(src, b)
            def sha(p):
                with open(p, 'rb') as f:
                    return hashlib.sha256(f.read()).hexdigest()
            self.assertEqual(sha(a), sha(b))
            self.assertEqual((info['kept'], info['left_out']), (1, 3))
            with zipfile.ZipFile(a) as z:
                self.assertEqual(z.namelist(), ['export.xml'])
                text = z.read('export.xml').decode()
            for gone in ('DateOfBirth', 'BiologicalSex', 'StepCount', 'SDNN', 'Correlation', 'WorkoutRoute', 'gpx',
                         'Weather', 'device=', 'secret', 'DOCTYPE'):
                self.assertNotIn(gone, text)
            self.assertEqual(ah.stored_digest(a), info['content_sha256'])
            whole, trimmed = ah.read(src, {})[0], ah.read(a, {})[0]
            self.assertEqual({k: v for k, v in trimmed.items() if k != 'meta'}, {k: v for k, v in whole.items() if k != 'meta'})
            self.assertEqual(trimmed['meta']['pulled_at'], whole['meta']['pulled_at'])

    def test_detected_among_the_other_exports(self):
        with TempRoot() as t:
            src = health_zip(os.path.join(t.dir, 'export.zip'))
            self.assertEqual(sources._file_adapter_for(src), 'apple_health_export')
            folder = health_zip(os.path.join(t.dir, 'apple_health_export'), folder=True)
            self.assertEqual(sources.folder_adapter(folder), 'apple_health_export')
            other = os.path.join(t.dir, 'other.zip')
            with zipfile.ZipFile(other, 'w') as z:
                z.writestr('physiological_cycles.csv', 'Cycle start time\n')
            self.assertEqual(sources._file_adapter_for(other), 'whoop_export')

    def test_ingest_stores_it_trimmed_merges_it_and_knows_it_again(self):
        with TempRoot() as t:
            src = health_zip(os.path.join(t.dir, 'export.zip'))
            r = service.ingest(t.paths, src)
            e = extracts.load_manifest(t.paths)['extracts'][-1]
            self.assertEqual((e['adapter'], e['source'], e['n_weight'], e['n_sleep']), ('apple_health_export', 'apple_health', 2, 1))
            self.assertTrue(e['id'].endswith('_apple-health_export'), e['id'])
            self.assertIn('ADR 0038', e['trimmed'])
            m = master.load(t.paths)
            self.assertEqual(float(m.daily['weight'][('2026-12-14', 'apple_health')]['weight_kg']), 71.0)
            self.assertEqual(len(m.activities), 3)
            self.assertTrue(r)
            with self.assertRaises(DataError):   # the same export again: recognised before it is read
                service.ingest(t.paths, src)
            folder = health_zip(os.path.join(t.dir, 'apple_health_export'), folder=True)
            with self.assertRaises(DataError):   # unzipped, it is still the same export
                service.ingest(t.paths, folder)

    def test_the_inbox_takes_the_unzipped_folder(self):
        with TempRoot() as t:
            d = os.path.join(t.dir, 'inbox')
            health_zip(os.path.join(d, 'apple_health_export'), folder=True)
            os.makedirs(os.path.join(d, 'holiday photos'))
            ctx = type('Ctx', (), dict(settings={'folder': d}, paths=t.paths))()
            self.assertEqual([os.path.basename(p.path) for p in inbox.pull(ctx)], ['apple_health_export'])
            shutil.rmtree(d)


ASLEEP = 'HKCategoryValueSleepAnalysisAsleep'


class SleepAndSize(unittest.TestCase):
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


if __name__ == '__main__':
    unittest.main()
