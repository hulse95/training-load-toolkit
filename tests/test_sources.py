"""Source adapters through the registry: FIT (via the test encoder), TCX, GPX, Strava API JSON, canonical bundles."""
import gzip, os, shutil, struct, tempfile, unittest, zipfile
from datetime import datetime, timezone

from tests.helpers import activity, bundle, fit_file, strava_zip, T0, TempRoot
from trainingload import sources
from trainingload.domain import combine, metrics, schema
from trainingload.platform import fit
from trainingload.sources import activity_files, apple_health, garmin, strava_api, strava_sports, whoop_export
from trainingload.store import master
from trainingload.platform.numbers import to_float


class Files(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.dir)

    def write(self, name, data):
        p = os.path.join(self.dir, name)
        with open(p, 'wb' if isinstance(data, bytes) else 'w', encoding=None if isinstance(data, bytes) else 'utf-8') as f:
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
        for m in (garmin.SPORT_MAP, strava_sports.SPORT_MAP, fit.SPORT, fit.SUB_SPORT, activity_files.TEXT_SPORT,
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

    def test_a_tcx_lap_without_a_distance_takes_none_from_its_trackpoints(self):
        tcx = self.TCX.replace('<DistanceMeters>400</DistanceMeters>', '').replace(
            '<Time>2026-01-05T06:00:00Z</Time>', '<Time>2026-01-05T06:00:00Z</Time><DistanceMeters>3</DistanceMeters>')
        a = self.load('run.tcx', tcx, tz='UTC')[0]['activities'][0]
        self.assertIsNone(a.get('distance_m'))   # not the first trackpoint's 3 m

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

    def test_control_characters_never_get_in(self):
        """A name could otherwise recolour, retitle or rewrite the terminal it is printed in."""
        import json
        odd = activity(name='Hill\x1b[31m repeats\x07\n', device='Edge\x9b2J 1', sport_raw='caf\u00e9 \U0001f6b4')
        night = dict(date='2026-01-05', quality='GOOD\x1b]0;x\x07')
        b, _, errs, _, _ = self.load('c.json', json.dumps(bundle([odd], sleep=[night])))
        self.assertEqual(errs, [])
        a = b['activities'][0]
        self.assertEqual((a['name'], a['device'], a['sport_raw']), ('Hill [31m repeats', 'Edge 2J 1', 'caf\u00e9 \U0001f6b4'))
        self.assertEqual(b['sleep'][0]['quality'], 'GOOD ]0;x')
        _, _, errs, _, _ = self.load('d.json', json.dumps(bundle([activity('garmin:1\x1b[2J')])))
        self.assertIn("can't hold control characters", errs[0])
        self.assertNotIn('\x1b', ' '.join(errs))

    def test_every_adapter_declares_its_contract(self):
        for m in sources.JSON_ADAPTERS.values():
            for attr in ('KEY', 'detect', 'validate_raw', 'to_canonical'):
                self.assertTrue(hasattr(m, attr), f'{m.__name__} lacks {attr}')
        for m in sources.FILE_ADAPTERS.values():
            for attr in ('KEY', 'EXTENSIONS', 'read'):
                self.assertTrue(hasattr(m, attr), f'{m.__name__} lacks {attr}')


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


def raw_garmin(*acts, **meta):
    return dict(schema=1, meta=dict(source='Garmin Connect web API', pulled_at='2026-02-01T08:00:00Z', **meta),
                activities=list(acts))


def raw_act(i=1, **kw):
    return dict(dict(activityId=i, startTimeLocal='2026-01-05 07:00:00', duration=3600.0,
                     activityType={'typeKey': 'cycling'}), **kw)


def merged(*steps):
    """The master after merging (bundle, observed) in this order."""
    m = master.Master()
    for i, (b, seen) in enumerate(steps):
        m, _ = master.merge(m, b, f'e{i}', seen)
    return m


class Pulls(unittest.TestCase):
    def test_an_activity_listed_twice_is_one(self):
        g = garmin.to_canonical(raw_garmin(raw_act(1), raw_act(2), raw_act(1, activityName='Later copy')))
        self.assertEqual(schema.validate(g)[0], [])
        self.assertEqual({a['uid']: a.get('name') for a in g['activities']}, {'garmin:1': 'Later copy', 'garmin:2': None})
        a = dict(id=1, start_date_local='2026-01-05T07:00:00Z', elapsed_time=60, type='Ride')
        self.assertEqual(len(strava_api.to_canonical({'activities': [a, a]})['activities']), 1)

    def test_a_race_tag_taken_off_goes_here_too(self):
        steps = [(garmin.to_canonical(raw_garmin(raw_act(eventType={'typeKey': t}))), s)
                 for t, s in (('race', '2026-02-01'), ('training', '2026-02-02'))]
        self.assertFalse(merged(*steps).activities['garmin:1'].get('race'))
        self.assertFalse(merged(*reversed(steps)).activities['garmin:1'].get('race'))
        self.assertTrue(merged(*steps[:1]).activities['garmin:1']['race'])
        s = dict(id=1, start_date_local='2026-01-05T07:00:00Z', elapsed_time=60, type='Run')
        self.assertIs(strava_api.activity(dict(s, workout_type=0))['race'], False)
        self.assertNotIn('race', strava_api.activity(s))

    def test_another_source_can_still_say_it_was_a_race(self):
        g, s = activity('garmin:1', race=False), activity('strava:1', race=True)
        kept = lambda g: combine.dedupe([g, s], {'source_priority': ['garmin', 'strava']})[0][0]
        self.assertTrue(kept(g)['race'])
        self.assertFalse(kept(dict(g, _corrected=['race']))['race'])   # the athlete said no

    def test_a_treadmill_run_on_strava(self):
        self.assertEqual(strava_api.sport('Run', True), 'treadmill_run')
        self.assertEqual(strava_api.sport('Ride', True), 'indoor_ride')
        with TempRoot() as t:
            z = os.path.join(t.dir, 'export.zip')
            data = fit_file(datetime(2026, 1, 5, 6, tzinfo=timezone.utc), [200] * 60, [140] * 60, sport=1, sub_sport=1)
            strava_zip(z, [dict(id=1, date='Jan 5, 2026, 6:00:00 AM', type='Run', elapsed=60, metres=200, file='activities/1.fit')],
                       {'activities/1.fit': data})
            b = sources.load(z, options={'tz': 'UTC'})[0]
        self.assertEqual(b['activities'][0]['sport'], 'treadmill_run')

    def test_hard_sports_from_apple_health_are_not_capped_as_light(self):
        self.assertEqual({schema.sport_group(apple_health.SPORTS[s]) for s in ('MixedCardio', 'Hockey', 'Soccer', 'Basketball')},
                         {'other'})


class ActivityFiles(unittest.TestCase):
    def test_gpx_climbing_ignores_wandering_heights_and_tcx_has_some(self):
        pts = [100 + (i % 2) for i in range(200)] + [100 + i for i in range(51)]   # 200 s of noise, then 50 m up
        at = lambda i: f'2026-01-05T06:{i // 60:02d}:{i % 60:02d}Z'
        gpx = '<gpx><trk>' + ''.join(f'<trkpt lat="51" lon="0"><ele>{h}</ele><time>{at(i)}</time></trkpt>'
                                     for i, h in enumerate(pts)) + '</trk></gpx>'
        tcx = '<T><Activity Sport="Biking"><Id>2026-01-05T06:00:00Z</Id><Lap>' + ''.join(
            f'<Trackpoint><Time>{at(i)}</Time><AltitudeMeters>{h}</AltitudeMeters></Trackpoint>'
            for i, h in enumerate(pts)) + '</Lap></Activity></T>'
        for name, text in (('a.gpx', gpx), ('a.tcx', tcx)):
            a = activity_files.parse(name, text.encode(), {'tz': 'UTC'})[0]
            self.assertAlmostEqual(a['elev_gain_m'], 50, delta=3, msg=name)

    def test_power_that_is_all_zero_is_no_power(self):
        hr = [100] * 1200 + [150] * 2400
        a = metrics.derive_activity(activity(streams={'watts': [0] * 3600, 'heartrate': hr}))
        self.assertFalse({'avg_power_w', 'np_w', 'mean_max_power', 'hr_close_10min'} & set(a))


class Scratch(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = d.name

    def zip(self, *files):
        p = os.path.join(self.dir, 'export.zip')
        with zipfile.ZipFile(p, 'w') as z:
            for name, data in files:
                z.writestr(name, data)
        return p


class Numbers(unittest.TestCase):
    def test_commas(self):
        for text, v in (('1,234.5', 1234.5), ('1,234', 1234), ('1,234,567', 1234567), ('12,5', 12.5), ('5,02', 5.02),
                        ('-0,5', -0.5), ('12345,678', 12345.678), ('1.234,5', 1234.5), ('12.5', 12.5), ('a,b', None)):
            self.assertEqual(to_float(text, thousands=True), v, text)
        self.assertIsNone(to_float('12,5'))


class GarminThresholds(unittest.TestCase):
    def test_a_runner_without_a_cycling_lthr_keeps_the_rest(self):
        th = garmin.thresholds(dict(lthr_running=172, resting_hr=48, run_ftp_w=300, lactate_threshold_speed=0.35))
        self.assertEqual((th['run_lthr'], th['resting_hr'], th['run_ftp_w'], th['lthr']), (172, 48, 300, None))
        self.assertIsNone(garmin.thresholds({}))
        self.assertIsNone(garmin.thresholds(dict(weight_kg=70)))   # no threshold


class UnclosedFit(Scratch):
    def test_a_recording_never_closed_is_read(self):
        whole = fit_file(datetime(2026, 1, 5, 7, tzinfo=timezone.utc), [200] * 1800, [140] * 1800)
        body = whole[14:-2]
        for tail in (b'', b'\0' * 500, b'\x01\x02'):   # cut clean, space the device had set aside, half a record
            data = whole[:4] + struct.pack('<I', 0) + whole[8:12] + b'\0\0' + body + tail
            r = fit.read(data)
            self.assertEqual(len(r['record']), 1800)
            self.assertIn('never closed', r['problems'][0])
        p = os.path.join(self.dir, 'dead.fit')
        with open(p, 'wb') as f:
            f.write(data)
        b, _, errs, warns, _ = sources.load(p)
        self.assertEqual((errs, b['activities'][0]['avg_hr'], b['activities'][0]['np_w']), ([], 140, 200))
        self.assertIn('never closed', ' '.join(warns))

    def test_without_a_summary_the_last_distance_counts(self):
        t0 = int((datetime(2026, 1, 5, 7, tzinfo=timezone.utc) - fit.FIT_EPOCH).total_seconds())
        recs = struct.pack('<BBBHB', 0x40, 0, 0, 20, 3) + bytes((253, 4, 0x86, 3, 1, 0x02, 5, 4, 0x86))
        recs += b''.join(struct.pack('<BIBI', 0, t0 + i, 140, i * 800) for i in range(601))   # 8 m/s
        p = os.path.join(self.dir, 'dead.fit')
        with open(p, 'wb') as f:
            f.write(struct.pack('<BBHI4sH', 14, 0x10, 2100, 0, b'.FIT', 0) + recs)
        a = sources.load(p)[0]['activities'][0]
        self.assertEqual((a['duration_s'], a['distance_m'], a['sport']), (600, 4800, 'unknown'))
