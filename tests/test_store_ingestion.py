"""Master merge (pure) and the ingest / rebuild / window use cases against a temporary root."""
import copy, os, unittest

from tests.helpers import TempRoot, activity, bundle
from trainingload.ingestion import service
from trainingload.platform import files
from trainingload.platform.errors import DataError, ToolkitError
from trainingload.store import extracts, master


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
            os.chmod(p, 0o644)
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
