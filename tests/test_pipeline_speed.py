"""The 2026-12-09 rebuild speed-ups: each must give exactly what the straightforward version gave."""
import os, pickle, random, shutil, statistics, tempfile, unittest
from datetime import timedelta
from unittest import mock

from tests.helpers import T0, TempRoot, activity, bundle, fit_file, strava_zip
from trainingload import sources
from trainingload.domain import metrics, schema
from trainingload.ingestion import service
from trainingload.platform import fit, parallel
from trainingload.platform.errors import DataError
from trainingload.sources import strava_export
from trainingload.store import cache, extracts, master


def crc_bytewise(data, crc=0):
    for b in data:
        crc = (crc >> 8) ^ fit.CRC_TABLE[(crc ^ b) & 0xFF]
    return crc


def mean_max_plain(w, durations=metrics.MMP_DURATIONS):
    pre = [0.0]
    for v in w:
        pre.append(pre[-1] + v)
    return {str(d): round(max(pre[i + d] - pre[i] for i in range(len(w) - d + 1)) / d, 1)
            for d in durations if d <= len(w)}


class FitChecksum(unittest.TestCase):
    def test_two_bytes_a_step_matches_one(self):
        r = random.Random(7)
        for n in list(range(12)) + [1001, 4096, 65537]:
            data = bytes(r.randrange(256) for _ in range(n))
            for start in (0, 0xBEEF):
                self.assertEqual(fit.crc16(data, start), crc_bytewise(data, start), n)
            self.assertEqual(fit.crc16(memoryview(data)[1:]), crc_bytewise(data[1:]))


class StreamMetrics(unittest.TestCase):
    def test_mean_max_unchanged(self):
        r = random.Random(3)
        for n in (1, 2, 30, 61, 1201, 4000):
            w = [r.choice([0.0, r.uniform(0, 1100)]) for _ in range(n)]
            self.assertEqual(metrics.mean_max(w), mean_max_plain(w))

    def test_mean_agrees_with_statistics_at_kept_precision(self):
        r = random.Random(5)
        for xs in ([r.uniform(0, 900) for _ in range(5000)], [r.randrange(60, 190) for _ in range(777)], [0.05, 0.15]):
            self.assertEqual(round(metrics._mean(xs), 1), round(statistics.mean(xs), 1))


class StreamSampleCheck(unittest.TestCase):
    def errors(self, samples):
        a = dict(activity(), streams={'watts': samples})
        return schema.validate(bundle([a]))[0]

    def test_numbers_and_null_pass(self):
        self.assertEqual(self.errors([1, 2.5, None, 0]), [])

    def test_bool_strings_and_lists_fail(self):
        for bad in ([True], [1, False], ['200'], [[1]], [{}]):
            self.assertTrue(self.errors(bad), bad)


class CacheVersionPerAdapter(unittest.TestCase):
    """Changing one adapter's code re-reads only its own extracts, not a 300 MB Strava export."""

    def files(self, key):
        mods = [sources.ADAPTERS[key]] if key else list(sources.ADAPTERS.values())
        roots = [sources.__file__, schema.__file__, metrics.__file__] + [m.__file__ for m in mods]
        return {os.path.relpath(p, sources._PKG).replace(os.sep, '/') for p in sources._closure(roots)}

    def test_each_adapter_covers_what_it_imports(self):
        common = {'sources/__init__.py', 'domain/schema.py', 'domain/metrics.py', 'domain/ratings.py'}
        self.assertEqual(self.files('garmin_api'), common | {'sources/garmin_api.py', 'sources/garmin.py',
                                                             'domain/recording.py', 'domain/devices.py',   # ADR 0043
                                                             'sources/locations.py',    # its trim (ADR 0030)
                                                             'platform/unpack.py'})
        self.assertNotIn('sources/locations.py', self.files('strava_export'))
        self.assertLessEqual(common | {'sources/strava_export.py', 'sources/activity_files.py', 'platform/fit.py'},
                             self.files('strava_export'))
        self.assertNotIn('sources/garmin.py', self.files('strava_export'))
        self.assertNotIn('platform/fit.py', self.files('garmin'))

    def test_unknown_adapter_covers_every_adapter(self):
        everything = self.files(None)
        for key in sources.ADAPTERS:
            self.assertLessEqual(self.files(key), everything)
        self.assertEqual(sources.code_version('no-such'), sources.code_version(None))

    def test_versions_differ_by_adapter(self):
        self.assertEqual(len({sources.code_version(k) for k in sources.ADAPTERS}), len(sources.ADAPTERS))

    def test_rebuild_keys_the_cache_by_the_extracts_adapter(self):
        with TempRoot() as t:
            service.ingest(t.paths, t.write('a.json', bundle([activity()])))
            seen = []
            real = sources.code_version
            with mock.patch.object(sources, 'code_version', side_effect=lambda a=None: seen.append(a) or real(a)), \
                    mock.patch.object(sources, 'load', side_effect=AssertionError('adapter re-run')):
                service.rebuild(t.paths)
            self.assertEqual(seen, ['canonical'])
            e = extracts.load_manifest(t.paths)['extracts'][0]
            self.assertEqual(os.listdir(os.path.join(t.paths.raw, 'cache')), [
                f"{cache.key(e['sha256'], 'canonical', e.get('adapter_options'), real('canonical'))}.json"])



def workers(n):
    return mock.patch.dict(os.environ, {'TRAININGLOAD_WORKERS': str(n)})


class WorkerProcesses(unittest.TestCase):
    """Work done in worker processes must give what a serial run gives, in the same order."""

    def test_map_keeps_order_and_falls_back(self):
        with workers(2):
            self.assertEqual(list(parallel.map_ordered(abs, range(-20, 0))), list(range(20, 0, -1)))
            self.assertEqual(list(parallel.map_ordered(abs, [-1], min_items=2, local=lambda x: 'here')), ['here'])
        with workers(1):
            self.assertFalse(parallel.runs_in_parallel(1000, 2))

    def test_errors_keep_their_details_across_processes(self):
        e = pickle.loads(pickle.dumps(DataError('Bundle rejected', ['a', 'b'])))
        self.assertEqual((type(e), str(e), e.details), (DataError, 'Bundle rejected', ['a', 'b']))

    def strava_export(self, d):
        rows, files = [], {}
        for i in range(6):
            t = T0 + timedelta(days=i)
            rows.append(dict(id=str(100 + i), date=f'{t:%b} {t.day}, {t:%Y}, {t.hour % 12 or 12}:{t:%M:%S %p}', type='Ride', elapsed=600,
                             metres=5000, file=f'activities/{i}.fit' if i != 5 else ''))
            if i < 3:
                files[f'activities/{i}.fit'] = fit_file(t, [150 + 10 * i] * 600, [130] * 600)
        files['activities/3.fit'] = b'not a fit file at all'
        files['activities/4.fit'] = fit_file(T0 + timedelta(days=4), [200] * 600, [140] * 600, cut_last=40)
        return strava_zip(os.path.join(d, 'export.zip'), rows, files)

    def test_strava_export_files_read_in_workers(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        path = self.strava_export(d)
        with workers(1):
            serial = strava_export.read(path, {'tz': 'UTC'})
        with workers(2), mock.patch.object(strava_export, 'PARALLEL_MIN_FILES', 1):
            self.assertTrue(parallel.runs_in_parallel(5, strava_export.PARALLEL_MIN_FILES))
            pooled = strava_export.read(path, {'tz': 'UTC'})
        self.assertEqual(pooled, serial)
        self.assertEqual(len(serial[0]['activities']), 6)
        self.assertTrue(any('could not be read' in w for w in serial[2]))

    def test_rebuild_converts_in_workers(self):
        with TempRoot() as t:
            for n in range(3):
                service.ingest(t.paths, t.write(f'{n}.json', bundle([activity(uid=f'garmin:{n}', np_w=200 + n)])))
            want = master.load(t.paths)
            for n_workers in (1, 2):
                shutil.rmtree(os.path.join(t.paths.raw, 'cache'))
                with workers(n_workers):
                    service.rebuild(t.paths)
                self.assertEqual(master.load(t.paths), want)
                self.assertEqual(len(os.listdir(os.path.join(t.paths.raw, 'cache'))), 3)


if __name__ == '__main__':
    unittest.main()
