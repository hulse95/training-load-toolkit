"""The FIT edits (ADR 0051, phase 2): each changes what it says and nothing else, the laps and session follow the
records, the result is a sound file, and ingest's own reader sees the change."""
import os, stat, struct, tempfile, unittest
from unittest import mock

from tests.helpers import FAKE_SERIAL, T0, FitBuilder, fit_activity
from trainingload.fittools import codec, edit, info, profile as P, run as fit_run, summary, tools, validate
from trainingload.fittools.edits import device, elevation, power, shift, sport, strip
from trainingload.platform import files, fit
from trainingload.platform.errors import DataError

T = int((T0 - fit.FIT_EPOCH).total_seconds())


def decode(b):
    return codec.decode(b.build() if isinstance(b, FitBuilder) else b)


def rich():
    return decode(fit_activity())


def sound(test, f):
    """Written and read again, the file has no errors, and is what was written."""
    data = codec.encode(f)
    again = codec.decode(data)
    test.assertEqual(validate.errors(validate.check(again)), [])
    test.assertEqual(codec.encode(again), data)
    return again


def powered(n=120, watts=200, hr=150):
    """A ride whose lap and session carry every power summary: NP, TSS, IF, work."""
    b = FitBuilder().define(0, 0, [(0, 1, 0x00), (1, 2, 0x84), (2, 2, 0x84)]).data(0, 4, 1, 3122)
    b.define(1, 20, [(253, 4, 0x86), (7, 2, 0x84), (3, 1, 0x02), (4, 1, 0x02)])
    for i in range(n):
        b.data(1, T + i, watts, hr, 90)
    b.define(2, 19, [(253, 4, 0x86), (2, 4, 0x86), (7, 4, 0x86), (19, 2, 0x84), (20, 2, 0x84), (33, 2, 0x84),
                     (41, 4, 0x86), (15, 1, 0x02)])
    b.data(2, T + n - 1, T, n * 1000, watts, watts, watts, watts * n, hr)
    b.define(3, 18, [(253, 4, 0x86), (2, 4, 0x86), (5, 1, 0x00), (7, 4, 0x86), (20, 2, 0x84), (21, 2, 0x84),
                     (34, 2, 0x84), (35, 2, 0x84), (36, 2, 0x84), (16, 1, 0x02), (17, 1, 0x02)])
    b.data(3, T + n - 1, T, 2, n * 1000, watts, watts, watts, 100, 800, hr, hr)   # TSS 10.0, IF 0.800
    b.define(4, 34, [(253, 4, 0x86), (1, 2, 0x84), (5, 4, 0x86)]).data(4, T + n, 1, T + n + 3600)
    return decode(b)


class Core(unittest.TestCase):
    def test_a_change_touches_only_its_own_bytes(self):
        b = FitBuilder().define(0, 0, [(0, 1, 0x00), (1, 2, 0x84), (8, 4, 0x07)]).data(0, 4, 1, b'ABCD')   # no end mark
        m = decode(b).first(P.FILE_ID)
        new = edit.with_values(m, {1: 32})
        self.assertEqual(new.payload, m.payload[:1] + struct.pack('<H', 32) + m.payload[3:])

    def test_a_field_a_layout_lacks_is_added_to_every_message_in_it(self):
        f = edit.widen(rich(), P.RECORD, [edit.spec(P.RECORD, 13)])
        self.assertTrue(all(13 in m.raw() and m.raw()[13] is None for m in f.messages(P.RECORD)))
        self.assertEqual([m.timestamp for m in f.messages(P.RECORD)], [m.timestamp for m in rich().messages(P.RECORD)])
        self.assertEqual([m.dev() for m in f.messages(P.RECORD)], [m.dev() for m in rich().messages(P.RECORD)])
        sound(self, f)

    def test_values_out_of_range_are_held_at_the_limit_not_wrapped(self):
        self.assertEqual(edit._pack_field(70000, 2, 0x84, '<'), struct.pack('<H', 65534))
        self.assertEqual(edit._pack_field(None, 2, 0x84, '<'), b'\xff\xff')

    def test_the_original_is_never_changed(self):
        f = rich()
        before = codec.encode(f)
        for tool, opts in (('sport', dict(sport='run')), ('strip', dict(what=['gps', 'developer'])),
                           ('shift', dict(by='1h')), ('elevation', dict(offset=10.0))):
            tools.apply(f, tool, opts)
        self.assertEqual(codec.encode(f), before)


class Device(unittest.TestCase):
    def test_by_name_or_number(self):
        self.assertEqual(device.resolve('edge 1040'), (1, 3843))
        self.assertEqual(device.resolve('Wahoo'), (32, None))
        self.assertEqual(device.resolve(manufacturer=1, product=3122), (1, 3122))
        with self.assertRaisesRegex(DataError, 'Did you mean: Edge 1030'):
            device.resolve('Edge 103')

    def test_file_id_and_the_creator_change_and_the_serial_stays(self):
        r = device.change(rich(), 1, 3843)
        f = sound(self, r.file)
        self.assertEqual([d['name'] for d in info.summary(f, 0)['devices']], ['Edge 1040', 'Edge 1040'])
        self.assertEqual(f.first(P.FILE_ID).get('serial_number'), FAKE_SERIAL)
        self.assertEqual(fit.read(codec.encode(f))['file_id'][0]['product'], 3843)   # ingest reads it too
        self.assertIn('Garmin Connect will credit', r.warnings[0])
        self.assertEqual(device.change(rich(), 32).warnings, [])   # only a Garmin device earns Garmin's metrics

    def test_another_maker_clears_the_old_product_and_a_name_that_would_mislead(self):
        b = FitBuilder().define(0, 0, [(0, 1, 0x00), (1, 2, 0x84), (2, 2, 0x84), (8, 16, 0x07)]).data(0, 4, 1, 3122, b'Edge 830')
        f = device.change(decode(b), 32, serial=12).file
        v = f.first(P.FILE_ID).values()
        self.assertEqual((v.get('manufacturer'), v.get('product'), v.get('product_name'), v.get('serial_number')),
                         (32, None, None, 12))


class Sport(unittest.TestCase):
    def test_sessions_and_laps(self):
        sp, sub = sport.codes('virtual_ride')
        f = sound(self, sport.change(rich(), sp, sub).file)
        self.assertEqual(fit.sport(*(fit.read(codec.encode(f))['session'][0][k] for k in ('sport', 'sub_sport'))),
                         'virtual_ride')
        b = FitBuilder().define(0, 19, [(253, 4, 0x86), (2, 4, 0x86), (25, 1, 0x00)]).data(0, T, T, 2)
        b.define(1, 18, [(253, 4, 0x86), (2, 4, 0x86)]).data(1, T, T)   # a session without a sport field gets one
        f = sport.change(decode(b), 1, 3).file
        self.assertEqual([(m.get('sport'), m.get('sub_sport')) for m in f.messages(P.SESSION)], [(1, 3)])
        self.assertEqual(f.first(P.LAP).get('sport'), 1)

    def test_names_and_numbers(self):
        self.assertEqual(sport.codes(numbers='2,58'), (2, 58))
        for bad in (dict(name='cycling'), dict(numbers='2'), dict(numbers='x,y')):
            with self.assertRaises(DataError):
                sport.codes(**bad)
        for name, codes in P.SPORTS.items():
            self.assertEqual(fit.sport(*codes), name)


class Shift(unittest.TestCase):
    def test_every_time_moves_compressed_ones_included(self):
        f0 = rich()
        f = sound(self, shift.move(f0, 3600 + 17).file)   # not a multiple of 32: every compressed offset changes
        self.assertEqual([m.timestamp for m in f.messages(P.RECORD)], [m.timestamp + 3617 for m in f0.messages(P.RECORD)])
        for num, name in ((P.SESSION, 'start_time'), (P.LAP, 'start_time'), (P.FILE_ID, 'time_created')):
            self.assertEqual(f.first(num).get(name), f0.first(num).get(name) + 3617)
        old, new = fit.read(codec.encode(f0)), fit.read(codec.encode(f))
        self.assertEqual(new['activity'][0]['local_timestamp'] - new['activity'][0]['timestamp'],
                         old['activity'][0]['local_timestamp'] - old['activity'][0]['timestamp'])   # same time zone

    def test_to_a_start_time_and_the_time_zone_alone(self):
        f0 = rich()
        by = shift.to_start(f0, '2026-01-05T08:00:00+01:00')
        self.assertEqual(by, 3600)
        tz = shift.time_zone(f0, -5 * 3600).file
        a = tz.first(P.ACTIVITY)
        self.assertEqual(a.get('local_timestamp') - a.timestamp, -5 * 3600)
        self.assertEqual([m.timestamp for m in tz.messages(P.RECORD)], [m.timestamp for m in f0.messages(P.RECORD)])

    def test_how_far_and_which_zone(self):
        self.assertEqual([shift.seconds(x) for x in ('1h30m', '-90s', '2d', '+60', '1d2h3m4s')], [5400, -90, 172800, 60, 93784])
        self.assertEqual([shift.offset(x) for x in ('+01:00', '-5', '+5:30', 'UTC')], [3600, -18000, 19800, 0])
        for bad in ('soon', '1x', '1h 2'):
            with self.assertRaises(DataError):
                shift.seconds(bad)
        with self.assertRaises(DataError):
            shift.offset('+15:00')
        with self.assertRaisesRegex(DataError, 'before 1990'):
            shift.move(rich(), -T - 10)


class Power(unittest.TestCase):
    def test_scale_follows_into_the_lap_and_session(self):
        f = sound(self, power.scale(powered(), 0.9).file)
        self.assertEqual({m.get('power') for m in f.messages(P.RECORD)}, {180})
        s, lap = f.first(P.SESSION).values(), f.first(P.LAP).values()
        self.assertEqual((s['avg_power'], s['max_power'], s['normalized_power']), (180, 180, 180))
        self.assertAlmostEqual(s['intensity_factor'], 0.72, places=3)
        self.assertAlmostEqual(s['training_stress_score'], 8.1, places=1)
        self.assertEqual((lap['avg_power'], lap['normalized_power'], lap['total_work']), (180, 180, 180 * 120))
        self.assertEqual(s['avg_heart_rate'], 150)   # untouched

    def test_spikes(self):
        f = powered()
        f = edit.update(f, lambda m: edit.with_values(m, {7: 1800}) if m.num == P.RECORD and m.timestamp == T + 5 else m)
        r = power.spikes(f, dict(power=1500))
        self.assertIn('1 power value(s) above 1500 W', r.changes[0])
        self.assertEqual(r.file.first(P.SESSION).get('max_power'), 200)

    def test_limits(self):
        for bad in (0, -1, 2.5):
            with self.assertRaises(DataError):
                power.scale(powered(), bad)
        with self.assertRaisesRegex(DataError, 'no power'):
            power.scale(strip.strip(powered(), ['power']).file, 0.9)


class Strip(unittest.TestCase):
    def test_gps_serial_and_developer_fields(self):
        f = sound(self, strip.strip(rich(), ['gps', 'serial', 'developer']).file)
        self.assertFalse(any((m.num, k) in P.POSITION | P.SERIAL and v is not None
                             for m in f.messages() for k, v in m.raw().items()))
        self.assertEqual(info.summary(f, 0)['records']['gps_points'], 0)
        self.assertFalse(any(d.dev_fields for d in {m.definition for m in f.messages()}))
        self.assertIsNone(f.first(P.FIELD_DESCRIPTION))
        self.assertEqual(f.first(P.RECORD).get('distance'), 0)   # distance stays

    def test_a_channel_and_its_summaries(self):
        f = sound(self, strip.strip(powered(), ['power']).file)
        self.assertEqual({m.get('power') for m in f.messages(P.RECORD)}, {None})
        s = f.first(P.SESSION).values()
        for gone in ('avg_power', 'max_power', 'normalized_power', 'training_stress_score', 'intensity_factor'):
            self.assertNotIn(gone, s)
        self.assertEqual(s['avg_heart_rate'], 150)

    def test_say_what(self):
        for bad in ([], ['wind']):
            with self.assertRaises(DataError):
                strip.strip(rich(), bad)


class Elevation(unittest.TestCase):
    def test_a_climb_for_an_indoor_ride(self):
        f = sound(self, elevation.ramp(powered(), 120, 450).file)
        alts = [m.get('altitude') for m in f.messages(P.RECORD)]
        self.assertEqual((alts[0], alts[-1]), (120, 570))
        self.assertEqual(f.first(P.SESSION).get('total_ascent'), 450)
        self.assertEqual(f.first(P.LAP).get('total_ascent'), 450)

    def test_move_it_up_or_down(self):
        f = elevation.offset(rich(), -25).file
        self.assertEqual(f.first(P.RECORD).get('altitude'), 75)
        with self.assertRaises(DataError):
            elevation.offset(powered(), 10)

    def test_climb(self):
        up, down = summary.climb([100, 100.4, 100.8, 101.2, 100, 103.5])
        self.assertEqual((round(up, 6), round(down, 6)), (4.7, 1.2))   # each change counted once it is 1 m
        self.assertEqual(summary.climb([0, 0.3, 0.6]), (0.6, 0.0))   # under a step at the end still happened


class Tools(unittest.TestCase):
    def test_each_tool_takes_only_its_own_options(self):
        with self.assertRaisesRegex(DataError, "doesn't take --scale"):
            tools.apply(rich(), 'sport', dict(sport='run', scale=0.9))
        for tool, opts in (('sport', {}), ('shift', {}), ('shift', dict(by='1h', start='2026-01-01T00:00')),
                           ('power', {}), ('power', dict(scale=0.9, percent=-10)), ('spikes', {}),
                           ('elevation', {}), ('elevation', dict(offset=1.0, gain=10.0)), ('device', {}), ('x', {})):
            with self.assertRaises(DataError, msg=(tool, opts)):
                tools.apply(rich(), tool, opts)


class Writing(unittest.TestCase):
    def setUp(self):
        self.d = self.enterContext(tempfile.TemporaryDirectory())
        self.path = os.path.join(self.d, 'ride.fit')
        with open(self.path, 'wb') as fh:
            fh.write(fit_activity().build())

    def test_preview_writes_nothing_and_apply_writes_a_new_file_beside_it(self):
        r = fit_run.edit_file(self.path, 'sport', dict(sport='run'))
        self.assertEqual((r['applied'], r['output']), (False, os.path.join(self.d, 'ride.sport.fit')))
        self.assertFalse(os.path.exists(r['output']))
        r = fit_run.edit_file(self.path, 'sport', dict(sport='run'), apply=True)
        self.assertEqual(stat.S_IMODE(os.stat(r['output']).st_mode), 0o600)
        self.assertEqual(r['after']['sessions'][0]['sport'], 'run')
        with self.assertRaisesRegex(DataError, 'already exists'):
            fit_run.edit_file(self.path, 'sport', dict(sport='run'), apply=True)
        with self.assertRaisesRegex(DataError, 'replace the file itself'):
            fit_run.edit_file(self.path, 'sport', dict(sport='run'), output=self.path)

    def test_an_edit_that_would_make_the_file_worse_is_refused(self):
        def broken(f, tool, opts, others=()):
            out = edit.copy(f)
            out.segments[0].items = [i for i in out.segments[0].items if getattr(i, 'num', None) != P.FILE_ID]
            return edit.Edited(out, ['lost file_id'])
        with mock.patch.object(tools, 'apply', broken):
            with self.assertRaisesRegex(DataError, 'file_id_first'):
                fit_run.edit_file(self.path, 'sport', dict(sport='run'), apply=True)
        self.assertFalse(os.path.exists(os.path.join(self.d, 'ride.sport.fit')))

    def test_write_new_never_overwrites(self):
        target = os.path.join(self.d, 'new.fit')
        files.write_new(target, b'one')
        with self.assertRaises(DataError):
            files.write_new(target, b'two')
        with open(target, 'rb') as fh:
            self.assertEqual(fh.read(), b'one')
        self.assertEqual(sorted(os.listdir(self.d)), ['new.fit', 'ride.fit'])   # no temporary file left


if __name__ == '__main__':
    unittest.main()
