"""Source adapters through the registry: FIT (via the test encoder), TCX, GPX, Strava API JSON, canonical bundles."""
import gzip, os, shutil, tempfile, unittest

from tests.helpers import T0, activity, bundle, fit_file
from trainingload import sources
from trainingload.domain import schema
from trainingload.platform import fit
from trainingload.sources import activity_files, apple_health, garmin, strava_api, whoop_export


class Files(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.dir)

    def write(self, name, data):
        p = os.path.join(self.dir, name)
        with open(p, 'wb' if isinstance(data, bytes) else 'w') as f:
            f.write(data)
        return p

    def load(self, name, data, **options):
        return sources.load(self.write(name, data), None, options)

    # ---- FIT
    def test_fit_ride(self):
        b, key, errs, warns, opts = self.load('ride.fit', fit_file(T0, [200] * 600, [150] * 600))
        self.assertEqual((key, errs), ('file', []))
        a = b['activities'][0]
        self.assertEqual(a['sport'], 'ride')
        self.assertEqual(a['start_local'], '2026-01-05 07:00:00')   # device local time (+1 h), not the zone option
        self.assertEqual(a['duration_s'], 600)
        self.assertAlmostEqual(a['np_w'], 200.0)                    # derived from the record stream
        self.assertEqual(a['avg_hr'], 150)
        self.assertEqual(a['mean_max_power']['300'], 200.0)
        self.assertNotIn('streams', a)

    def test_fit_gz_and_named_source(self):
        b, key, errs, _, _ = self.load('ride.fit.gz', gzip.compress(fit_file(T0, [180] * 60, [140] * 60)), source='wahoo')
        self.assertEqual(errs, [])
        self.assertEqual(b['activities'][0]['uid'][:6], 'wahoo:')

    def test_fit_corrupt_crc_is_a_warning_not_silence(self):
        data = bytearray(fit_file(T0, [200] * 60, [150] * 60))
        data[-1] ^= 0xFF
        b, _, errs, warns, _ = self.load('bad.fit', bytes(data))
        self.assertEqual(errs, [])
        self.assertTrue(any('checksum' in w for w in warns), warns)

    def test_fit_truncated(self):
        b, _, errs, warns, _ = self.load('cut.fit', fit_file(T0, [200] * 60, [150] * 60)[:-200])
        self.assertTrue(errs or warns)

    def test_fit_sport_mapping(self):
        self.assertEqual(fit.sport(2, 58), 'virtual_ride')
        self.assertEqual(fit.sport(1, 0), 'run')
        self.assertEqual([fit.sport(2, 5), fit.sport(2, 11), fit.sport(1, 67), fit.sport(4, 1), fit.sport(64, 94)],
                         ['indoor_ride', 'gravel_ride', 'run', 'treadmill_run', 'racket'])   # spin, cyclocross, ultra, gym
        self.assertEqual(fit.sport(10, 26), 'unknown')   # generic cardio: scored from HR, not capped as light activity

    def test_variants_of_a_sport_are_not_unknown(self):
        for key, want in (('ultra_run', 'run'), ('cyclocross', 'gravel_ride'), ('track_cycling', 'ride'),
                          ('indoor_running', 'treadmill_run'), ('rowing_v2', 'row'), ('tennis_v2', 'racket'),
                          ('skate_skiing', 'nordic_ski'), ('skate_skiing_ws', 'nordic_ski'), ('hiit', 'strength'),
                          ('backcountry_skiing_snowboarding_ws', 'alpine_ski'), ('kayaking_v2', 'unknown'),
                          ('indoor_cardio', 'unknown'), ('soccer', 'unknown'), (None, 'unknown')):
            self.assertEqual(garmin.sport(key), want, key)
        self.assertEqual(strava_api.sport('Padel'), 'racket')

    def test_every_map_names_canonical_sports(self):
        for m in (garmin.SPORT_MAP, strava_api.SPORT_MAP, fit.SPORT, fit.SUB_SPORT, activity_files.TEXT_SPORT,
                  apple_health.SPORTS, whoop_export.SPORTS):
            self.assertEqual(set(m.values()) - set(schema.SPORTS), set())

    def test_fit_reader_crc(self):
        self.assertEqual(fit.crc16(b'123456789'), 0xBB3D)   # CRC-16/ARC check value

    # ---- TCX / GPX
    TCX = '''<?xml version="1.0"?><TrainingCenterDatabase xmlns="http://www.garmin.com/xmlschemas/TrainingCenterDatabase/v2">
      <Activities><Activity Sport="Running"><Id>2026-01-05T06:00:00Z</Id><Lap><TotalTimeSeconds>120</TotalTimeSeconds>
      <DistanceMeters>400</DistanceMeters><Track>
      <Trackpoint><Time>2026-01-05T06:00:00Z</Time><HeartRateBpm><Value>140</Value></HeartRateBpm></Trackpoint>
      <Trackpoint><Time>2026-01-05T06:02:00Z</Time><HeartRateBpm><Value>160</Value></HeartRateBpm></Trackpoint>
      </Track></Lap></Activity></Activities></TrainingCenterDatabase>'''

    def test_tcx(self):
        b, key, errs, warns, opts = self.load('run.tcx', '\n  ' + self.TCX, tz='Europe/London')
        a = b['activities'][0]
        self.assertEqual((a['sport'], a['distance_m'], a['avg_hr']), ('run', 400, 150))
        self.assertEqual(a['start_local'], '2026-01-05 06:00:00')   # London is UTC in January
        self.assertEqual(opts['tz'], 'Europe/London')               # recorded for rebuild

    def test_gpx_distance_without_storing_positions(self):
        gpx = '''<gpx xmlns="http://www.topografix.com/GPX/1/1"><trk><name>Loop</name><type>cycling</type><trkseg>
          <trkpt lat="51.0" lon="0.0"><ele>10</ele><time>2026-01-05T06:00:00Z</time></trkpt>
          <trkpt lat="51.01" lon="0.0"><ele>30</ele><time>2026-01-05T06:05:00Z</time></trkpt>
          </trkseg></trk></gpx>'''
        b, _, errs, _, _ = self.load('loop.gpx', gpx, tz='UTC')
        a = b['activities'][0]
        self.assertEqual(a['sport'], 'ride')
        self.assertAlmostEqual(a['distance_m'], 1112, delta=2)
        self.assertEqual(a['elev_gain_m'], 20)
        self.assertFalse({'lat', 'lon', 'latlng'} & set(a))

    def test_garbage_is_rejected(self):
        _, _, errs, _, _ = self.load('x.fit', b'not a fit file at all')
        self.assertTrue(errs)
        _, _, errs, _, _ = self.load('x.json', '{"hello": 1}')
        self.assertTrue(errs)

    # ---- JSON sources
    def test_strava_api(self):
        raw = {'format': 'strava_api', 'pulled_at': '2026-01-06T08:00:00', 'athlete': {'ftp': 250},
               'activities': [{'id': 7, 'start_date_local': '2026-01-05T07:00:00Z', 'start_date': '2026-01-05T07:00:00Z',
                               'elapsed_time': 3600, 'moving_time': 3500, 'sport_type': 'VirtualRide', 'trainer': True,
                               'average_watts': 180, 'device_watts': True, 'average_heartrate': 140}],
               'streams': {'7': {'watts': [180] * 60, 'time': list(range(60))}}}
        import json
        b, key, errs, _, _ = self.load('s.json', json.dumps(raw))
        self.assertEqual((key, errs), ('strava', []))
        a = b['activities'][0]
        self.assertEqual((a['uid'], a['sport']), ('strava:7', 'virtual_ride'))
        self.assertEqual(b['thresholds']['ftp_w'], 250)

    def test_canonical_bundle_and_bare_list(self):
        import json
        b, key, errs, _, _ = self.load('c.json', json.dumps(bundle([activity()])))
        self.assertEqual((key, errs), ('canonical', []))
        _, key, errs, _, _ = self.load('l.json', json.dumps([activity()]))
        self.assertTrue(errs)   # a bare list matches no adapter unless it looks like one: rejected, not guessed

    def test_every_adapter_declares_its_contract(self):
        for m in sources.JSON_ADAPTERS.values():
            for attr in ('KEY', 'detect', 'validate_raw', 'to_canonical'):
                self.assertTrue(hasattr(m, attr), f'{m.__name__} lacks {attr}')
        for m in sources.FILE_ADAPTERS.values():
            for attr in ('KEY', 'EXTENSIONS', 'read'):
                self.assertTrue(hasattr(m, attr), f'{m.__name__} lacks {attr}')
