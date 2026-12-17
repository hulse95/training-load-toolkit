"""Extract and activity lifecycle: retire/restore an extract, forget/unforget activities, deletions at the source.
Nothing is ever deleted; every change is in the manifest, survives rebuild, and can be undone (ADR 0008)."""
import contextlib, io, os, unittest
from unittest import mock

from tests.helpers import TempRoot, activity, bundle
from trainingload.cli import ingest as ingest_cli
from trainingload.ingestion import lifecycle, service
from trainingload.platform.errors import DataError
from trainingload.store import extracts, master


def full(acts, at='2026-03-01T08:00:00'):
    b = bundle(acts)
    b['meta'] = dict(b['meta'], mode='full', pulled_at=at)
    return b


class Base(unittest.TestCase):
    def ingest(self, t, name, b):
        return service.ingest(t.paths, t.write(name, b), keep=True)

    def uids(self, t):
        return sorted(master.load(t.paths).activities)


class Retire(Base):
    def test_retire_leaves_the_extract_out_and_restore_brings_it_back(self):
        with TempRoot() as t:
            self.ingest(t, 'a.json', bundle([activity('garmin:1')]))
            bad = self.ingest(t, 'b.json', bundle([activity('garmin:2', avg_hr=400)]))['extract_id']
            r = lifecycle.retire(t.paths, bad, 'HR strap fault')
            self.assertEqual((r['activities'], r['extracts_active']), (1, 1))
            self.assertEqual(self.uids(t), ['garmin:1'])
            e = extracts.find(extracts.load_manifest(t.paths), bad)
            self.assertEqual(e['retired']['reason'], 'HR strap fault')
            self.assertTrue(os.path.exists(extracts.path_of(t.paths, e)))   # the file is kept
            service.rebuild(t.paths)
            self.assertEqual(self.uids(t), ['garmin:1'])                     # survives rebuild
            lifecycle.restore(t.paths, bad)
            self.assertEqual(self.uids(t), ['garmin:1', 'garmin:2'])

    def test_retiring_the_only_source_of_a_dataset_empties_it(self):
        with TempRoot() as t:
            self.ingest(t, 'a.json', bundle([activity('garmin:1')]))
            sl = self.ingest(t, 'b.json', bundle([activity('garmin:2')], sleep=[dict(date='2026-01-05', sleep_score=80)]))
            self.assertEqual(len(master.load(t.paths).daily['sleep']), 1)
            lifecycle.retire(t.paths, sl['extract_id'])
            self.assertEqual(master.load(t.paths).daily['sleep'], {})   # not the retired extract's rows
            service.rebuild(t.paths)
            self.assertEqual(master.load(t.paths).daily['sleep'], {})

    def test_retiring_an_update_falls_back_to_the_earlier_values(self):
        with TempRoot() as t:
            self.ingest(t, 'a.json', bundle([activity(avg_hr=140)]))
            later = bundle([activity(avg_hr=180)])
            later['meta'] = dict(later['meta'], pulled_at='2026-03-01T08:00:00')
            eid = self.ingest(t, 'b.json', later)['extract_id']
            lifecycle.retire(t.paths, eid)
            self.assertEqual(master.load(t.paths).activities['garmin:1']['avg_hr'], 140)

    def test_clear_errors_and_reingesting_a_retired_file(self):
        with TempRoot() as t:
            path = t.write('a.json', bundle([activity()]))
            eid = service.ingest(t.paths, path, keep=True)['extract_id']
            with self.assertRaisesRegex(DataError, 'No extract'):
                lifecycle.retire(t.paths, 'nope')
            lifecycle.retire(t.paths, eid)
            with self.assertRaisesRegex(DataError, 'already retired'):
                lifecycle.retire(t.paths, eid)
            with self.assertRaisesRegex(DataError, f'retired.*tl data restore {eid}'):
                service.ingest(t.paths, path, keep=True)
            with self.assertRaisesRegex(DataError, 'not retired'):
                lifecycle.restore(t.paths, 'nope')

    def test_a_failed_rebuild_leaves_the_manifest_as_it_was(self):
        with TempRoot() as t:
            eid = self.ingest(t, 'a.json', bundle([activity()]))['extract_id']
            with mock.patch.object(service, 'rebuild_held', side_effect=OSError('disk full')):
                with self.assertRaises(OSError):
                    lifecycle.retire(t.paths, eid)
            self.assertNotIn('retired', extracts.find(extracts.load_manifest(t.paths), eid))
            self.assertEqual(self.uids(t), ['garmin:1'])   # master and manifest still in step


class Forget(Base):
    def test_forget_survives_rebuild_and_later_pulls_until_unforgotten(self):
        with TempRoot() as t:
            self.ingest(t, 'a.json', bundle([activity('garmin:1'), activity('garmin:2', '2026-01-06 07:00:00')]))
            lifecycle.forget(t.paths, ['garmin:2'], 'duplicate upload')
            self.assertEqual(self.uids(t), ['garmin:1'])
            r = self.ingest(t, 'b.json', bundle([activity('garmin:2', '2026-01-06 07:00:00', avg_hr=150)]))
            self.assertEqual(r['merge']['activities_forgotten'], 1)
            self.assertTrue(any('forgotten' in w for w in r['warnings']))
            self.assertEqual(self.uids(t), ['garmin:1'])
            service.rebuild(t.paths)
            self.assertEqual(self.uids(t), ['garmin:1'])
            lifecycle.unforget(t.paths, ['garmin:2'])
            self.assertEqual(master.load(t.paths).activities['garmin:2']['avg_hr'], 150)   # the newest values return

    def test_unknown_ids_are_refused(self):
        with TempRoot() as t:
            self.ingest(t, 'a.json', bundle([activity()]))
            with self.assertRaisesRegex(DataError, 'Not in the master'):
                lifecycle.forget(t.paths, ['garmin:999'])
            with self.assertRaisesRegex(DataError, 'Not forgotten'):
                lifecycle.unforget(t.paths, ['garmin:1'])
            self.assertEqual(extracts.tombstones(extracts.load_manifest(t.paths)), {})


class DeletedAtSource(Base):
    def test_a_full_pull_reports_them_and_forget_deleted_applies_them(self):
        with TempRoot() as t:
            self.ingest(t, 'a.json', full([activity('garmin:1'), activity('garmin:2', '2026-01-06 07:00:00', name='Gone')],
                                          at='2026-02-01T08:00:00'))
            self.ingest(t, 'b.json', full([activity('garmin:1')]))
            rows = lifecycle.deleted_at_source(t.paths)
            self.assertEqual([(r['uid'], r['name']) for r in rows], [('garmin:2', 'Gone')])
            out = io.StringIO()
            with mock.patch.dict(os.environ, {'TRAININGLOAD_ROOT': t.dir}), contextlib.redirect_stdout(out):
                ingest_cli.main(['deleted'])
                ingest_cli.main(['forget', '--deleted'])
            self.assertIn('garmin:2', out.getvalue())
            self.assertIn('Forgot 1 activities', out.getvalue())
            self.assertEqual(self.uids(t), ['garmin:1'])
            self.assertEqual(lifecycle.deleted_at_source(t.paths), [])   # forgotten ones aren't listed again
            ts = extracts.tombstones(extracts.load_manifest(t.paths))
            self.assertEqual(ts['garmin:2']['reason'], 'deleted at source')

    def test_incremental_pulls_never_report_deletions(self):
        with TempRoot() as t:
            self.ingest(t, 'a.json', bundle([activity('garmin:1'), activity('garmin:2', '2026-01-06 07:00:00')]))
            self.ingest(t, 'b.json', bundle([activity('garmin:1')]))
            self.assertEqual(lifecycle.deleted_at_source(t.paths), [])


if __name__ == '__main__':
    unittest.main()
