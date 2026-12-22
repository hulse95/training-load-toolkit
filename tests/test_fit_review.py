"""The FIT tools after the code review of 2026-12-21: what a GPS strip leaves, TSS and speed after a trim, a clock
put back in step with the real date, merge and compare at their edges, and files cut short."""
import unittest
from dataclasses import replace

from tests.helpers import FAKE_LAT, FAKE_LONG, FitBuilder, fit_activity
from tests.test_fit_edits import powered
from tests.test_fit_structure import T, ride, times
from trainingload.fittools import codec, compare, edit, profile as P, structure as S
from trainingload.fittools.edits import combine, repair, strip, trim


class Strip(unittest.TestCase):
    def test_a_climb_a_segment_and_gps_metadata_lose_their_place_too(self):
        b = fit_activity()
        b.define(7, 317, [(253, 4, 0x86), (0, 4, 0x85), (1, 4, 0x85)]).data(7, T + 5, FAKE_LAT, FAKE_LONG)
        b.define(8, 160, [(253, 4, 0x86), (1, 4, 0x85), (2, 4, 0x85)]).data(8, T + 6, FAKE_LAT, FAKE_LONG)
        b.define(9, 142, [(253, 4, 0x86), (3, 4, 0x85), (4, 4, 0x85)]).data(9, T + 7, FAKE_LAT, FAKE_LONG)
        r = strip.strip(codec.decode(b.build()), ['gps'])
        f = codec.decode(codec.encode(r.file))
        for num in (317, 160, 142):
            self.assertEqual({k: v for k, v in f.first(num).raw().items() if k != 253 and v is not None}, {}, num)
        self.assertIn('developer (Connect IQ) fields are kept', ' '.join(r.changes))   # it has one: said
        self.assertNotIn('kept', ' '.join(strip.strip(codec.decode(b.build()), ['gps', 'developer']).changes))

    def test_a_split_loses_its_place_too(self):
        b = fit_activity()
        b.define(7, 312, [(253, 4, 0x86), (21, 4, 0x85), (22, 4, 0x85), (23, 4, 0x85), (24, 4, 0x85)])
        b.data(7, T + 5, FAKE_LAT, FAKE_LONG, FAKE_LAT, FAKE_LONG)
        f = codec.decode(codec.encode(strip.strip(codec.decode(b.build()), ['gps']).file))
        self.assertEqual({k: v for k, v in f.first(312).raw().items() if k != 253 and v is not None}, {})

    def test_a_cut_takes_the_stretchs_gps_metadata_with_it(self):
        b = fit_activity()
        b.define(8, 160, [(253, 4, 0x86), (1, 4, 0x85), (2, 4, 0x85)])
        for t in (T + 5, T + 30, T + 60):
            b.data(8, t, FAKE_LAT, FAKE_LONG)
        f = trim.cut(codec.decode(b.build()), T + 20, T + 40).file
        self.assertEqual([m.timestamp for m in f.messages(160)], [T + 5, T + 60])

    def test_their_names_are_the_profiles(self):
        self.assertEqual((P.MESSAGES[142], P.MESSAGES[148], P.MESSAGES[160]), ('segment_lap', 'segment_id', 'gps_metadata'))
        self.assertNotIn(113, P.MESSAGES)


class Trim(unittest.TestCase):
    def test_half_the_ride_at_the_same_power_is_half_the_tss(self):
        f = trim.trim(powered(), T, T + 59).file
        s = f.first(P.SESSION)
        self.assertAlmostEqual(s.get('training_stress_score'), 5.0, delta=0.15)
        self.assertAlmostEqual(s.get('intensity_factor'), 0.8, delta=0.01)

    def test_the_drive_home_takes_its_speed_with_it(self):
        b = FitBuilder().define(0, 0, [(0, 1, 0x00)]).data(0, 4)
        b.define(1, 20, [(253, 4, 0x86), (5, 4, 0x86), (6, 2, 0x84)])
        d = 0
        for i in range(120):   # an hour's ride at 8 m/s, then the car at 25
            v = 8 if i < 60 else 25
            b.data(1, T + i, d * 100, v * 1000)
            d += v
        b.define(2, 18, [(253, 4, 0x86), (2, 4, 0x86), (5, 1, 0x00), (7, 4, 0x86), (8, 4, 0x86), (9, 4, 0x86),
                         (14, 2, 0x84), (15, 2, 0x84)])
        b.data(2, T + 119, T, 2, 119000, 119000, d * 100, 16500, 25000)
        f = trim.trim(codec.decode(b.build()), T, T + 59).file
        s = f.first(P.SESSION)
        self.assertEqual((s.get('avg_speed'), s.get('max_speed')), (8.0, 8.0))

    def test_a_laps_enhanced_speeds_are_worked_out_again(self):
        b = FitBuilder().define(0, 0, [(0, 1, 0x00)]).data(0, 4)
        b.define(1, 20, [(253, 4, 0x86), (5, 4, 0x86), (73, 4, 0x86)])
        d = 0
        for i in range(120):
            v = 8 if i < 60 else 25
            b.data(1, T + i, d * 100, v * 1000)
            d += v
        b.define(2, 19, [(253, 4, 0x86), (2, 4, 0x86), (7, 4, 0x86), (8, 4, 0x86), (9, 4, 0x86), (110, 4, 0x86),
                         (111, 4, 0x86)])
        b.data(2, T + 119, T, 119000, 119000, d * 100, 16500, 25000)
        lap = trim.trim(codec.decode(b.build()), T, T + 59).file.first(P.LAP)
        self.assertEqual((lap.get('enhanced_avg_speed'), lap.get('enhanced_max_speed')), (8.0, 8.0))

    def test_a_climb_outside_what_is_kept_goes_and_there_is_one_start(self):
        b = fit_activity()
        b.define(7, 317, [(253, 4, 0x86), (2, 1, 0x02)]).data(7, T + 60, 1).data(7, T + 20, 2)
        b.define(8, 21, [(253, 4, 0x86), (0, 1, 0x00), (1, 1, 0x00)]).data(8, T + 2, 0, 0)   # a second start
        f = trim.trim(codec.decode(b.build()), T + 10, T + 50).file
        self.assertEqual([m.raw().get(2) for m in f.messages(317)], [2])
        starts = [m for m in f.messages(P.EVENT) if m.values().get('event_type') == S.START]
        self.assertEqual(len(starts), 1)


class Repair(unittest.TestCase):
    def test_a_clock_that_started_on_the_devices_own_count_is_put_on_the_real_date(self):
        f = ride()

        def early(m):   # the first 10 records before the device had the time: seconds since power-on
            if m.num != P.RECORD or m.timestamp is None or m.timestamp >= T + 10:
                return m
            t = m.timestamp - T + 1000
            new = edit.with_values(m, {253: t}) if not m.compressed else m
            return replace(new, timestamp=t)
        broken = codec.decode(codec.encode(S.settle(edit.update(f, early))))
        fixed = repair.repair(broken).file
        self.assertEqual(times(fixed), times(ride()))   # on the real date, not moved back to 1990


class Merge(unittest.TestCase):
    def test_a_watch_that_writes_only_enhanced_altitude_gives_its_height(self):
        b = FitBuilder().define(0, 0, [(0, 1, 0x00)]).data(0, 4).define(1, 20, [(253, 4, 0x86), (78, 4, 0x86)])
        for i in range(70):
            b.data(1, T + i, (123 + 500) * 5)
        f = combine.merge(ride(), codec.decode(b.build()), ['altitude']).file
        self.assertEqual({m.get('altitude') if m.get('altitude') is not None else m.get('enhanced_altitude')
                          for m in f.messages(P.RECORD)}, {123})

    def test_two_records_in_one_second_dont_stop_it(self):
        b = FitBuilder().define(0, 0, [(0, 1, 0x00)]).data(0, 4).define(1, 20, [(253, 4, 0x86), (3, 1, 0x02)])
        for i in range(70):
            b.data(1, T + i, 150).data(1, T + i, 151)
        b.define(2, 20, [(253, 4, 0x86), (7, 2, 0x84)]).data(2, T + 3, 200)   # another layout, same second
        combine.merge(ride(), codec.decode(b.build()), ['heart_rate'])


class Compare(unittest.TestCase):
    def test_a_range_past_the_files_is_held_to_what_they_share(self):
        def hr(n=900):
            b = FitBuilder().define(0, 0, [(0, 1, 0x00)]).data(0, 4).define(1, 20, [(253, 4, 0x86), (3, 1, 0x02), (7, 2, 0x84)])
            for i in range(n):
                b.data(1, T + i, 120 + i % 30, 150 + (i * 7) % 90)
            return codec.decode(b.build())
        out = compare.compare([(hr(), 'a'), (hr(), 'b')], offsets={'b': 0}, begin=-3600, end=7200)
        self.assertEqual((out['range']['start_s'], out['range']['end_s']), (0, 899))   # not 3 hours of gaps


class Codec(unittest.TestCase):
    def test_a_chained_header_cut_short_is_trailing_bytes(self):
        data = codec.encode(ride()) + bytes([14, 0x20, 0x54, 0x08, 9, 0, 0, 0, 0x2E, 0x46, 0x49, 0x54])
        f = codec.decode(data)
        self.assertIn('trailing_bytes', {c for c, _ in f.problems})


if __name__ == '__main__':
    unittest.main()
