"""ADR 0030: Garmin extracts are stored without where each activity happened, and tl data trim takes it out of older
ones without changing any data."""
import copy, gzip, json, os, unittest
from unittest import mock

from tests.helpers import TempRoot
from trainingload import sources
from trainingload.connectors import garmin as garmin_con, garmin_api as garmin_api_con
from trainingload.ingestion import lifecycle, service
from trainingload.platform import files
from trainingload.platform.errors import DataError
from trainingload.sources import locations
from trainingload.store import extracts, master

WHERE = dict(startLatitude=51.123456, startLongitude=-0.654321, endLatitude=51.123457, endLongitude=-0.654322,
             minLatitude=51.1, maxLongitude=-0.6, locationName='Hometown', hasPolyline=True)


def raw(source='Garmin Connect (garmin_pull.js)', where=True):
    act = lambda i, day: dict({'activityId': i, 'activityName': f'Ride {i}', 'startTimeLocal': f'{day} 07:00:00',
                               'activityType': {'typeKey': 'cycling'}, 'duration': 3600.0, 'averageHR': 140.0,
                               'avgPower': 200.0, 'normPower': 210.0, 'trainingStressScore': 70.0},
                              **(WHERE if where else {}))
    return {'schema': 1, 'meta': {'source': source, 'pulled_at': '2026-02-01T08:00:00', 'mode': 'full'},
            'activities': [act(1, '2026-01-05'), act(2, '2026-01-06')],
            'hrv': [{'date': '2026-01-05', 'last_night_avg': 60, 'weekly_avg': 58}]}


def write(t, name, obj):
    path = os.path.join(t.dir, name)
    data = json.dumps(obj).encode()
    if name.endswith('.gz'):
        with gzip.open(path, 'wb') as f:
            f.write(data)
    else:
        with open(path, 'wb') as f:
            f.write(data)
    return path


def stored_text(t, e):
    return locations._read(extracts.path_of(t.paths, e)).decode()


def untrimmed(t, name, obj):
    """Ingest as before ADR 0030: stored as received, locations and all."""
    with mock.patch.object(sources, 'trimmer', return_value=None):
        return service.ingest(t.paths, write(t, name, obj))['extract_id']


class Ingest(unittest.TestCase):
    def test_a_bundle_is_stored_without_locations_and_still_recognised(self):
        for name, source in (('garmin_bundle.json', 'Garmin Connect (garmin_pull.js)'),
                             ('source.json.gz', garmin_api_con.SOURCE)):
            with TempRoot() as t:
                path = write(t, name, raw(source))
                original = files.sha256(path)
                eid = service.ingest(t.paths, path)['extract_id']
                e = extracts.find(extracts.load_manifest(t.paths), eid)
                text = stored_text(t, e)
                for gone in ('Latitude', 'Longitude', 'locationName', 'Polyline', '51.12', 'Hometown'):
                    self.assertNotIn(gone, text, name)
                self.assertTrue(e['location_free'])
                self.assertEqual((e['source_sha256'], e['trimmed'][:8]), (original, 'activity'))
                self.assertIn('startLatitude', e['trimmed_keys'])
                self.assertEqual(sorted(master.load(t.paths).activities), ['garmin:1', 'garmin:2'])
                with self.assertRaises(service.AlreadyIngested):   # the same pull again: known by its own hash
                    service.ingest(t.paths, write(t, name, raw(source)))

    def test_a_bundle_without_locations_is_stored_as_received(self):
        with TempRoot() as t:
            path = write(t, 'garmin_bundle.json', raw(where=False))
            sha = files.sha256(path)
            eid = service.ingest(t.paths, path)['extract_id']
            e = extracts.find(extracts.load_manifest(t.paths), eid)
            self.assertEqual((e['sha256'], e['location_free'], e.get('trimmed')), (sha, True, None))


class Trim(unittest.TestCase):
    def test_an_older_extract_loses_its_locations_and_nothing_else(self):
        for name, source in (('garmin_bundle.json', 'Garmin Connect (garmin_pull.js)'),
                             ('source.json.gz', garmin_api_con.SOURCE)):
            with TempRoot() as t:
                eid = untrimmed(t, name, raw(source))
                man = extracts.load_manifest(t.paths)
                self.assertEqual([e['id'] for e in lifecycle.with_locations(man)], [eid])   # tl status says so
                e0 = copy.deepcopy(extracts.find(man, eid))
                before = master.load(t.paths)
                self.assertIn('Hometown', stored_text(t, e0))
                r = lifecycle.trim(t.paths, eid)
                self.assertFalse(r['unchanged'])
                e = extracts.find(extracts.load_manifest(t.paths), eid)
                self.assertNotIn('Hometown', stored_text(t, e))
                self.assertEqual((e['source_sha256'], e['location_free']), (e0['sha256'], True))
                self.assertEqual(files.sha256(extracts.path_of(t.paths, e)), e['sha256'])   # verify still agrees
                service.rebuild(t.paths)
                self.assertEqual(master.load(t.paths).activities, before.activities)         # the same data
                self.assertEqual(master.load(t.paths).daily, before.daily)
                self.assertEqual(lifecycle.with_locations(extracts.load_manifest(t.paths)), [])
                with self.assertRaisesRegex(DataError, 'already trimmed'):
                    lifecycle.trim(t.paths, eid)
                self.assertEqual(lifecycle.trim_garmin(t.paths), [])

    def test_trim_garmin_takes_every_one_and_marks_those_with_none(self):
        with TempRoot() as t:
            a = untrimmed(t, 'garmin_bundle.json', raw())
            b = untrimmed(t, 'x.json', dict(raw(where=False), meta=dict(raw()['meta'], pulled_at='2026-02-02T08:00:00')))
            rs = {r['extract']: r for r in lifecycle.trim_garmin(t.paths)}
            self.assertEqual((rs[a]['unchanged'], rs[b]['unchanged']), (False, True))
            man = extracts.load_manifest(t.paths)
            self.assertTrue(extracts.find(man, b)['location_free'] and not extracts.find(man, b).get('trimmed'))
            self.assertEqual(lifecycle.with_locations(man), [])

    def test_a_pull_stored_before_the_manifest_named_its_adapter_is_found_and_trimmed(self):
        with TempRoot() as t:
            eid = untrimmed(t, 'garmin_bundle.json', raw())
            man = extracts.load_manifest(t.paths)
            e = extracts.find(man, eid)
            e['adapter'], e['source'] = None, 'Garmin Connect web API via logged-in browser session'
            extracts.save_manifest(t.paths, man)
            self.assertEqual([x['id'] for x in lifecycle.with_locations(extracts.load_manifest(t.paths))], [eid])
            self.assertEqual([r['extract'] for r in lifecycle.trim_garmin(t.paths)], [eid])
            e = extracts.find(extracts.load_manifest(t.paths), eid)
            self.assertNotIn('Hometown', stored_text(t, e))
            self.assertEqual(lifecycle.with_locations(extracts.load_manifest(t.paths)), [])

    def test_an_interrupted_trim_puts_the_original_back(self):
        with TempRoot() as t:
            eid = untrimmed(t, 'garmin_bundle.json', raw())
            e0 = copy.deepcopy(extracts.find(extracts.load_manifest(t.paths), eid))
            with mock.patch.object(extracts, 'save_manifest', side_effect=OSError('disk full')), \
                    self.assertRaises(OSError):
                lifecycle.trim(t.paths, eid)
            e = extracts.find(extracts.load_manifest(t.paths), eid)
            self.assertEqual(e, e0)
            self.assertEqual(files.sha256(extracts.path_of(t.paths, e)), e0['sha256'])
            self.assertIn('Hometown', stored_text(t, e))


class Deterministic(unittest.TestCase):
    def test_the_same_input_gives_the_same_bytes(self):
        with TempRoot() as t:
            for name in ('a.json', 'a.json.gz'):
                src = write(t, name, raw())
                outs = []
                for i in range(2):
                    dest = os.path.join(t.dir, f'out{i}' + ('.json.gz' if name.endswith('.gz') else '.json'))
                    info = locations.trim(src, dest)
                    outs.append((files.read_bytes(dest), info['content_sha256']))
                self.assertEqual(outs[0], outs[1], name)
                self.assertEqual(locations.stored_digest(dest), outs[0][1])

    def test_one_pattern_everywhere(self):
        self.assertEqual(locations.KEY.pattern, garmin_api_con.LOCATION.pattern)
        self.assertIn(f'/{locations.KEY.pattern}/i', garmin_con.script(dict(today='2027-01-10')))
