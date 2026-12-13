"""The store's consistency guarantees: values ordered by when they were observed (not ingest order), a master that
must match its manifest, and one process at a time (ADR 0007)."""
import os, subprocess, sys, textwrap, time, unittest
from unittest import mock

from tests.helpers import TempRoot, activity, bundle
from trainingload.analysis import compute
from trainingload.domain import schema
from trainingload.ingestion import service
from trainingload.platform import files
from trainingload.platform.errors import DataError
from trainingload.store import extracts, lock, master

OLD, NEW = '2025-06-01T08:00:00Z', '2026-12-01T08:00:00Z'


def pulled(acts, at, **kw):
    b = bundle(acts, **kw)
    b['meta'] = dict(b['meta'], pulled_at=at)
    return b


class ObservedAt(unittest.TestCase):
    def test_normalised_to_sortable_utc(self):
        self.assertEqual(schema.observed_at('2026-12-06T19:40:51.998Z', None), '2026-12-06T19:40:51Z')
        self.assertEqual(schema.observed_at('2026-12-06T21:00:00+02:00', None), '2026-12-06T19:00:00Z')
        self.assertEqual(schema.observed_at(None, '2026-12-06T19:00:00+00:00'), '2026-12-06T19:00:00Z')
        self.assertEqual(schema.observed_at('2026-12-06', None)[:4], '2026')   # a date alone still sorts
        with mock.patch.dict(os.environ, {'TZ': 'UTC'}):
            time.tzset()
            try:
                self.assertEqual(schema.observed_at('2026-12-06T19:00:00', None), '2026-12-06T19:00:00Z')   # naive = local
            finally:
                os.environ.pop('TZ', None); time.tzset()


class ObservationOrder(unittest.TestCase):
    """An old export ingested after a fresh pull must not overwrite the newer values."""

    def ingest(self, t, name, b):
        return service.ingest(t.paths, t.write(name, b), keep=True)

    def test_older_data_fills_gaps_but_never_overwrites(self):
        with TempRoot() as t:
            self.ingest(t, 'new.json', pulled([activity(avg_hr=150, name='Edited later')], NEW,
                                              rhr=[{'date': '2026-01-05', 'resting_hr': 44}]))
            r = self.ingest(t, 'old.json', pulled([activity(avg_hr=140, name='Original', np_w=210)], OLD,
                                                  rhr=[{'date': '2026-01-05', 'resting_hr': 50, 'min_avg_hr': 41}]))
            self.assertEqual((r['merge']['activities_superseded'], r['merge']['daily_rows_superseded']), (1, 1))
            m = master.load(t.paths)
            a = m.activities['garmin:1']
            self.assertEqual((a['avg_hr'], a['name'], a['np_w']), (150, 'Edited later', 210))   # newer wins; gap filled
            row = m.daily['rhr'][('2026-01-05', 'garmin')]
            self.assertEqual((row['resting_hr'], row['min_avg_hr']), ('44', '41'))

    def test_a_newer_pull_still_updates(self):
        with TempRoot() as t:
            self.ingest(t, 'old.json', pulled([activity(avg_hr=140)], OLD))
            r = self.ingest(t, 'new.json', pulled([activity(avg_hr=150)], NEW))
            self.assertEqual(r['merge']['activities_updated'], 1)
            self.assertEqual(master.load(t.paths).activities['garmin:1']['avg_hr'], 150)

    def test_rebuild_gives_the_same_master_in_any_manifest_order(self):
        with TempRoot() as t:
            self.ingest(t, 'new.json', pulled([activity(avg_hr=150)], NEW, rhr=[{'date': '2026-01-05', 'resting_hr': 44}]))
            self.ingest(t, 'old.json', pulled([activity(avg_hr=140, np_w=210)], OLD, rhr=[{'date': '2026-01-05', 'resting_hr': 50}]))
            first = master.load(t.paths)
            man = extracts.load_manifest(t.paths)
            man['extracts'].reverse()
            extracts.save_manifest(t.paths, man)
            service.rebuild(t.paths)
            again = master.load(t.paths)
            strip = lambda a: {k: v for k, v in a.items() if k not in ('_extract_id', '_first_seen')}
            self.assertEqual(strip(again.activities['garmin:1']), strip(first.activities['garmin:1']))
            self.assertEqual(again.daily['rhr'][('2026-01-05', 'garmin')]['resting_hr'], '44')

    def test_thresholds_use_the_latest_observed_snapshot(self):
        with TempRoot() as t:
            self.ingest(t, 'new.json', pulled([activity()], NEW, thresholds={'ftp_w': 280, 'lthr': 170, 'resting_hr': 45}))
            self.ingest(t, 'old.json', pulled([activity()], OLD, thresholds={'ftp_w': 240, 'lthr': 165, 'resting_hr': 48}))
            th = compute.thresholds(master.load(t.paths).thresholds, {'thresholds': {}}, compute.d('2027-01-01'))
            self.assertEqual((th.ftp, th.lthr), (280, 170))


class MasterInStepWithManifest(unittest.TestCase):
    def test_a_crash_between_master_and_manifest_is_detected_and_rebuild_fixes_it(self):
        with TempRoot() as t:
            service.ingest(t.paths, t.write('a.json', bundle([activity('garmin:1')])))
            # the process dies after writing the master, before the manifest (and before any rollback could run)
            m, _ = master.merge(master.load(t.paths), bundle([activity('garmin:2')]), 'x', '2026-02-02T08:00:00Z')
            master.save(t.paths, m, {'extracts': 2, 'last': 'x'})
            with self.assertRaisesRegex(DataError, 'out of step.*tl data rebuild'):
                master.load(t.paths)
            with self.assertRaisesRegex(DataError, 'out of step'):   # and nothing is ingested on top of it
                service.ingest(t.paths, t.write('b.json', bundle([activity('garmin:3')])))
            service.rebuild(t.paths)
            self.assertEqual(list(master.load(t.paths).activities), ['garmin:1'])

    def test_a_missing_master_is_not_mistaken_for_an_empty_one(self):
        with TempRoot() as t:
            service.ingest(t.paths, t.write('a.json', bundle([activity('garmin:1')])))
            for f in os.listdir(t.paths.master):
                os.remove(os.path.join(t.paths.master, f))
            with self.assertRaisesRegex(DataError, 'rebuild'):
                service.ingest(t.paths, t.write('b.json', bundle([activity('garmin:2')])))
            service.rebuild(t.paths)
            self.assertEqual(len(master.load(t.paths).activities), 1)

    def test_the_master_records_the_manifest_state(self):
        with TempRoot() as t:
            r = service.ingest(t.paths, t.write('a.json', bundle([activity()])))
            meta = files.read_json(os.path.join(t.paths.master, 'master_meta.json'))
            self.assertEqual({k: meta['built_from'][k] for k in ('extracts', 'last', 'forgotten')},
                             {'extracts': 1, 'last': r['extract_id'], 'forgotten': 0})
            self.assertEqual(meta['built_from'], master.built_from(extracts.load_manifest(t.paths)))
            self.assertEqual(meta['schema'], schema.MASTER_SCHEMA)


class OneProcessAtATime(unittest.TestCase):
    HOLDER = textwrap.dedent('''
        import sys, time
        from trainingload.platform import paths
        from trainingload.store import lock
        with lock.held(paths.Paths(sys.argv[1])):
            print('held', flush=True)
            time.sleep(float(sys.argv[2]))
    ''')

    def hold(self, root, seconds):
        p = subprocess.Popen([sys.executable, '-c', self.HOLDER, root, str(seconds)], stdout=subprocess.PIPE, text=True,
                             cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        self.addCleanup(p.stdout.close)
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        self.assertEqual(p.stdout.readline().strip(), 'held')
        return p

    def test_a_second_writer_waits_then_gives_up_with_a_clear_message(self):
        with TempRoot() as t:
            self.hold(t.dir, 30)
            with mock.patch.object(lock, 'WAIT_S', 0.5), self.assertRaisesRegex(DataError, 'busy.*pid') as cm:
                with lock.held(t.paths, wait=lock.WAIT_S):
                    pass
            self.assertEqual(cm.exception.code, 'busy')

    def test_a_writer_proceeds_once_the_other_finishes(self):
        with TempRoot() as t:
            self.hold(t.dir, 0.5)
            r = service.ingest(t.paths, t.write('a.json', bundle([activity()])))   # waits ~0.5 s, then runs
            self.assertEqual(r['merge']['activities_new'], 1)

    def test_a_killed_holder_never_leaves_a_stale_lock(self):
        with TempRoot() as t:
            p = self.hold(t.dir, 30)
            p.kill(); p.wait()
            with lock.held(t.paths, wait=2):
                pass

    def test_reentrant_and_readers_never_create_the_data_folder(self):
        with TempRoot() as t:
            self.assertFalse(os.path.exists(t.paths.raw))
            master.load(t.paths)                       # a reader on an empty root
            self.assertFalse(os.path.exists(t.paths.raw))
            with lock.held(t.paths), lock.held(t.paths):
                master.load(t.paths)                   # load inside ingest doesn't wait on itself


if __name__ == '__main__':
    unittest.main()
