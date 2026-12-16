"""Regression tests for the 2026-12-06 code review findings: one test (or class) per finding."""
import gzip, os, shutil, tempfile, unittest
from datetime import date
from unittest import mock

from tests.helpers import CONFIG, T0, TempRoot, activity, bundle, fit_file, strava_zip
from trainingload import sources
from trainingload.cli import analyse
from trainingload.domain import combine, schema
from trainingload.ingestion import service
from trainingload.platform import config, files
from trainingload.platform.errors import ConfigError, DataError
from trainingload.plan import build as plan_build
from trainingload.platform import fit
from trainingload.store import cache, extracts, master


class BundleValidation(unittest.TestCase):
    """Blocker: daily rows and thresholds reached the master unchecked, then broke every analysis and rebuild."""

    def errors(self, **kw):
        return schema.validate(bundle([activity()], **kw))[0]

    def test_daily_dates_and_numbers(self):
        self.assertTrue(self.errors(rhr=[{'date': '06/12/2026', 'resting_hr': 50}]))
        self.assertTrue(self.errors(rhr=[{'date': '2026-12-06', 'resting_hr': 'abc'}]))
        self.assertTrue(self.errors(hrv=['not a row']))
        self.assertEqual(self.errors(rhr=[{'date': '2026-12-06', 'resting_hr': '50'}],   # CSV-style string numbers
                                     sleep=[{'date': '2026-12-06', 'total_min': 420, 'quality': 'GOOD', 'bedtime': '23:10'}]), [])

    def test_thresholds(self):
        self.assertTrue(self.errors(thresholds={'ftp_w': '250'}))
        self.assertTrue(self.errors(thresholds={'ftp_w': 250, 'ftp_date': 'last week'}))
        self.assertEqual(self.errors(thresholds={'ftp_w': 250, 'ftp_date': '2026-01-01'}), [])

    def test_meta_cannot_steer_paths_or_ids(self):
        for meta in ({'pulled_at': '../../evil'}, {'source': '../x'}, {'source': 'Strava'}, {'mode': 'everything'},
                     {'since': 'yesterday'}):
            b = bundle([activity()])
            b['meta'].update(meta)
            self.assertTrue(schema.validate(b)[0], meta)

    def test_rejected_at_ingest_so_nothing_is_stored(self):
        with TempRoot() as t:
            with self.assertRaises(DataError):
                service.ingest(t.paths, t.write('a.json', bundle([activity()], rhr=[{'date': '06/12/2026'}])))
            self.assertFalse(os.path.exists(t.paths.manifest))

    def test_missing_start_local_is_an_error_not_a_crash(self):
        b = bundle([{'uid': 'x:1', 'source': 'x', 'source_id': '1'}])
        b['meta']['since'] = '2026-01-01'
        self.assertTrue(schema.validate(b)[0])

    def test_store_never_leaves_extracts_even_if_validation_is_bypassed(self):
        with TempRoot() as t:
            src = t.write('a.json', {})
            eid, dest = extracts.store(t.paths, src, '../../evil')
            self.assertTrue(os.path.realpath(dest).startswith(os.path.realpath(t.paths.extracts) + os.sep))
            self.assertRegex(eid, r'^\d{4}-\d{2}-\d{2}-\d{2}-\d{2}$')


class SplitRecordings(unittest.TestCase):
    """Major: two activities from one source, bridged by another source's single record, became one."""

    def setUp(self):
        self.acts = [activity('garmin:1', '2026-01-05 07:00:00', hours=1, avg_hr=140),
                     activity('garmin:2', '2026-01-05 08:05:00', hours=1, avg_hr=150),
                     activity('file:x', '2026-01-05 07:00:00', hours=2.1)]

    def hours(self, priority):
        kept, merges = combine.dedupe(self.acts, {'source_priority': priority})
        return [a['uid'] for a in kept], round(sum(a['duration_s'] for a in kept) / 3600, 1), merges

    def test_preferred_source_with_two_records_keeps_both(self):
        uids, h, merges = self.hours(['garmin', 'file'])
        self.assertEqual((uids, h), (['garmin:1', 'garmin:2'], 2.0))
        self.assertEqual(merges[0]['dropped'], ['file:x'])

    def test_preferred_single_record_replaces_both(self):
        uids, h, _ = self.hours(['file', 'garmin'])
        self.assertEqual((uids, h), (['file:x'], 2.1))

    def test_parts_that_follow_each_other_are_not_one_recording(self):
        kept, dropped, doubtful = combine.one_recording(self.acts[:2])
        self.assertEqual(([a['uid'] for a in kept], dropped, doubtful), (['garmin:1', 'garmin:2'], [], []))

    def test_no_field_filling_across_unequal_records(self):
        kept, _ = combine.dedupe(self.acts, {'source_priority': ['file', 'garmin']})
        self.assertNotIn('avg_hr', kept[0])   # one ride's HR is not the whole ride's


class TwoDevicesOneRide(unittest.TestCase):
    """ADR 0041: a watch and a bike computer on one ride, both synced to one source, counted twice."""
    def one(self, *acts):
        kept, dropped, doubtful = combine.one_recording(list(acts))
        return {a['uid']: a for a in kept}, [x['dropped'] for x in dropped], doubtful

    def test_the_one_with_power_is_kept_and_gains_the_heart_rate(self):
        kept, dropped, _ = self.one(activity('garmin:watch', '2026-01-05 07:00:00', hours=2.05, avg_hr=140),
                                    activity('garmin:bike', '2026-01-05 07:00:05', hours=2, np_w=200))
        self.assertEqual((list(kept), dropped), (['garmin:bike'], ['garmin:watch']))
        self.assertEqual((kept['garmin:bike']['avg_hr'], kept['garmin:bike']['merged_from']), (140, ['garmin:watch']))

    def test_a_long_recording_beats_the_pieces_of_another_even_after_a_stop(self):
        # 2 h of riding with an hour's stop: duration_s alone would end it before the second piece
        kept, dropped, _ = self.one(activity('garmin:whole', '2026-01-05 07:00:00', hours=2, elapsed_s=10800),
                                    activity('garmin:a', '2026-01-05 07:00:00', hours=1, np_w=200),
                                    activity('garmin:b', '2026-01-05 09:10:00', hours=0.8))
        self.assertEqual((list(kept), sorted(dropped)), (['garmin:whole'], ['garmin:a', 'garmin:b']))
        self.assertNotIn('np_w', kept['garmin:whole'])   # half a ride's power is not the whole ride's

    def test_a_race_tag_on_the_one_left_out_carries_over(self):
        kept, dropped, _ = self.one(activity('garmin:whole', '2026-01-05 07:00:00', hours=3),
                                    activity('garmin:part', '2026-01-05 08:00:00', hours=1, race=True))
        self.assertEqual((dropped, kept['garmin:whole'].get('race')), (['garmin:part'], True))

    def test_a_device_without_a_time_zone_is_compared_in_utc(self):
        kept, dropped, _ = self.one(activity('garmin:bad', '2026-07-05 06:00:00', hours=1, start_utc='2026-07-05 06:00:00'),
                                    activity('garmin:ok', '2026-07-05 07:10:00', hours=1, start_utc='2026-07-05 06:10:00', np_w=200))
        self.assertEqual((list(kept), dropped), (['garmin:ok'], ['garmin:bad']))

    def test_what_is_left_alone(self):
        day = '2026-01-05 12:00:00'
        for a, b in ((activity('garmin:1', day, hours=1), activity('strava:1', day, hours=1)),          # dedupe's work
                     (activity('manual:1', day, sport='strength', hours=1), activity('manual:2', day, sport='strength', hours=1)),
                     (activity('garmin:1', day, hours=3, sport_raw='multi_sport'), activity('garmin:2', day, hours=1)),
                     (activity('garmin:1', day, hours=3), activity('garmin:2', '2026-01-05 13:00:00', sport='yoga', hours=1))):
            self.assertEqual(len(self.one(a, b)[0]), 2, (a['uid'], b['uid']))
        kept, dropped, doubtful = self.one(activity('garmin:1', day, hours=1), activity('garmin:2', '2026-01-05 12:40:00', hours=1))
        self.assertEqual((len(kept), dropped, doubtful), (2, [], [dict(uids=['garmin:1', 'garmin:2'], share=0.33)]))

    def test_the_analysis_counts_the_ride_once_and_says_so(self):
        acts = [activity('garmin:watch', '2026-01-05 07:00:00', hours=2, avg_hr=140),
                activity('garmin:bike', '2026-01-05 07:00:05', hours=2, np_w=200)]
        with TempRoot(CONFIG) as t:
            service.ingest(t.paths, t.write('a.json', bundle(acts)))
            out, _ = analyse.run_analysis(t.paths, date(2026, 1, 31))
            m = files.read_json(os.path.join(out, 'metrics.json'))
            summary = files.read_text(os.path.join(out, 'summary.md'))
            rows = files.read_csv(os.path.join(out, 'activities.csv'))
        self.assertEqual([(r['uid'], r['source_ids']) for r in rows], [('garmin:bike', 'garmin:bike garmin:watch')])
        self.assertEqual(m['same_source_recordings'], dict(left_out=1, doubtful=[]))
        self.assertEqual(m['sources']['cross_source_duplicates_merged'], 0)
        self.assertIn('**Recorded on two devices:** 1 recording(s) left out', summary)


class InputShapes(unittest.TestCase):
    """Minor: malformed config.json / plan.json / sessions.csv gave tracebacks."""

    def test_config_shapes(self):
        for bad in ({'events': ['x']}, {'markers': {}}, {'power_curve_windows': 'all'},
                    {'thresholds': {'ftp_history': {'from': '2026-01-01'}}}, {'readiness_rules': []}):
            with TempRoot(dict(CONFIG, **bad)) as t:
                with self.assertRaises(ConfigError, msg=bad):
                    config.load(t.paths)
        with TempRoot([1]) as t:
            with self.assertRaises(ConfigError):
                config.load(t.paths)

    def test_plan_json_and_sessions(self):
        with TempRoot() as t:
            d = os.path.join(t.dir, 'p'); os.makedirs(d)
            for body in ('{"analysis_run": null}', '{oops', '[]', '{"start": "2026-01-05", "analysis_run": 3}'):
                with open(os.path.join(d, 'plan.json'), 'w') as f:
                    f.write(body)
                with self.assertRaises(DataError, msg=body):
                    plan_build.build(t.paths, d)
        from trainingload.plan import projection
        with self.assertRaises(DataError):
            projection.parse_sessions([dict(week='one', phase='', day='Mon', session='x', hours='1', planned_tss='50')])


class IngestSafety(unittest.TestCase):
    def test_failure_after_storing_leaves_no_extract(self):
        """Minor: a failure part-way left a read-only extract the manifest didn't list."""
        with TempRoot() as t:
            service.ingest(t.paths, t.write('a.json', bundle([activity('garmin:1')])))
            before = sorted(os.listdir(t.paths.extracts))
            with mock.patch.object(extracts, 'save_manifest', side_effect=OSError('disk full')):
                with self.assertRaises(OSError):
                    service.ingest(t.paths, t.write('b.json', bundle([activity('garmin:2')])))
            self.assertEqual(sorted(os.listdir(t.paths.extracts)), before)
            self.assertEqual(list(master.load(t.paths).activities), ['garmin:1'])   # master restored

    def test_user_files_kept_garmin_downloads_removed(self):
        """Minor: ingest deleted a user's own FIT file or export zip by default."""
        garmin = {'schema': 1, 'meta': {'source': 'Garmin Connect (garmin_pull.js)'},
                  'activities': [{'activityId': 5, 'startTimeLocal': '2026-01-05 07:00:00',
                                  'activityType': {'typeKey': 'cycling'}, 'duration': 3600}]}
        with TempRoot() as t:
            g = t.write('garmin_bundle.json', garmin)
            ride = os.path.join(t.dir, 'ride.fit')
            with open(ride, 'wb') as f:
                f.write(fit_file(T0, [200] * 60, [140] * 60))
            self.assertTrue(service.ingest(t.paths, g)['removed_input'])
            self.assertFalse(service.ingest(t.paths, ride)['removed_input'])
            self.assertTrue(os.path.exists(ride))


class StravaExport(unittest.TestCase):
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


class FitDecoder(unittest.TestCase):
    def test_truncated_last_message_keeps_the_fields_it_has(self):
        """The speed-up (one unpack per message) must still read a message cut short in fields it skips: here the
        activity message, which carries the local-time offset."""
        m = fit.read(fit_file(T0, [200] * 60, [150] * 60, cut_last=3))   # CRC (2) + 1 byte of num_sessions
        self.assertEqual(len(m['activity']), 1)
        self.assertIn('local_timestamp', m['activity'][0])
        self.assertIn('file is truncated', m['problems'])

    def test_cut_into_read_fields_drops_only_that_message(self):
        m = fit.read(fit_file(T0, [200] * 60, [150] * 60, cut_last=6))
        self.assertEqual((len(m['activity']), len(m['record'])), (0, 60))


class RebuildCache(unittest.TestCase):
    """Major (performance): rebuild re-ran every adapter; now it reuses each extract's conversion."""

    def test_rebuild_reuses_conversions_and_prunes(self):
        with TempRoot() as t:
            service.ingest(t.paths, t.write('a.json', bundle([activity()])))
            stored = master.load(t.paths)
            with mock.patch.object(sources, 'load', side_effect=AssertionError('adapter re-run')):
                service.rebuild(t.paths)                               # served from the cache written at ingest
            self.assertEqual(master.load(t.paths), stored)
            with mock.patch.object(sources, 'code_version', return_value='new-code'):
                service.rebuild(t.paths)                               # code changed: converted again
            self.assertEqual(len(os.listdir(os.path.join(t.paths.raw, 'cache'))), 1)   # the stale entry pruned

    def test_key_covers_everything_that_changes_the_result(self):
        k = cache.key('sha', 'file', {'tz': 'UTC'}, 'v1')
        for other in (('sha2', 'file', {'tz': 'UTC'}, 'v1'), ('sha', 'garmin', {'tz': 'UTC'}, 'v1'),
                      ('sha', 'file', {'tz': 'Europe/London'}, 'v1'), ('sha', 'file', {'tz': 'UTC'}, 'v2')):
            self.assertNotEqual(cache.key(*other), k)


class DashboardWithoutGoalFtp(unittest.TestCase):
    def test_tile_handles_missing_goal_ftp(self):
        """Minor: goal.ftp_w is optional but the tile printed "goal undefined W"."""
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(here, 'trainingload', 'dashboard', 'template.html')) as f:
            html = f.read()
        self.assertIn("T.ftp_goal ? ' · goal '", html)
        self.assertNotIn('goal ${T.ftp_goal} W', html)


class RecoverySourceLabels(unittest.TestCase):
    """A recovery card that mixes devices names each one with its months, not just the one with the most days."""

    def caps(self, spans, counts):
        from trainingload.dashboard import build
        m = {'sources': {'hrv': counts, 'rhr': {}, 'sleep': {}, 'spans': {'hrv': spans}}}
        s = {'hrv': [], 'rhr': [], 'sleep': [], 'pc': [], 'ef': []}
        return build.capabilities(m, s)

    def test_mixed_devices_listed_by_date(self):
        c = self.caps({'whoop': ['2019-01-05', '2021-02-04'], 'garmin': ['2024-03-01', '2026-12-11']},
                      {'whoop': 526, 'garmin': 354})
        self.assertEqual(c['hrv_source'], 'Whoop Jan 2019 – Feb 2021, Garmin Mar 2024 – Dec 2026')

    def test_one_device_or_old_run(self):
        self.assertEqual(self.caps({'garmin': ['2024-03-01', '2026-12-11']}, {'garmin': 354})['hrv_source'], 'Garmin')
        self.assertEqual(self.caps({}, {'whoop': 526, 'garmin': 354})['hrv_source'], 'Whoop')   # before Analysis 3.18
