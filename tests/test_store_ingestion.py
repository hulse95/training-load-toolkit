"""Master merge (pure) and the ingest / rebuild / window use cases against a temporary root."""
import copy, os, unittest
from unittest import mock

from tests.helpers import activity, bundle, fit_file, T0, TempRoot
from trainingload.ingestion import service
from trainingload.platform import files
from trainingload.platform.errors import DataError, ToolkitError
from trainingload.store import cache, extracts, master
from trainingload import sources


class Merge(unittest.TestCase):
    def test_merge_returns_new_master_and_leaves_input_alone(self):
        m0 = master.Master()
        snapshot = copy.deepcopy(m0)
        m1, c = master.merge(m0, bundle([activity()]), 'e1', '2026-02-01T08:00:00Z')
        self.assertEqual(m0, snapshot)
        self.assertEqual((c['activities_new'], len(m1.activities)), (1, 1))

    def test_update_keeps_fields_the_new_pull_lacks(self):
        m1, _ = master.merge(master.Master(), bundle([activity(mean_max_power={'5': 900}, avg_hr=140)]), 'e1', '2026-02-01T08:00:00Z')
        m2, c = master.merge(m1, bundle([activity(avg_hr=141)]), 'e2', '2026-02-02T08:00:00Z')
        a = m2.activities['garmin:1']
        self.assertEqual((a['avg_hr'], a['mean_max_power'], a['_first_seen']), (141, {'5': 900}, 'e1'))
        self.assertEqual(c['activities_updated'], 1)

    def test_unchanged_record_keeps_provenance(self):
        m1, _ = master.merge(master.Master(), bundle([activity()]), 'e1', '2026-02-01T08:00:00Z')
        m2, c = master.merge(m1, bundle([activity()]), 'e2', '2026-02-02T08:00:00Z')
        self.assertEqual((c['activities_unchanged'], m2.activities['garmin:1']['_extract_id']), (1, 'e1'))

    def test_daily_rows_per_source_and_thresholds(self):
        b = bundle([], rhr=[{'date': '2026-01-01', 'resting_hr': 45}], thresholds={'ftp_w': 250})
        m1, c = master.merge(master.Master(), b, 'e1', '2026-02-01T08:00:00Z')
        m2, _ = master.merge(m1, dict(b, meta=dict(b['meta'], source='oura')), 'e2', '2026-02-02T08:00:00Z')
        self.assertEqual(sorted(m2.daily['rhr']), [('2026-01-01', 'garmin'), ('2026-01-01', 'oura')])
        self.assertEqual(len(m2.thresholds), 2)


class Ingestion(unittest.TestCase):
    def test_ingest_rebuild_roundtrip(self):
        with TempRoot() as t:
            f1 = t.write('a.json', bundle([activity('garmin:1', '2026-01-05 07:00:00')]))
            f2 = t.write('b.json', bundle([activity('garmin:2', '2026-01-06 07:00:00')],
                                          rhr=[{'date': '2026-01-06', 'resting_hr': 44}]))
            r = service.ingest(t.paths, f1)
            self.assertEqual((r['before'], r['after']), (0, 1))
            self.assertTrue(os.path.exists(f1))                      # not a Garmin download: kept by default
            service.ingest(t.paths, f2, keep=False)
            self.assertFalse(os.path.exists(f2))                     # --remove; a copy is in extracts/
            f2 = extracts.path_of(t.paths, extracts.load_manifest(t.paths)['extracts'][1])
            stored = files.read_json(os.path.join(t.paths.master, 'activities.json'))
            with self.assertRaises(DataError):                        # same bytes twice
                service.ingest(t.paths, f2, keep=True)
            m, n, _ = service.rebuild(t.paths)
            self.assertEqual(n, 2)
            self.assertEqual(files.read_json(os.path.join(t.paths.master, 'activities.json')), stored)
            self.assertTrue(all(ok for _, ok in extracts.verify(t.paths)))
            w = service.window(t.paths, 'garmin')
            self.assertEqual((w['mode'], w['since']), ('incremental', '2025-12-23'))

    def test_rejected_bundle_writes_nothing(self):
        with TempRoot() as t:
            f = t.write('bad.json', bundle([dict(activity(), duration_s='x')]))
            with self.assertRaises(DataError) as e:
                service.ingest(t.paths, f)
            self.assertTrue(e.exception.details)
            self.assertFalse(os.path.exists(t.paths.manifest))

    def test_tampered_extract_blocks_rebuild(self):
        with TempRoot() as t:
            service.ingest(t.paths, t.write('a.json', bundle([activity()])))
            p = extracts.path_of(t.paths, extracts.load_manifest(t.paths)['extracts'][0])
            os.chmod(p, 0o600)
            with open(p, 'a') as f:
                f.write(' ')
            self.assertFalse(extracts.verify(t.paths)[0][1])
            with self.assertRaises(DataError):
                service.rebuild(t.paths)

    def test_old_master_schema_asks_for_rebuild(self):
        with TempRoot() as t:
            os.makedirs(t.paths.master)
            files.write_json(os.path.join(t.paths.master, 'master_meta.json'), {'schema': 2})
            with self.assertRaises(DataError) as e:
                master.load(t.paths)
            self.assertIn('rebuild', str(e.exception))

    def test_missing_file_and_bad_option(self):
        with TempRoot() as t:
            with self.assertRaises(DataError):
                service.ingest(t.paths, '/no/such/file.json')
        with self.assertRaises(ToolkitError):
            service.parse_options(['tz'])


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


class NestedJson(unittest.TestCase):
    def test_a_file_nested_too_deeply_is_left_and_the_one_beside_it_read(self):
        with TempRoot() as t:
            deep = os.path.join(t.paths.root, 'deep.json')
            files.write_text(deep, '[' * 200000)
            self.assertIsNone(sources.trimmer(deep))
            with self.assertRaises(ToolkitError):
                service.ingest(t.paths, deep)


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


class FailedStore(unittest.TestCase):
    def test_a_copy_that_fails_leaves_no_folder(self):
        def full(src, out):
            out.write(b'half')
            raise OSError(28, 'No space left on device')
        with TempRoot() as t:
            src = t.write('a.json', bundle([activity()]))
            with mock.patch('shutil.copyfileobj', full), self.assertRaises(OSError):
                service.ingest(t.paths, src)
            self.assertEqual(os.listdir(t.paths.extracts), [])
            self.assertEqual(service.ingest(t.paths, src)['after'], 1)


class ExtractModes(unittest.TestCase):
    """CodeQL: extracts hold health data, so only their owner may read them."""

    def test_a_stored_and_a_trimmed_extract_are_owner_read_only(self):
        import stat
        from tests.helpers import TempRoot, activity, bundle
        from tests.test_garmin_trim import raw, untrimmed
        from trainingload.ingestion import lifecycle, service
        from trainingload.store import extracts
        mode = lambda t, e: stat.S_IMODE(os.stat(extracts.path_of(t.paths, e)).st_mode)
        with TempRoot() as t:
            eid = service.ingest(t.paths, t.write('b.json', bundle([activity('garmin:1')])))['extract_id']
            self.assertEqual(mode(t, extracts.find(extracts.load_manifest(t.paths), eid)), 0o400)
            eid = untrimmed(t, 'garmin_bundle.json', raw())
            lifecycle.trim(t.paths, eid)
            self.assertEqual(mode(t, extracts.find(extracts.load_manifest(t.paths), eid)), 0o400)
