"""tl fit from-gpx (ADR 0111): a GPX recording as a FIT activity with its own times, and a route given its times.
Every track here is made up: a line east along a parallel, in the sea."""
import contextlib, io, json, os, tempfile, unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from trainingload.cli import tl
from trainingload.fittools import codec, from_gpx, profile as P, service, validate
from trainingload.platform import paths
from trainingload.platform.errors import ConfigError, DataError
from trainingload.sources import activity_files

T0 = datetime(2026, 5, 16, 6, 0, tzinfo=timezone.utc)
KM = 1 / 111.195   # degrees of longitude in a km along the equator
START, FINISH = '2026-05-16T08:00+02:00', '2026-05-16T10:30'


def gpx(points, kind='', tag='trk'):
    """points: [(km east, height or None, seconds after T0 or None, extra XML)]"""
    pt, seg = ('trkpt', ('<trkseg>', '</trkseg>')) if tag == 'trk' else ('rtept', ('', ''))
    body = ''.join(f'<{pt} lat="0" lon="{km * KM:.7f}">' + (f'<ele>{h}</ele>' if h is not None else '')
                   + (f'<time>{(T0 + timedelta(seconds=s)).strftime("%Y-%m-%dT%H:%M:%SZ")}</time>' if s is not None else '')
                   + f'{more}</{pt}>' for km, h, s, more in points)
    return (f'<?xml version="1.0"?><gpx xmlns="http://www.topografix.com/GPX/1/1"><{tag}><name>x</name>'
            + (f'<type>{kind}</type>' if kind else '') + f'{seg[0]}{body}{seg[1]}</{tag}></gpx>').encode()


def hill(kind='', tag='trk', height=lambda km: 60 * km if km <= 10 else 60 * (20 - km)):
    """20 km: up 600 m, and down again."""
    return gpx([(i / 10, height(i / 10), None, '') for i in range(201)], kind, tag)


def made(data, **options):
    r, out = service.make(data, 'x.gpx', options)
    return r, codec.decode(out)


def records(f):
    return [m.values() for m in f.messages(P.RECORD)]


class Route(unittest.TestCase):
    def test_it_starts_and_ends_when_told_with_the_stops_as_pauses(self):
        r, f = made(hill(), start=START, finish=FINISH, stops=['5km=20m', '15km=10m'], sport='mtb_ride')
        self.assertEqual((r['times'], r['start'], r['finish']), ('estimated', '2026-05-16 08:00', '2026-05-16 10:30'))
        self.assertEqual((r['elapsed_s'], r['moving_s']), (9000, 7200))
        self.assertEqual([(s['km'], s['seconds']) for s in r['stops']], [(5.0, 1200), (15.0, 600)])
        self.assertAlmostEqual(r['distance_m'], 20000, delta=20)
        s = f.first(P.SESSION).values()
        self.assertEqual((s['total_elapsed_time'], s['total_timer_time'], s['sport'], s['sub_sport']), (9000, 7200, 2, 8))
        self.assertEqual(validate.check(f), [])
        ts = [m.timestamp for m in f.messages(P.RECORD)]
        self.assertTrue(all(a < b for a, b in zip(ts, ts[1:])))
        self.assertEqual(sum(b - a for a, b in zip(ts, ts[1:]) if b - a > 10), 1802)   # the first record after each stop is a second on
        self.assertEqual([m.get('event_type') for m in f.messages(P.EVENT)], [0, 4, 0, 4, 0, 4])

    def test_the_toolkit_reads_it_back_as_that_ride_at_its_local_time(self):
        _, out = service.make(hill(), 'x.gpx', dict(start=START, finish=FINISH, stops=['5km=30m'], sport='gravel_ride'))
        a = activity_files.parse_fit(out, timezone.utc)[0]
        self.assertEqual((a['start_utc'], a['start_local'], a['sport']), ('2026-05-16 06:00:00', '2026-05-16 08:00:00', 'gravel_ride'))
        self.assertEqual((a['duration_s'], a['moving_s'], a['device'], a['avg_hr']), (9000, 7200, None, None))
        self.assertAlmostEqual(a['elev_gain_m'], 600, delta=10)

    def test_slower_up_than_down(self):
        for sport in ('ride', 'run'):
            _, f = made(hill(), start=START, moving='2h', sport=sport)
            half = next(v['timestamp'] for v in records(f) if v['distance'] >= 10000)
            self.assertGreater(half - f.first(P.RECORD).timestamp, 3900, sport)

    def test_slower_up_than_on_the_flat(self):
        up_from_10 = hill(height=lambda km: 60 * max(0, km - 10))
        for sport in ('ride', 'run'):
            _, f = made(up_from_10, start=START, moving='2h', sport=sport)
            half = next(v['timestamp'] for v in records(f) if v['distance'] >= 10000)
            self.assertLess(half - f.first(P.RECORD).timestamp, 3300, sport)

    def test_moving_time_and_a_finish_say_the_same(self):
        a = made(hill(), start=START, moving='2h', stops=['5km=30m'])[0]
        self.assertEqual(a, made(hill(), start=START, finish=FINISH, stops=['5km=30m'])[0])

    def test_a_stop_as_a_position(self):
        r = made(hill(), start=START, finish=FINISH, stops=[f'0.0005,{12 * KM}=10m'])[0]
        self.assertAlmostEqual(r['stops'][0]['km'], 12, delta=.1)
        with self.assertRaisesRegex(DataError, 'km from the route') as e:
            made(hill(), start=START, finish=FINISH, stops=['0.7777,0.1=10m'])
        self.assertNotIn('0.7777', str(e.exception))

    def test_a_route_that_passes_a_stop_twice_says_so(self):
        there_and_back = gpx([(min(i, 100 - i) / 5, 0, None, '') for i in range(101)])
        r = made(there_and_back, start=START, finish=FINISH, stops=[f'0,{4 * KM}=10m'])[0]
        self.assertTrue(any('passes a stop twice, at 4.0 and 16.0 km' in w for w in r['warnings']))

    def test_wandering_heights_are_not_climbing(self):
        flat = hill(height=lambda km: 100 + 4 * (round(km * 10) % 2))   # 4 m up and down every 100 m: 400 m in all
        self.assertEqual(made(flat, start=START, finish=FINISH)[0]['climb_m'], 0)
        self.assertEqual(made(hill(height=lambda km: None), start=START, finish=FINISH)[0]['climb_m'], None)

    def test_missing_heights_are_drawn_between_their_neighbours(self):
        some = hill(height=lambda km: 60 * km if km in (0, 5, 10, 20) else None)
        self.assertAlmostEqual(made(some, start=START, finish=FINISH)[0]['climb_m'], 1200, delta=10)

    def test_a_route_element_and_its_type(self):
        self.assertEqual(made(hill('Mountain Biking', 'rte'), start=START, finish=FINISH)[0]['sport'], 'mtb_ride')
        self.assertTrue(any('which sport' in w for w in made(hill(), start=START, finish=FINISH)[0]['warnings']))

    def test_across_the_180th_meridian(self):
        data = hill().replace(b'lon="0.', b'lon="179.')   # 179.0 to 179.18
        data = data.replace(b'</trkseg>', b'<trkpt lat="0" lon="-179.9"><ele>0</ele></trkpt></trkseg>')
        _, f = made(data, start=START, finish=FINISH)
        lons = [m.raw()[1] / from_gpx.SEMICIRCLES for m in f.messages(P.RECORD)]
        self.assertTrue(all(abs(x) >= 178.9 for x in lons))

    def test_what_is_refused(self):
        ok = dict(start=START, finish=FINISH)
        for options, why in (({}, 'has no times'), (dict(start=START), '--finish'), (dict(ok, moving='2h'), '--finish'),
                             (dict(ok, start='2026-05-16T08:00'), 'offset from UTC'), (dict(ok, stops=['5km=3h']), 'no time to move'),
                             (dict(ok, stops=['25km=5m']), 'not on the way'), (dict(ok, stops=['5=5m']), 'a distance'),
                             (dict(ok, stops=['5km']), 'a place and how long'), (dict(start=START, moving='5m'), 'check the times'),
                             (dict(ok, sport='virtual_ride'), 'outdoors'), (dict(ok, utc_offset='+01:00'), 'leave out'),
                             (dict(start=START, moving='2h', stops=['5km=2d']), 'nothing written')):
            with self.subTest(options=options), self.assertRaisesRegex(DataError, why):
                made(hill(), **options)


class Recording(unittest.TestCase):
    def ride(self):
        ext = '<extensions><power>{}</power><TrackPointExtension><hr>{}</hr><cad>85</cad></TrackPointExtension></extensions>'
        at = lambda i: i * 10 + (600 if i > 50 else 0)   # ten minutes' stop after point 50
        return gpx([(i / 20, 10, at(i), ext.format(150 + i % 2, 120 + i % 2)) for i in range(101)], 'cycling')

    def test_it_keeps_its_times_and_channels(self):
        r, f = made(self.ride(), utc_offset='+02:00')
        self.assertEqual((r['times'], r['elapsed_s'], r['moving_s'], r['sport']), ('recorded', 1600, 990, 'ride'))
        self.assertEqual((r['start'], len(r['stops'])), ('2026-05-16 08:00', 1))
        self.assertEqual([(v['heart_rate'], v['power'], v['cadence']) for v in records(f)[:2]], [(120, 150, 85), (121, 151, 85)])
        s = f.first(P.SESSION).values()
        self.assertEqual((s['max_heart_rate'], s['max_power'], s['avg_cadence']), (121, 151, 85))
        self.assertFalse(any('estimates' in w for w in r['warnings']))
        self.assertEqual(validate.check(f), [])

    def test_a_start_gives_it_other_times_and_drops_what_was_measured(self):
        r, f = made(self.ride(), start=START, moving='20m')
        self.assertEqual(r['times'], 'estimated')
        self.assertNotIn('heart_rate', records(f)[0])
        self.assertTrue(any('not used' in w for w in r['warnings']))

    def test_times_that_repeat_or_go_backwards(self):
        r, f = made(gpx([(0, 0, 0, ''), (.1, 0, 20, ''), (.15, 0, 20, ''), (.2, 0, 10, ''), (.3, 0, 60, '')]))
        self.assertEqual(r['points'], 3)
        self.assertTrue(any('1 point(s) whose time goes backwards' in w for w in r['warnings']))

    def test_stops_need_a_start(self):
        with self.assertRaisesRegex(DataError, '--stop needs --start'):
            made(self.ride(), stops=['1km=5m'])


class Unsound(unittest.TestCase):
    def test_not_a_track(self):
        entity = b'<?xml version="1.0"?><!DOCTYPE gpx [<!ENTITY a "aa">]><gpx>&a;</gpx>'
        for data, why in ((b'nonsense', 'Not a GPX'), (b'<tcx/>', 'Not a GPX'), (b'<gpx/>', 'no track'), (entity, 'document type'),
                          (entity.decode().replace('1.0"', '1.0" encoding="UTF-16"').encode('utf-16'), 'document type'),
                          (gpx([(0, 0, None, ''), (.01, 0, None, '')]), 'shorter than')):
            with self.subTest(data=data[:30]), self.assertRaisesRegex(DataError, why):
                made(data, start=START, finish=FINISH)

    def test_points_that_are_no_position_or_height(self):
        data = hill().replace(b'</trkseg>', b'<trkpt lat="nan" lon="0"/><trkpt lat="95" lon="0"/></trkseg>', 1)
        r, _ = made(data.replace(b'<ele>6.0</ele>', b'<ele>inf</ele>'), start=START, finish=FINISH)
        self.assertTrue(any(w.startswith('2 point(s)') for w in r['warnings']))


class Command(unittest.TestCase):
    def setUp(self):
        self.d = self.enterContext(tempfile.TemporaryDirectory())
        self.path = os.path.join(self.d, 'route.gpx')
        with open(self.path, 'wb') as fh:
            fh.write(hill())

    def tl(self, *args):
        out = io.StringIO()
        with mock.patch.object(paths, 'default', side_effect=ConfigError('no data folder')), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            tl.main(['fit', *args])
        return json.loads(out.getvalue()) if '--json' in args else out.getvalue()

    def test_shown_then_written_never_over_a_file(self):
        args = ('from-gpx', self.path, '--start', START, '--finish', FINISH, '--stop', '5km=20m', '--stop=0,0.1=10m')
        r = self.tl(*args, '--json')
        self.assertEqual((r['op'], r['applied'], len(r['stops'])), ('fit.from-gpx', False, 2))
        self.assertEqual(os.listdir(self.d), ['route.gpx'])
        self.assertIn('Nothing written', self.tl(*args))
        self.assertIn('Written', self.tl(*args, '--apply'))
        self.assertEqual(self.tl('info', os.path.join(self.d, 'route.fit'), '--json')['valid'], True)
        with self.assertRaisesRegex(DataError, 'already exists'):
            self.tl(*args, '--apply')

    def test_options_of_other_tools_and_its_own_elsewhere(self):
        for args, why in ((('from-gpx', self.path, '--scale', '2'), "from-gpx doesn't take --scale"),
                          (('from-gpx', self.path, '--format', 'csv'), "from-gpx doesn't take --format"),
                          (('sport', self.path, '--stop', '1km=5m'), 'sport doesn\'t take --stop'),
                          (('info', self.path, '--moving', '1h'), "info doesn't take --moving")):
            with self.subTest(args=args), self.assertRaisesRegex(DataError, why):
                self.tl(*args)


if __name__ == '__main__':
    unittest.main()
