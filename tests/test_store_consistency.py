"""The store's consistency guarantees: values ordered by when they were observed (not ingest order), a master that
must match its manifest, and one process at a time (ADR 0007)."""
import os, subprocess, sys, textwrap, time, unittest
from unittest import mock
from datetime import date, datetime, timezone

from tests.helpers import activity, bundle, fit_file, strava_zip, TempRoot
from trainingload.analysis import compute
from trainingload.domain import schema, thresholds as thr
from trainingload.ingestion import lifecycle, service
from trainingload.platform import files
from trainingload.platform.errors import DataError
from trainingload.store import extracts, lock, master

OLD, NEW = '2025-06-01T08:00:00Z', '2026-12-01T08:00:00Z'


def pulled(acts, at, **kw):
    b = bundle(acts, **kw)
    b['meta'] = dict(b['meta'], pulled_at=at)
    return b


class ObservedAt(unittest.TestCase):
    @unittest.skipUnless(hasattr(time, 'tzset'), 'cannot change the zone here')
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
            holder = self.hold(t.dir, 30)
            with mock.patch.object(lock, 'WAIT_S', 0.5), self.assertRaisesRegex(DataError, 'busy.*pid') as cm:
                with lock.held(t.paths, wait=lock.WAIT_S):
                    pass
            self.assertEqual(cm.exception.code, 'busy')
            holder.kill()   # Windows won't delete the folder while it has a file open
            holder.wait()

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


def full(acts, at, source='garmin'):
    b = bundle(acts, source)
    b['meta'].update(mode='full', pulled_at=at)
    return b


def merged(*steps):
    """The master after merging (bundle, observed) in this order."""
    m = master.Master()
    for i, (b, seen) in enumerate(steps):
        m, _ = master.merge(m, b, f'e{i}', seen)
    return m


class Order(unittest.TestCase):
    def test_the_newest_value_of_each_field_wins_in_any_order(self):
        import itertools
        seen = {'2026-02-01': 500, '2026-02-02': 600, '2026-02-03': None}
        for order in itertools.permutations(seen):
            m = merged(*((bundle([activity(**({'elev_gain_m': seen[d]} if seen[d] else {'name': 'n'}))]), d) for d in order))
            self.assertEqual(m.activities['garmin:1']['elev_gain_m'], 600, order)

    def test_daily_values_too_and_after_a_save(self):
        import itertools
        rows = {'2026-02-01T08:00:00Z': dict(total_min=400, rem_min=50), '2026-02-02T08:00:00Z': dict(total_min=410, rem_min=60),
                '2026-02-03T08:00:00Z': dict(total_min=420)}
        want = ('420', '60')
        for order in itertools.permutations(rows):
            with TempRoot() as t:
                m = master.Master()
                for i, seen in enumerate(order):
                    m, _ = master.merge(m, bundle([], sleep=[dict(rows[seen], date='2026-01-31')]), f'e{i}', seen)
                    built = master.built_from(extracts.load_manifest(t.paths))
                    master.save(t.paths, m, built)   # a pull a day: each starts from what the last one stored
                    m = master.load(t.paths)
                r = m.daily['sleep'][('2026-01-31', 'garmin')]
                self.assertEqual((r['total_min'], r['rem_min'], r['observed_at']), want + ('2026-02-03T08:00:00Z',), order)

    def test_a_confirmed_daily_row_keeps_the_age_of_what_it_lacks(self):
        day = lambda **kw: bundle([], sleep=[dict(date='2026-01-31', total_min=400, **kw)])
        m = merged((day(rem_min=50), '2026-02-01'), (day(), '2026-02-03'), (day(rem_min=60), '2026-02-02'))
        self.assertEqual(m.daily['sleep'][('2026-01-31', 'garmin')]['rem_min'], '60')

    def test_an_older_full_export_does_not_report_newer_activities_as_deleted(self):
        with TempRoot() as t:
            new = activity('garmin:2', '2026-02-08 07:00:00')
            service.ingest(t.paths, t.write('a.json', full([activity('garmin:1'), new], '2026-02-09T08:00:00')))
            r = service.ingest(t.paths, t.write('b.json', full([activity('garmin:1')], '2026-02-01T08:00:00')))
            self.assertEqual(r['merge']['missing_from_source'], [])
            man = extracts.load_manifest(t.paths)   # as an ingest before this fix recorded it
            man['extracts'][-1]['merge']['missing_from_source'] = ['garmin:2']
            extracts.save_manifest(t.paths, man)
            self.assertEqual(lifecycle.deleted_at_source(t.paths), [])

    def test_a_rebuild_dates_a_file_as_at_ingest(self):
        with TempRoot() as t:
            z = os.path.join(t.dir, 'old.zip')
            strava_zip(z, [dict(id=1, date='Jan 5, 2026, 6:00:00 AM', type='Ride', elapsed=3600, metres=100)])
            os.utime(z, (datetime(2026, 1, 10).timestamp(),) * 2)
            r = service.ingest(t.paths, z, options={'tz': 'UTC'})
            service.ingest(t.paths, t.write('n.json', full([activity('strava:1', distance_m=999.0)], '2026-02-01T08:00:00', 'strava')))
            stored = extracts.path_of(t.paths, extracts.find(extracts.load_manifest(t.paths), r['extract_id']))
            os.chmod(stored, 0o600)
            os.utime(stored)   # a copy of the folder: every file is from now
            with mock.patch.object(service.cache, 'get', return_value=None):   # a copy without the cache
                m, _, _ = service.rebuild(t.paths)
            self.assertEqual(m.activities['strava:1']['distance_m'], 999.0)

    def test_an_export_read_without_its_files_can_be_read_with_them(self):
        with TempRoot() as t:
            z = os.path.join(t.dir, 'export.zip')
            strava_zip(z, [dict(id=1, date='Jan 5, 2026, 6:00:00 AM', type='Ride', elapsed=60, metres=200, file='activities/1.fit')],
                       {'activities/1.fit': fit_file(datetime(2026, 1, 5, 6, tzinfo=timezone.utc), [200] * 60, [140] * 60)})
            service.ingest(t.paths, z, options={'tz': 'UTC', 'files': 'no'})
            with self.assertRaises(service.AlreadyIngested):
                service.ingest(t.paths, z, options={'tz': 'UTC', 'files': 'no'})
            service.ingest(t.paths, z, options={'tz': 'UTC'})
            self.assertEqual(master.load(t.paths).activities['strava:1']['avg_hr'], 140)
            with self.assertRaises(service.AlreadyIngested):
                service.ingest(t.paths, z, options={'tz': 'UTC'})


T1, T2, T3 = '2026-01-01T08:00:00Z', '2026-01-02T08:00:00Z', '2026-01-03T08:00:00Z'


class MergeIsOrderIndependentWhenAPullRepeatsAValue(unittest.TestCase):
    """Important: a later pull confirming a value didn't advance its observation time, so an older pull ingested
    afterwards could overwrite it, and the result depended on ingest order."""

    def result(self, order):
        pulls = {'A': (T1, 140, 50), 'B': (T2, 150, 55), 'C': (T3, 140, 50)}
        m = master.Master()
        for i, k in enumerate(order):
            at, hr, rhr = pulls[k]
            m, _ = master.merge(m, pulled([activity(avg_hr=hr)], at, rhr=[{'date': '2026-01-05', 'resting_hr': rhr}]),
                                f'e{i}', at)
        return m.activities['garmin:1']['avg_hr'], m.daily['rhr'][('2026-01-05', 'garmin')]['resting_hr']

    def test_every_order_gives_the_latest_observed_values(self):
        for order in ('ABC', 'ACB', 'BAC', 'BCA', 'CAB', 'CBA'):
            self.assertEqual(self.result(order), (140, '50'), order)


class EveningPullCountsForItsLocalDay(unittest.TestCase):
    """Important: a snapshot's day came from a UTC time, so an evening pull west of UTC was dated tomorrow and left
    out of today's analysis."""

    @unittest.skipUnless(hasattr(time, 'tzset'), 'cannot change the zone here')
    def test_a_utc_time_is_converted_to_the_local_date(self):
        old_tz = os.environ.get('TZ')
        os.environ['TZ'] = 'America/New_York'
        time.tzset()
        try:
            self.assertEqual(thr.local_day('2026-12-07T01:00:00.000Z'), date(2026, 12, 6))   # 20:00 on Dec 6 in New York
            snap = dict(lthr=175, pulled_at='2026-12-07T01:00:00.000Z', observed_at='2026-12-07T01:00:00Z', extract_id='e2')
            old = dict(lthr=170, pulled_at='2026-11-01T12:00:00Z', observed_at='2026-11-01T12:00:00Z', extract_id='e1')
            s = thr.build([old, snap], {}, date(2026, 12, 6))
            self.assertEqual(s['lthr'].on(date(2026, 12, 6))[0], 175)
        finally:
            if old_tz is None:
                os.environ.pop('TZ', None)
            else:
                os.environ['TZ'] = old_tz
            time.tzset()
        self.assertEqual(thr.local_day('2026-12-06T20:00:00'), date(2026, 12, 6))   # naive: already local
        self.assertEqual(thr.local_day('2026-12-06'), date(2026, 12, 6))


if __name__ == '__main__':
    unittest.main()
