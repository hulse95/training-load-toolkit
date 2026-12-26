"""A Strava account export as Strava writes it (the full activities.csv, repeated headers, files at the top level),
ingested beside Garmin: the same session from both is counted once and links to both; Strava-only sessions are added."""
import csv, gzip, io, os, shutil, tempfile, unittest, zipfile
from datetime import date, datetime, timezone

from tests.helpers import activity, bundle, CONFIG, fit_file, strava_zip, T0, TempRoot
from trainingload.cli import analyse
from trainingload.dashboard.build import activity_links
from trainingload.ingestion import lifecycle, service
from trainingload.platform import files
from trainingload.platform.errors import DataError
from trainingload.store import master
from trainingload import sources
from trainingload.sources import strava_export

# the real activities.csv header (2024-era export): 90-odd columns, several repeated
HEAD = ('Activity ID,Activity Date,Activity Name,Activity Type,Activity Description,Elapsed Time,Distance,Max Heart Rate,'
 'Relative Effort,Commute,Activity Private Note,Activity Gear,Filename,Athlete Weight,Bike Weight,Elapsed Time,Moving Time,'
 'Distance,Max Speed,Average Speed,Elevation Gain,Elevation Loss,Elevation Low,Elevation High,Max Grade,Average Grade,'
 'Average Positive Grade,Average Negative Grade,Max Cadence,Average Cadence,Max Heart Rate,Average Heart Rate,Max Watts,'
 'Average Watts,Calories,Max Temperature,Average Temperature,Relative Effort,Total Work,Number of Runs,Uphill Time,'
 'Downhill Time,Other Time,Perceived Exertion,Type,Start Time,Weighted Average Power,Power Count,Prefer Perceived Exertion,'
 'Perceived Relative Effort,Commute,Total Weight Lifted,From Upload,Grade Adjusted Distance,Weather Observation Time,'
 'Weather Condition,Temperature,Apparent Temperature,Dewpoint,Humidity,Weather Pressure,Wind Speed,Wind Gust,Wind Bearing,'
 'Precipitation Intensity,Sunrise Time,Sunset Time,Moon Phase,Bike,Gear,Precipitation Probability,Precipitation Type,'
 'Cloud Cover,Weather Visibility,UV Index,Weather Ozone,Jump Count,Total Grit,Average Flow,Flagged,Average Elapsed Speed,'
 'Dirt Distance,Newly Explored Distance,Newly Explored Dirt Distance,Activity Count,Total Steps,Carbon Saved,Pool Length,'
 'Training Load,Intensity,Average Grade Adjusted Pace,Timer Time,Total Cycles,Media').split(',')

def row(id, when, name, typ, secs, metres, fn='', hr='', np='', watts='', desc=''):
    vals = []
    seen = {}
    for h in HEAD:
        k = seen[h] = seen.get(h, 0) + 1
        v = {('Activity ID',1): id, ('Activity Date',1): when, ('Activity Name',1): name, ('Activity Type',1): typ,
             ('Activity Description',1): desc, ('Elapsed Time',1): secs, ('Elapsed Time',2): f'{secs}.0',
             ('Distance',1): f'{metres/1000:.2f}', ('Distance',2): f'{metres}.0', ('Moving Time',1): f'{secs-60}.0',
             ('Filename',1): fn, ('Average Heart Rate',1): hr, ('Max Heart Rate',1): '', ('Weighted Average Power',1): np,
             ('Average Watts',1): watts, ('Calories',1): '1,234.0', ('Elevation Gain',1): '512.0', ('Media',1): 'media/x.jpg'}.get((h,k), '')
        vals.append(v)
    return vals

def export(path, rows, members):
    buf = io.StringIO(); w = csv.writer(buf); w.writerow(HEAD); w.writerows(rows)
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('activities.csv', buf.getvalue())          # real exports: at the top level
        for n, d in members.items(): z.writestr(n, d)
        z.writestr('profile.csv', 'Athlete ID\n1\n'); z.writestr('media/x.jpg', b'jpg')
    return path



class TrainerRides(unittest.TestCase):
    def test_a_plain_ride_whose_file_says_indoors_is_an_indoor_ride(self):
        """Strava's export has no trainer flag, so a turbo session reads "Ride"; its FIT file knows (ADR 0039)."""
        at = lambda day: datetime(2026, 1, day, 7, 0, 0, tzinfo=timezone.utc)
        ride = lambda day, sub: fit_file(at(day), [200] * 60, [140] * 60, sub_sport=sub, local_offset_s=0)
        rows = [row(str(i), f'Jan {i}, 2026, 7:00:00 AM', 'Ride', typ, 60, 500, f'activities/{i}.fit')
                for i, typ in ((1, 'Ride'), (2, 'Ride'), (3, 'Ride'), (4, 'Mountain Bike Ride'))]
        members = {f'activities/{i}.fit': ride(i, sub) for i, sub in ((1, 6), (2, 58), (3, 7), (4, 6))}
        with TempRoot(CONFIG) as t:
            service.ingest(t.paths, export(os.path.join(t.dir, 'export_1.zip'), rows, members), None, {'tz': 'UTC'})
            acts = master.load(t.paths).activities
        self.assertEqual([acts[f'strava:{i}']['sport'] for i in range(1, 5)],
                         ['indoor_ride', 'virtual_ride', 'ride', 'mtb_ride'])   # a sport Strava names stands


class StravaExportBesideGarmin(unittest.TestCase):
    def run_both(self, priority):
        cfg = {**CONFIG, 'source_priority': priority, 'thresholds': {'lthr': 170, 'resting_hr': 45, 'ftp_override_w': 250}}
        with TempRoot(cfg) as t:
            service.ingest(t.paths, t.write('g.json', bundle([
                activity('garmin:100', '2026-01-05 07:00:00', 'ride', 2, start_utc='2026-01-05 07:00:00', avg_hr=140, distance_m=60000, race=True),
                activity('garmin:101', '2026-01-07 07:00:00', 'ride', 1.5, start_utc='2026-01-07 07:00:00', avg_hr=135, distance_m=45000),
                activity('garmin:102', '2026-01-08 17:00:00', 'run', 1, start_utc='2026-01-08 17:00:00', avg_hr=150, distance_m=12000)])))
            fitbytes = gzip.compress(fit_file(datetime(2026, 1, 7, 7, 0, 5, tzinfo=timezone.utc), [210] * 5400, [138] * 5400, local_offset_s=0))
            gpx = (b'<?xml version="1.0"?><gpx><trk><trkseg><trkpt lat="1" lon="1"><time>2026-01-05T07:00:03Z</time></trkpt>'
                   b'<trkpt lat="1" lon="1.1"><time>2026-01-05T09:00:00Z</time></trkpt></trkseg></trk></gpx>')
            rows = [row('9001', 'Jan 5, 2026, 7:00:03\u202fAM', 'Morning Ride', 'Ride', 7190, 60100, 'activities/9001.gpx',
                        hr='140.0', desc='Line one,\n"quoted", line two'),
                    row('9002', 'Jan 7, 2026, 7:00:05 AM', 'Power ride', 'Ride', 5400, 45000, 'activities/9002.fit.gz',
                        hr='138.0', np='210.0', watts='205.0'),
                    row('9003', 'Jan 8, 2026, 5:00:00 PM', 'Evening Run', 'Run', 3600, 12000, hr='150.0'),
                    row('9004', 'Mar 3, 2015, 6:30:00 AM', 'Before the Garmin', 'Ride', 3600, 30000)]
            service.ingest(t.paths, export(os.path.join(t.dir, 'export_12345.zip'), rows,
                                               {'activities/9001.gpx': gpx, 'activities/9002.fit.gz': fitbytes}), None, {'tz': 'UTC'})
            out, _ = analyse.run_analysis(t.paths, date(2026, 1, 31))
            return {a['start'][:10]: a for a in files.read_csv(os.path.join(out, 'activities.csv'))}

    def test_garmin_first_keeps_garmin_records_and_adds_strava_links_and_history(self):
        acts = self.run_both(['garmin', 'strava'])
        self.assertEqual(len(acts), 4)                                   # 3 shared sessions counted once, 1 Strava-only
        ride = acts['2026-01-07']
        self.assertEqual((ride['uid'], ride['source'], ride['source_ids']), ('garmin:101', 'garmin+strava', 'garmin:101 strava:9002'))
        self.assertEqual(ride['np'], '210')                           # power the Garmin record lacked, from Strava
        self.assertEqual([l['source'] for l in activity_links(ride['source_ids'])], ['garmin', 'strava'])
        self.assertEqual(acts['2026-01-05']['race'], 'true')            # Garmin's race tag survives the merge
        self.assertEqual(acts['2015-03-03']['uid'], 'strava:9004')      # history from before the Garmin
        self.assertEqual(acts['2015-03-03']['name'], 'Before the Garmin')

    def test_without_a_priority_the_record_with_more_data_wins_but_both_still_link(self):
        acts = self.run_both([])
        self.assertEqual(len(acts), 4)
        self.assertEqual(sorted(acts['2026-01-07']['source_ids'].split()), ['garmin:101', 'strava:9002'])


class UndatedFitFiles(unittest.TestCase):
    """Some indoor apps write FIT times as seconds since the device was switched on (below FIT's MIN_ABSOLUTE)."""
    BOOT = datetime(1989, 12, 31, 5, 0, 0, tzinfo=timezone.utc)   # a few hours after FIT's epoch: a relative clock

    def test_an_export_keeps_the_summary_date_and_the_files_samples(self):
        from trainingload import sources
        with TempRoot() as t:
            data = gzip.compress(fit_file(self.BOOT, [220] * 1800, [150] * 1800, local_offset_s=0))
            z = export(os.path.join(t.dir, 'export_1.zip'),
                       [row('7', 'Mar 4, 2025, 6:15:00 PM', 'Indoor', 'Virtual Ride', 1800, 15000, 'activities/7.fit.gz')],
                       {'activities/7.fit.gz': data})
            b, _, errs, warns, _ = sources.load(z, None, {'tz': 'UTC'})
            a = b['activities'][0]
            self.assertEqual((errs, a['start_local']), ([], '2025-03-04 18:15:00'))
            self.assertEqual(round(a['np_w']), 220)            # from the file's samples (the summary had no power)
            self.assertTrue(a['mean_max_power'])
            self.assertTrue(any('had no date' in w for w in warns))
            self.assertFalse(any('damaged' in w for w in warns))

    def test_a_local_timestamp_of_zero_is_not_an_offset(self):
        # seen in indoor-app files in a real export: activity.local_timestamp = 0, so local time read as 1989
        from trainingload.sources import activity_files
        start = datetime(2024, 2, 14, 10, 20, 35, tzinfo=timezone.utc)
        data = fit_file(start, [200] * 60, [140] * 60, local_offset_s=-int((start - datetime(1989, 12, 31, tzinfo=timezone.utc)).total_seconds()) - 60)
        a = activity_files.parse('x.fit', data, {'tz': 'Europe/London'})[0]
        self.assertEqual((a['start_utc'], a['start_local']), ('2024-02-14 10:20:35', '2024-02-14 10:20:35'))

    def test_a_lone_undated_file_is_refused_with_the_reason(self):
        from trainingload import sources
        with TempRoot() as t:
            path = os.path.join(t.dir, 'indoor.fit')
            with open(path, 'wb') as f:
                f.write(fit_file(self.BOOT, [200] * 60, [140] * 60))
            b, _, errs, _, _ = sources.load(path, None, {'tz': 'UTC'})
            self.assertIsNone(b)
            self.assertIn('has no date', errs[0])


class StoredExports(unittest.TestCase):
    """What a Strava export leaves in extracts/: only its activities (ADR 0016), recognised again in any form."""

    def make(self, t, name='export_1.zip', rows=None):
        fitbytes = gzip.compress(fit_file(datetime(2026, 1, 7, 7, 0, 0, tzinfo=timezone.utc), [210] * 600, [138] * 600, local_offset_s=0))
        rows = rows or [row('9002', 'Jan 7, 2026, 7:00:00 AM', 'Power ride', 'Ride', 600, 5000, 'activities/9002.fit.gz',
                            hr='138.0', desc='private thoughts')]
        z = export(os.path.join(t.dir, name), rows, {'activities/9002.fit.gz': fitbytes, 'messaging.json': b'{"secret": 1}',
                                                       'contacts.csv': b'name\nsomeone\n', 'routes/1.gpx': b'<gpx/>'})
        return z

    def unzipped(self, z, where):
        zipfile.ZipFile(z).extractall(where)
        return where

    def stored(self, t, entry):
        from trainingload.store import extracts
        return zipfile.ZipFile(extracts.path_of(t.paths, entry))

    def test_only_the_activities_are_kept_and_the_same_export_trims_to_the_same_bytes(self):
        from trainingload.sources import strava_export
        from trainingload.platform import files as f_
        with TempRoot() as t:
            z = self.make(t)
            folder = self.unzipped(z, os.path.join(t.dir, 'export_1'))
            a, b = os.path.join(t.dir, 'a.zip'), os.path.join(t.dir, 'b.zip')
            info = strava_export.trim(z, a)
            strava_export.trim(folder, b)
            self.assertEqual(f_.sha256(a), f_.sha256(b))
            names = zipfile.ZipFile(a).namelist()
            self.assertEqual(names, ['activities.csv', 'activities/9002.fit.gz'])
            self.assertEqual(info['kept'], 2)
            text = zipfile.ZipFile(a).read('activities.csv').decode()
            self.assertNotIn('private thoughts', text)
            self.assertNotIn('Activity Description', text)
            self.assertEqual(text.splitlines()[0].split(',').count('Distance'), 2)   # Strava's repeated columns survive

    def test_ingest_stores_the_trimmed_export_and_recognises_it_again_in_either_form(self):
        from trainingload.store import extracts
        with TempRoot() as t:
            z = self.make(t)
            r = service.ingest(t.paths, z)
            e = extracts.find(extracts.load_manifest(t.paths), r['extract_id'])
            self.assertEqual(self.stored(t, e).namelist(), ['activities.csv', 'activities/9002.fit.gz'])
            self.assertTrue(e['trimmed'])
            self.assertEqual((e['source_sha256'], e['source_bytes']), (files.sha256(z), os.path.getsize(z)))
            self.assertTrue(os.path.exists(z))   # your own zip is kept unless you ask
            from unittest import mock
            with mock.patch.object(service, 'load_bundle', side_effect=AssertionError('read before the repeat check')):
                with self.assertRaisesRegex(service.AlreadyIngested, r['extract_id']):
                    service.ingest(t.paths, z)
                with self.assertRaisesRegex(service.AlreadyIngested, r['extract_id']):
                    service.ingest(t.paths, self.unzipped(z, os.path.join(t.dir, 'export_1')))
            self.assertTrue(all(ok for _, ok in extracts.verify(t.paths)))

    def test_a_folder_that_is_not_an_export_is_refused(self):
        with TempRoot() as t:
            os.makedirs(os.path.join(t.dir, 'photos'))
            with self.assertRaisesRegex(DataError, 'not an unzipped Garmin, Strava, WHOOP or Apple Health export'):
                service.ingest(t.paths, os.path.join(t.dir, 'photos'))

    def test_the_inbox_takes_an_unzipped_export_and_clears_a_repeat(self):
        import contextlib, io as io_
        from unittest import mock
        from trainingload.cli import tl
        with TempRoot() as t:
            z = self.make(t)
            inbox = t.paths.inbox
            os.makedirs(inbox)
            self.unzipped(z, os.path.join(inbox, 'export_1'))
            said = []
            host = mock.Mock(say=said.append)
            with mock.patch.dict(os.environ, {'TRAININGLOAD_ROOT': t.dir}), contextlib.redirect_stdout(io_.StringIO()):
                tl.main(['pull', 'inbox', '--no-open'], host=host)
                self.assertEqual(os.listdir(inbox), [])
                shutil.copy(z, inbox)
                tl.main(['pull', 'inbox', '--no-open'], host=host)
            self.assertEqual(os.listdir(inbox), [])
            self.assertTrue(any('already ingested' in x for x in said))

    def test_an_export_stored_whole_is_trimmed_to_the_same_activities_and_older_exports_are_flagged(self):
        from unittest import mock
        from trainingload.store import extracts, master
        with TempRoot() as t:
            z = self.make(t)
            with mock.patch.object(service.sources, 'trimmer', return_value=None):   # as ingested before ADR 0016
                r = service.ingest(t.paths, z)
            man = extracts.load_manifest(t.paths)
            e = extracts.find(man, r['extract_id'])
            self.assertIn('messaging.json', self.stored(t, e).namelist())
            before = master.load(t.paths).activities
            out = lifecycle.trim(t.paths, r['extract_id'])
            self.assertLess(out['bytes_after'], out['bytes_before'])
            e = extracts.find(extracts.load_manifest(t.paths), r['extract_id'])
            self.assertEqual(self.stored(t, e).namelist(), ['activities.csv', 'activities/9002.fit.gz'])
            self.assertEqual(e['source_sha256'], files.sha256(z))
            self.assertTrue(all(ok for _, ok in extracts.verify(t.paths)))
            service.rebuild(t.paths)
            self.assertEqual(master.load(t.paths).activities, before)
            with self.assertRaisesRegex(DataError, 'already trimmed'):
                lifecycle.trim(t.paths, r['extract_id'])
            with self.assertRaises(service.AlreadyIngested):
                service.ingest(t.paths, z)
            newer = self.make(t, 'export_2.zip', rows=[
                row('9002', 'Jan 7, 2026, 7:00:00 AM', 'Power ride', 'Ride', 600, 5000, 'activities/9002.fit.gz'),
                row('9010', 'Feb 1, 2026, 7:00:00 AM', 'Later ride', 'Ride', 3600, 30000)])
            os.utime(newer, (os.path.getmtime(z) + 86400,) * 2)
            r2 = service.ingest(t.paths, newer)
            self.assertEqual([x['by'] for x in lifecycle.superseded_exports(extracts.load_manifest(t.paths))], [r2['extract_id']])


class ReviewFixes(unittest.TestCase):
    """Damaged files, compression changes, interrupted trims, the inbox's own folders, retired repeats."""
    make, unzipped = StoredExports.make, StoredExports.unzipped

    def damaged(self, t, name='export_d.zip'):
        rows = [row('9002', 'Jan 7, 2026, 7:00:00 AM', 'Power ride', 'Ride', 600, 5000, 'activities/9002.fit.gz', hr='138.0'),
                row('9003', 'Jan 9, 2026, 7:00:00 AM', 'Bad file', 'Ride', 600, 5000, 'activities/9003.fit', hr='130.0')]
        fitbytes = gzip.compress(fit_file(datetime(2026, 1, 7, 7, 0, 0, tzinfo=timezone.utc), [210] * 600, [138] * 600, local_offset_s=0))
        z = export(os.path.join(t.dir, name), rows, {'activities/9002.fit.gz': fitbytes, 'activities/9003.fit': b'FITDATA' * 100})
        with open(z, 'rb') as f:
            data = f.read()
        with open(z, 'wb') as f:   # one flipped byte: that member fails its CRC check
            f.write(data.replace(b'FITDATAFITDATA', b'XITDATAFITDATA', 1))
        return z

    def test_a_damaged_activity_file_is_left_out_and_the_rest_ingested(self):
        from trainingload.store import extracts
        with TempRoot() as t:
            r = service.ingest(t.paths, self.damaged(t))
            self.assertEqual(r['after'], 2)   # both activities, the damaged one from its summary
            self.assertTrue(any('damaged' in w and '9003.fit' in w for w in r['warnings']))
            e = extracts.find(extracts.load_manifest(t.paths), r['extract_id'])
            self.assertEqual(e['source_files_unreadable'], ['activities/9003.fit'])

    def test_trim_refuses_a_damaged_export_and_an_interrupted_trim_leaves_it_as_it_was(self):
        from unittest import mock
        from trainingload.store import extracts
        with TempRoot() as t:
            with mock.patch.object(service.sources, 'trimmer', return_value=None):
                bad = service.ingest(t.paths, self.damaged(t))['extract_id']
                good = service.ingest(t.paths, self.make(t))['extract_id']
            with self.assertRaisesRegex(DataError, 'damaged'):
                lifecycle.trim(t.paths, bad)
            with mock.patch.object(service.extracts, 'save_manifest', side_effect=KeyboardInterrupt):
                with self.assertRaises(KeyboardInterrupt):
                    lifecycle.trim(t.paths, good)
            self.assertFalse(extracts.find(extracts.load_manifest(t.paths), good).get('trimmed'))
            self.assertTrue(all(ok for _, ok in extracts.verify(t.paths)))   # file and manifest still agree
            lifecycle.trim(t.paths, good)   # and it works afterwards

    def test_an_export_is_recognised_by_its_contents_whatever_compressed_it(self):
        from unittest import mock
        from trainingload.sources import strava_export
        from trainingload.store import extracts
        with TempRoot() as t:
            z = self.make(t)
            eid = service.ingest(t.paths, z)['extract_id']
            folder = self.unzipped(z, os.path.join(t.dir, 'export_1'))
            with mock.patch.object(strava_export, '_FIXED_TIME', (1999, 1, 1, 0, 0, 0)):   # other zip bytes, same contents
                with self.assertRaisesRegex(service.AlreadyIngested, eid):
                    service.ingest(t.paths, folder)
                man = extracts.load_manifest(t.paths)   # an extract trimmed before content_sha256 was recorded
                del extracts.find(man, eid)['content_sha256']
                extracts.save_manifest(t.paths, man)
                with self.assertRaisesRegex(service.AlreadyIngested, eid):
                    service.ingest(t.paths, folder)

    def test_the_inbox_leaves_other_folders_and_keeps_a_retired_repeat(self):
        import contextlib, io as io_
        from unittest import mock
        from trainingload.cli import tl
        with TempRoot() as t:
            z = self.make(t)
            eid = service.ingest(t.paths, z)['extract_id']
            lifecycle.retire(t.paths, eid)
            os.makedirs(os.path.join(t.paths.inbox, 'processed'))
            shutil.copy(z, t.paths.inbox)
            said = []
            with mock.patch.dict(os.environ, {'TRAININGLOAD_ROOT': t.dir}), contextlib.redirect_stdout(io_.StringIO()):
                tl.main(['pull', 'inbox', '--no-open'], host=mock.Mock(say=said.append))
            self.assertEqual(sorted(os.listdir(t.paths.inbox)), ['export_1.zip', 'processed'])
            self.assertTrue(any('tl data restore ' + eid in x for x in said))
            self.assertFalse(any('processed' in x for x in said))

    def test_a_newer_export_read_without_files_does_not_supersede_one_read_with_them(self):
        from trainingload.store import extracts
        with TempRoot() as t:
            z = self.make(t)
            service.ingest(t.paths, z)
            newer = self.make(t, 'export_2.zip', rows=[
                row('9010', 'Feb 1, 2026, 7:00:00 AM', 'Later ride', 'Ride', 3600, 30000)])
            os.utime(newer, (os.path.getmtime(z) + 86400,) * 2)
            service.ingest(t.paths, newer, None, {'files': 'no'})
            self.assertEqual(lifecycle.superseded_exports(extracts.load_manifest(t.paths)), [])

    def test_ingest_reports_daily_data_too(self):
        from trainingload.cli import ingest as ingest_cli
        self.assertEqual(ingest_cli.merge_summary({'hrv_rows_written': 30, 'activities_unchanged': 2}),
                         '30 HRV nights (2 activities unchanged)')


class Rows(unittest.TestCase):
    """Major: the export adapter had no tests."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.dir)

    def load(self, rows, members=None, km_only=False, **options):
        return sources.load(strava_zip(os.path.join(self.dir, 'export.zip'), rows, members, km_only), None,
                            dict(tz='UTC', **options))

    def test_summaries_units_and_estimated_power(self):
        b, key, errs, warns, opts = self.load([
            dict(id=1, date='Jan 5, 2026, 6:00:00 AM', type='Ride', elapsed=3600, metres=30000, np=210, watts=200, hr=140),
            dict(id=2, date='Jan 6, 2026, 6:00:00 PM', type='Virtual Ride', elapsed=1800, metres=15000, watts=180),
            dict(id=3, date='Jan 7, 2026, 6:00:00 AM', type='Pickleball', elapsed=3600, metres=0)], files='no')
        self.assertEqual((key, errs), ('strava_export', []))
        a = {x['uid']: x for x in b['activities']}
        self.assertEqual(a['strava:1']['distance_m'], 30000)          # the repeated Distance column is metres
        self.assertEqual((a['strava:1']['np_w'], a['strava:1']['avg_power_w']), (210, 200))
        self.assertNotIn('avg_power_w', a['strava:2'])               # no Weighted Average Power: Strava's estimate
        self.assertEqual(a['strava:2']['start_local'], '2026-01-06 18:00:00')
        self.assertEqual(a['strava:3']['sport'], 'racket')
        self.assertEqual(a['strava:1']['calories'], 1234)            # "1,234"
        self.assertEqual(b['meta']['mode'], 'full')
        self.assertTrue(any('estimated power' in w for w in warns))

    def test_single_distance_column_is_kilometres(self):
        b, _, errs, warns, _ = self.load([dict(id=1, date='Jan 5, 2026, 6:00:00 AM', type='Run', elapsed=1800,
                                                metres=5000)], km_only=True, files='no')
        self.assertEqual(b['activities'][0]['distance_m'], 5000)
        self.assertTrue(any('kilometres' in w for w in warns))

    def test_activity_files_give_streams_and_device_time(self):
        rows = [dict(id=9, date='Jan 5, 2026, 6:00:00 AM', type='Ride', elapsed=600, metres=5000, file='activities/9.fit.gz')]
        b, _, errs, warns, _ = self.load(rows, {'activities/9.fit.gz': gzip.compress(fit_file(T0, [200] * 600, [150] * 600))})
        a = b['activities'][0]
        self.assertEqual(errs, [])
        self.assertEqual(a['start_local'], '2026-01-05 07:00:00')    # the device's local time, not tz=UTC
        self.assertAlmostEqual(a['np_w'], 200)                       # derived from the file's stream
        self.assertEqual(a['avg_hr'], 150)

    def test_damaged_files_are_reported(self):
        """Minor: corruption inside an export was silent."""
        bad = bytearray(fit_file(T0, [200] * 60, [150] * 60)); bad[-1] ^= 0xFF
        rows = [dict(id=9, date='Jan 5, 2026, 6:00:00 AM', type='Ride', elapsed=60, metres=500, file='activities/9.fit')]
        _, _, errs, warns, _ = self.load(rows, {'activities/9.fit': bytes(bad)})
        self.assertEqual(errs, [])
        self.assertTrue(any('damaged' in w for w in warns), warns)

    def test_bad_date_and_wrong_zip_rejected(self):
        _, _, errs, _, _ = self.load([dict(id=1, date='someday', type='Ride', elapsed=60, metres=1)], files='no')
        self.assertTrue(errs)
        import zipfile
        with zipfile.ZipFile(os.path.join(self.dir, 'other.zip'), 'w') as z:
            z.writestr('readme.txt', 'hi')
        self.assertTrue(sources.load(os.path.join(self.dir, 'other.zip'), None, {})[2])


COLUMNS = 'Activity ID,Activity Date,Activity Name,Activity Type,Elapsed Time,Distance,Moving Time,Filename\n'
ROW = '1,"Jan 5, 2026, 7:00:00 AM",A,Ride,3600,30,,\n'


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


class OddRows(Scratch):
    def load(self, *files, **options):
        return sources.load(self.zip(*files), None, options)

    def test_a_blank_elapsed_time_does_not_reject_the_export(self):
        fit_ = fit_file(datetime(2026, 1, 7, 7, tzinfo=timezone.utc), [200] * 1800, [140] * 1800)
        rows = (ROW + '2,"Jan 6, 2026, 7:00:00 AM",B,Ride,,30,1500,\n' + '3,"Jan 7, 2026, 7:00:00 AM",C,Ride,,30,1500,activities/3.fit\n'
                + '4,"Jan 8, 2026, 7:00:00 AM",D,Ride,,30,,\n')
        b, _, errs, warns, _ = self.load(('activities.csv', COLUMNS + rows), ('activities/3.fit', fit_))
        self.assertEqual(errs, [])
        self.assertEqual({a['uid']: a['duration_s'] for a in b['activities']},
                         {'strava:1': 3600, 'strava:2': 1500, 'strava:3': 1800})   # its moving time; its file
        self.assertIn('1 activities', ' '.join(w for w in warns if 'no duration' in w))

    def test_only_activities_csv_itself_is_the_list(self):
        files = ('export/flagged_activities.csv', 'x,y\n1,2\n'), ('export/activities.csv', COLUMNS + ROW)
        self.assertEqual([a['uid'] for a in self.load(*files)[0]['activities']], ['strava:1'])
        out = os.path.join(self.dir, 'out.zip')
        strava_export.trim(self.zip(*files), out)
        self.assertEqual([a['uid'] for a in sources.load(out)[0]['activities']], ['strava:1'])

    def test_an_unknown_time_zone_is_named(self):
        for tz in ('Nowhere/Land', 'Europe', '../etc'):
            with self.assertRaisesRegex(DataError, 'time zone'):
                self.load(('activities.csv', COLUMNS + ROW), tz=tz)


if __name__ == '__main__':
    unittest.main()
