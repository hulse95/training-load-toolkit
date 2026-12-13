"""Regression tests for the findings of the pre-v0.4 code review."""
import os, shutil, tempfile, time, unittest
from datetime import date
from unittest import mock

from tests.helpers import CONFIG, TempRoot, activity, bundle
from tests.test_tl import FakeHost
from trainingload.cli import analyse, tl
from trainingload.domain import thresholds as thr
from trainingload.ingestion import backup, lifecycle, service
from trainingload.platform.errors import DataError
from trainingload.store import extracts, master

CFG = dict(CONFIG, thresholds={'lthr': 170, 'resting_hr': 45, 'ftp_override_w': 250})
T1, T2, T3 = '2026-01-01T08:00:00Z', '2026-01-02T08:00:00Z', '2026-01-03T08:00:00Z'


def pulled(acts, at, **kw):
    b = bundle(acts, **kw)
    b['meta'] = dict(b['meta'], pulled_at=at)
    return b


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


class OpenByRunName(unittest.TestCase):
    """Important: `tl open <run name>` resolved the name against the current folder and crashed."""

    def test_by_name_and_a_clear_error_for_an_unknown_one(self):
        with TempRoot(CFG) as t:
            service.ingest(t.paths, t.write('a.json', bundle([activity()])))
            out, _ = analyse.run_analysis(t.paths, date(2026, 2, 1))
            host = FakeHost()
            with mock.patch.dict(os.environ, {'TRAININGLOAD_ROOT': t.dir}), mock.patch.object(analyse, 'open_file', return_value=True):
                tl.main(['open', os.path.basename(out)], host=host)
                self.assertIn('  opened ', host.text())
                with self.assertRaisesRegex(DataError, "No analysis run 'nope'"):
                    tl.main(['open', 'nope'], host=FakeHost())


class UnforgetTheSameUidTwice(unittest.TestCase):
    """Important: a repeated uid was deleted twice (KeyError)."""

    def test_repeats_are_harmless(self):
        with TempRoot(CFG) as t:
            service.ingest(t.paths, t.write('a.json', bundle([activity()])))
            lifecycle.forget(t.paths, ['garmin:1', 'garmin:1'])
            r = lifecycle.unforget(t.paths, ['garmin:1', 'garmin:1'])
            self.assertEqual(r['restored'], ['garmin:1'])
            self.assertIn('garmin:1', master.load(t.paths).activities)


class FailedBackupLeavesNothing(unittest.TestCase):
    """Nit: a failure while writing the zip left a partial .part file of health data."""

    def test_no_partial_file(self):
        dest = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, dest)
        with TempRoot(CFG) as t:
            service.ingest(t.paths, t.write('a.json', bundle([activity()])))
            real_write = __import__('zipfile').ZipFile.write

            def fail_late(self, *a, **kw):
                real_write(self, *a, **kw)
                raise OSError('disk full')
            with mock.patch('zipfile.ZipFile.write', fail_late), self.assertRaises(OSError):
                backup.backup(t.paths, dest)
            self.assertEqual(os.listdir(dest), [])


class FailedLifecycleRebuildLeavesTheStoreInStep(unittest.TestCase):
    """Nit: if the rebuild failed after saving the master, the manifest was restored but the master still reflected
    the undone change, so every later command said "out of step"."""

    def test_store_still_loads(self):
        with TempRoot(CFG) as t:
            eid = service.ingest(t.paths, t.write('a.json', bundle([activity()])))['extract_id']
            from trainingload.store import cache
            calls = {'n': 0}
            real = cache.prune

            def fail_once(*a, **kw):
                calls['n'] += 1
                if calls['n'] == 1:
                    raise OSError('disk full')
                return real(*a, **kw)
            with mock.patch.object(cache, 'prune', fail_once), self.assertRaises(OSError):
                lifecycle.retire(t.paths, eid)
            self.assertNotIn('retired', extracts.find(extracts.load_manifest(t.paths), eid))
            self.assertEqual(list(master.load(t.paths).activities), ['garmin:1'])   # in step, nothing retired


class RetiredPullsDontCountAsFresh(unittest.TestCase):
    """Nit: a retired extract still counted as the source's last pull, so status never suggested a refresh."""

    def test_last_pull_ignores_retired(self):
        with TempRoot(CFG) as t:
            service.ingest(t.paths, t.write('a.json', bundle([activity()])))
            b = service.ingest(t.paths, t.write('b.json', bundle([activity('garmin:2', '2026-01-06 07:00:00')])))
            man = extracts.load_manifest(t.paths)
            man['extracts'][0]['ingested_at'] = '2026-01-01T08:00:00'
            extracts.save_manifest(t.paths, man)
            service.rebuild(t.paths)
            lifecycle.retire(t.paths, b['extract_id'])
            self.assertEqual(service.last_pulls(t.paths), {'garmin': '2026-01-01'})


if __name__ == '__main__':
    unittest.main()
