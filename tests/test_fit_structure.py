"""The FIT edits that change a file's structure (ADR 0051, phase 3): trim, cut, laps, join, merge, fill gaps and
repair. Each leaves a sound file whose laps and session add up to its records, keeps what it didn't mean to change,
and ingest's own reader sees the result."""
import os, tempfile, unittest
from dataclasses import replace
from datetime import timedelta
from unittest import mock

from tests.helpers import T0, FitBuilder, fit_activity
from trainingload.fittools import codec, edit, profile as P, run as fit_run, structure as S, tools, validate
from trainingload.fittools.edits import combine, gaps, laps, repair, trim
from trainingload.platform import fit
from trainingload.platform.errors import DataError

T = int((T0 - fit.FIT_EPOCH).total_seconds())


def ride(start=None, n=70):
    """fit_activity: n records a second apart, 8 m each, a lap and a session; records mostly compressed."""
    return codec.decode(fit_activity(start=start, n=n).build())


def sound(test, f):
    """Written and read again: no findings at all (laps add up to the session), and stable."""
    data = codec.encode(f)
    again = codec.decode(data)
    test.assertEqual(validate.check(again), [])
    test.assertEqual(codec.encode(again), data)
    return again


def times(f):
    return [m.timestamp for m in f.messages(P.RECORD)]


def dist(f):
    return [m.get('distance') for m in f.messages(P.RECORD)]


def by_ingest(f):
    """The session as the toolkit's own FIT reader (ingest's) reads it."""
    r = fit.read(codec.encode(f))
    assert len(r['session']) == 1, r['session']
    return r['session'][0]


class Places(unittest.TestCase):
    def test_a_place_is_a_time_from_either_end_a_distance_or_a_clock_time(self):
        f = ride()
        self.assertEqual(S.point(f, '+10s'), T + 10)
        self.assertEqual(S.point(f, '-9s'), T + 60)
        self.assertEqual(S.point(f, '0.1km'), T + 13)            # 8 m a second: the first record at 100 m or more
        self.assertEqual(S.point(f, '2026-01-05T06:00:30'), T + 30)
        self.assertEqual(S.point(f, '2026-01-05T07:00:30+01:00'), T + 30)

    def test_a_bare_m_is_refused_because_it_could_be_minutes_or_metres(self):
        with self.assertRaisesRegex(DataError, 'minutes or metres'):
            S.point(ride(), '10m')

    def test_a_distance_the_file_doesnt_reach_is_refused(self):
        with self.assertRaisesRegex(DataError, 'less than'):
            S.point(ride(), '5km')


class Settle(unittest.TestCase):
    def test_a_file_nothing_was_done_to_comes_back_byte_for_byte(self):
        data = fit_activity().build()
        self.assertEqual(codec.encode(S.settle(codec.decode(data))), data)

    def test_a_compressed_time_whose_base_was_dropped_is_written_in_full(self):
        f = ride()
        base = next(m for m in f.messages(P.RECORD) if m.timestamp == T + 40)
        self.assertFalse(base.compressed)
        f.segments[0].items = [i for i in f.segments[0].items if i is not base]
        again = sound(self, S.settle(f))
        self.assertEqual(times(again), [t for t in times(ride()) if t != T + 40])

    def test_a_message_moved_under_another_layout_has_its_own_defined_again(self):
        f = ride()
        items = f.segments[0].items
        event = next(i for i in items if getattr(i, 'num', None) == P.EVENT)
        f.segments[0].items = [i for i in items if i is not event] + [replace(event)]   # now after the activity
        again = codec.decode(codec.encode(S.settle(f)))
        self.assertEqual(again.problems, [])
        self.assertEqual(list(again.messages(P.EVENT))[-1].values(), event.values())


class Trim(unittest.TestCase):
    def test_what_is_outside_goes_and_the_laps_and_session_follow(self):
        r = trim.trim(ride(), T + 10, T + 50)
        f = sound(self, r.file)
        self.assertEqual(times(f), list(range(T + 10, T + 51)))
        s = f.first(P.SESSION)
        self.assertEqual((s.get('start_time'), s.timestamp, s.get('total_elapsed_time')), (T + 10, T + 50, 40))
        self.assertEqual(s.get('total_distance'), 320)
        self.assertEqual(f.first(P.LAP).get('total_distance'), 320)
        self.assertEqual(f.first(P.ACTIVITY).timestamp, T + 50)
        self.assertEqual(by_ingest(f)['total_distance'], 320)

    def test_what_it_doesnt_cut_stays_as_it_was(self):
        before = ride()
        f = trim.trim(before, T + 10, T + 50).file
        for num in (P.FILE_ID, P.DEVICE_INFO, P.FIELD_DESCRIPTION, P.DEVELOPER_DATA_ID):
            self.assertEqual([m.payload for m in f.messages(num)], [m.payload for m in before.messages(num)])
        kept = [m for m in before.messages(P.RECORD) if T + 10 <= m.timestamp <= T + 50]
        self.assertEqual([m.payload for m in f.messages(P.RECORD)][1:], [m.payload for m in kept][1:])
        self.assertEqual([m.dev() for m in f.messages(P.RECORD)], [m.dev() for m in kept])

    def test_the_timer_start_moves_to_the_new_start(self):
        f = trim.trim(ride(), T + 10, T + 50).file
        self.assertEqual([m.timestamp for m in f.messages(P.EVENT)], [T + 10])

    def test_a_trim_that_keeps_the_end_keeps_where_the_session_ended(self):
        f = trim.trim(ride(), T + 10, T + 999).file
        self.assertEqual(f.first(P.SESSION).timestamp, T + 70)

    def test_a_lap_the_trim_left_no_time_in_goes(self):
        f = laps.laps(ride(), every='20s').file
        f = sound(self, trim.trim(f, T + 5, T + 60).file)
        self.assertEqual([m.get('total_elapsed_time') for m in f.messages(P.LAP)], [15, 20, 20])
        self.assertEqual([m.get('message_index') for m in f.messages(P.LAP)], [0, 1, 2])

    def test_nothing_left_is_refused(self):
        with self.assertRaisesRegex(DataError, 'Nothing would be left'):
            trim.trim(ride(), T + 500, T + 600)


class Cut(unittest.TestCase):
    def test_the_stretch_goes_and_becomes_a_pause_with_the_distance_carrying_on(self):
        r = trim.cut(ride(), T + 20, T + 40)
        f = sound(self, r.file)
        self.assertEqual(times(f), list(range(T, T + 21)) + list(range(T + 40, T + 70)))
        d = dist(f)
        self.assertEqual(d[20], 160)
        self.assertEqual(d[21], 160)            # where it stopped: the 160 m covered in the cut are gone
        self.assertEqual(d[-1], 552 - 160)
        s = f.first(P.SESSION)
        self.assertEqual(s.get('total_elapsed_time'), 70)
        self.assertLess(s.get('total_timer_time'), 70 - 15)
        self.assertEqual(s.get('total_distance'), 552 - 160)
        kinds = [(m.timestamp, m.values().get('event_type')) for m in f.messages(P.EVENT)]
        self.assertEqual(kinds, [(T, S.START), (T + 20, S.STOP_ALL), (T + 40, S.START)])
        self.assertIn('0.16 km', r.changes[0])

    def test_a_cut_at_an_end_is_a_trim(self):
        with self.assertRaisesRegex(DataError, 'use trim'):
            trim.cut(ride(), T - 10, T + 20)

    def test_a_cut_with_nothing_in_it_is_refused(self):
        with self.assertRaisesRegex(DataError, 'no records between'):
            trim.cut(ride(), T + 20, T + 21)


class Laps(unittest.TestCase):
    def check(self, f, n):
        laps_ = list(f.messages(P.LAP))
        s = f.first(P.SESSION)
        self.assertEqual(len(laps_), n)
        self.assertEqual(sum(m.get('total_elapsed_time') for m in laps_), s.get('total_elapsed_time'))
        self.assertEqual(sum(m.get('total_distance') for m in laps_), s.get('total_distance'))
        self.assertEqual([m.get('message_index') for m in laps_], list(range(n)))
        self.assertEqual(s.get('num_laps'), None)   # the session in fit_activity has no lap count field to set
        return laps_

    def test_every_distance(self):
        f = sound(self, laps.laps(ride(), every='0.2km').file)
        laps_ = self.check(f, 3)
        self.assertEqual([m.get('lap_trigger') for m in laps_], [2, 2, 7])
        self.assertEqual([m.get('start_time') for m in laps_], [T, T + 25, T + 50])

    def test_every_time(self):
        f = sound(self, laps.laps(ride(), every='20s').file)
        laps_ = self.check(f, 4)
        self.assertEqual([m.get('total_elapsed_time') for m in laps_], [20, 20, 20, 10])
        self.assertEqual([m.get('lap_trigger') for m in laps_], [1, 1, 1, 7])

    def test_at_places(self):
        f = sound(self, laps.laps(ride(), at='+15s, 0.2km').file)
        laps_ = self.check(f, 3)
        self.assertEqual([m.get('start_time') for m in laps_], [T, T + 15, T + 25])

    def test_each_lap_has_its_own_averages(self):
        f = laps.laps(ride(), every='20s').file
        first = f.first(P.LAP)
        self.assertEqual(first.get('avg_heart_rate'), round(sum(130 + i % 20 for i in range(21)) / 21))

    def test_the_session_keeps_its_own_values(self):
        before, after = ride().first(P.SESSION), laps.laps(ride(), every='20s').file.first(P.SESSION)
        self.assertEqual(after.values(), before.values())

    def test_a_distance_without_distance_or_too_many_laps_is_refused(self):
        with self.assertRaisesRegex(DataError, 'at most'):
            laps.laps(ride(n=2000), every='1s')
        with self.assertRaisesRegex(DataError, 'Say where'):
            laps.laps(ride())


class Join(unittest.TestCase):
    def test_two_rides_one_after_another_become_one_activity(self):
        a, b = ride(), ride(start=T0 + timedelta(minutes=3))
        r = combine.join([b, a])                    # in any order: they go by time
        f = sound(self, r.file)
        self.assertEqual(times(f), times(a) + times(b))
        d = dist(f)
        self.assertEqual(d[70], d[69])               # the distance carries on from where the first stopped
        self.assertEqual(d[-1], 552 * 2)
        self.assertEqual(len(list(f.messages(P.SESSION))), 1)
        self.assertEqual(len(list(f.messages(P.FILE_ID))), 1)
        s = f.first(P.SESSION)
        self.assertEqual((s.get('start_time'), s.get('total_elapsed_time'), s.get('total_distance')), (T, 250, 1104))
        self.assertLess(s.get('total_timer_time'), 150)
        self.assertEqual([m.get('start_time') for m in f.messages(P.LAP)], [T, T + 180])
        self.assertIn('0:01:51', r.changes[0])
        self.assertEqual(by_ingest(f)['total_distance'], 1104)

    def test_files_a_day_apart_are_two_activities(self):
        with self.assertRaisesRegex(DataError, 'more than a day apart'):
            combine.join([ride(), ride(start=T0 + timedelta(days=1, minutes=5))])

    def test_files_that_overlap_are_refused(self):
        with self.assertRaisesRegex(DataError, 'merge'):
            combine.join([ride(), ride(start=T0 + timedelta(seconds=30))])

    def test_developer_fields_that_mean_something_else_are_taken_out_with_a_warning(self):
        other = fit_activity(start=T0 + timedelta(minutes=3)).build().replace(b'core_temp', b'other_tmp')
        r = combine.join([ride(), codec.decode(other)])
        self.assertTrue(r.warnings)
        f = sound(self, r.file)
        self.assertTrue(all(m.dev() for m in f.messages(P.RECORD) if m.timestamp < T + 70))
        self.assertFalse(any(m.dev() for m in f.messages(P.RECORD) if m.timestamp > T + 100))


class Merge(unittest.TestCase):
    def watch(self, offsets, hr=170):
        b = FitBuilder().define(0, 0, [(0, 1, 0x00)]).data(0, 4).define(1, 20, [(253, 4, 0x86), (3, 1, 0x02)])
        for i in offsets:
            b.data(1, T + i, hr)
        return codec.decode(b.build())

    def test_a_channel_from_the_second_device_goes_in_record_by_record(self):
        r = combine.merge(ride(), self.watch(range(0, 70, 2)), ['heart_rate'])
        f = sound(self, r.file)
        self.assertEqual({m.get('heart_rate') for m in f.messages(P.RECORD)}, {170})
        self.assertEqual(f.first(P.SESSION).get('avg_heart_rate'), 170)
        self.assertEqual(dist(f), dist(ride()))
        self.assertEqual(r.warnings, [])

    def test_a_record_with_no_reading_near_it_keeps_its_own(self):
        r = combine.merge(ride(), self.watch(range(0, 30)), ['heart_rate'])
        hr = [m.get('heart_rate') for m in r.file.messages(P.RECORD)]
        self.assertEqual(hr[:30], [170] * 30)
        self.assertEqual(hr[40:], [130 + i % 20 for i in range(40, 70)])
        self.assertTrue(r.warnings)

    def test_a_file_from_another_ride_is_refused(self):
        with self.assertRaisesRegex(DataError, 'same ride'):
            combine.merge(ride(), self.watch(range(1000, 1070)), ['heart_rate'])

    def test_a_channel_the_tool_doesnt_know_is_refused(self):
        with self.assertRaisesRegex(DataError, 'Say what to take'):
            combine.merge(ride(), self.watch(range(70)), ['speed'])

    def test_a_channel_the_layout_lacked_is_added(self):
        b = FitBuilder().define(0, 0, [(0, 1, 0x00)]).data(0, 4).define(1, 20, [(253, 4, 0x86), (4, 1, 0x02)])
        for i in range(70):
            b.data(1, T + i, 88)
        f = sound(self, combine.merge(ride(), codec.decode(b.build()), ['cadence']).file)
        self.assertEqual({m.get('cadence') for m in f.messages(P.RECORD)}, {88})


class FillGaps(unittest.TestCase):
    def joined(self):
        return combine.join([ride(), ride(start=T0 + timedelta(minutes=2))]).file

    def test_a_stop_is_filled_with_rest_and_the_timer_runs_through_it(self):
        before = self.joined()
        r = gaps.fill(before)
        f = sound(self, r.file)
        self.assertEqual(times(f), list(range(T, T + 190)))
        rest = [m for m in f.messages(P.RECORD) if T + 70 <= m.timestamp < T + 120]
        self.assertEqual({(m.get('power'), m.get('heart_rate'), m.get('position_lat')) for m in rest}, {(0, None, None)})
        self.assertEqual({m.get('distance') for m in rest}, {552})
        s = f.first(P.SESSION)
        self.assertEqual(s.get('total_timer_time'), s.get('total_elapsed_time'))
        self.assertLess(s.get('avg_power'), before.first(P.SESSION).get('avg_power'))
        self.assertEqual([m.values().get('event_type') for m in f.messages(P.EVENT)], [S.START])
        self.assertIn('50 rest record(s)', r.changes[0])

    def test_short_gaps_are_left(self):
        self.assertIn('nothing to fill', gaps.fill(ride()).changes[0])
        self.assertIn('nothing to fill', gaps.fill(self.joined(), over=100).changes[0])

    def test_a_gap_of_hours_is_two_recordings_not_a_break(self):
        f = combine.join([ride(), ride(start=T0 + timedelta(hours=7))]).file
        with self.assertRaisesRegex(DataError, 'not a break'):
            gaps.fill(f)


class Repair(unittest.TestCase):
    def test_a_file_cut_short_gets_its_session_and_activity_back(self):
        data = fit_activity().build()[:-60]
        broken = codec.decode(data)
        self.assertIn('no_session', {x['code'] for x in validate.errors(validate.check(broken))})
        r = repair.repair(broken)
        f = sound(self, r.file)
        s = f.first(P.SESSION)
        self.assertEqual((s.get('start_time'), s.get('total_elapsed_time'), s.get('total_distance')), (T, 69, 552))
        self.assertEqual(s.get('avg_heart_rate'), round(sum(130 + i % 20 for i in range(70)) / 70))
        self.assertEqual(f.first(P.ACTIVITY).get('num_sessions'), 1)
        self.assertEqual(times(f), times(ride()))
        self.assertTrue(any('cut short' in c for c in r.changes))
        self.assertEqual(by_ingest(f)['total_distance'], 552)

    def test_a_file_with_only_records_gets_a_lap_session_and_activity(self):
        b = FitBuilder().define(0, 0, [(0, 1, 0x00)]).data(0, 4).define(1, 20, [(253, 4, 0x86), (7, 2, 0x84)])
        for i in range(60):
            b.data(1, T + i, 200)
        f = sound(self, repair.repair(codec.decode(b.build())).file)
        self.assertEqual(f.first(P.LAP).get('total_elapsed_time'), 59)
        self.assertEqual(f.first(P.SESSION).get('avg_power'), 200)
        self.assertEqual(f.first(P.SESSION).get('num_laps'), 1)

    def test_a_clock_that_jumped_is_put_back_in_step(self):
        f = ride()
        n = 0

        def jump(m):
            nonlocal n
            if m.num != P.RECORD:
                return m
            n += 1
            if n <= 30:
                return m
            new = edit.with_values(m, {253: m.timestamp + 400_000_000}) if not m.compressed else m
            return replace(new, timestamp=m.timestamp + 400_000_000)
        broken = codec.decode(codec.encode(S.settle(edit.update(f, jump))))
        self.assertIn('time_jump', {x['code'] for x in validate.check(broken)})
        r = repair.repair(broken)
        fixed = sound(self, r.file)
        self.assertEqual(times(fixed), times(ride()))
        self.assertIn('jumped 1 time', r.changes[0])

    def test_a_sound_file_has_nothing_to_repair(self):
        self.assertIn('nothing to repair', repair.repair(ride()).changes[0])

    def test_bytes_after_the_end_are_taken_off(self):
        r = repair.repair(codec.decode(fit_activity().build() + b'\x00' * 7))
        self.assertEqual(codec.encode(r.file), fit_activity().build())


def as_devices_write_them(f, lap_at_start=False, saved_after=0, wheel=0, lap_gap=False):
    """ride() as real devices write it: lap and session timestamps at their start; a session saved some seconds
    after it ended; a session distance from a wheel sensor, more than the records'; laps a second apart."""
    def one(m):
        if m.num in (P.LAP, P.SESSION) and lap_at_start:
            return edit.with_values(m, {P.TIMESTAMP: m.get('start_time')})
        if m.num == P.SESSION:
            return edit.with_values(m, {P.TIMESTAMP: m.timestamp + saved_after,
                                        9: edit.to_raw(P.SESSION, 9, m.get('total_distance') + wheel)})
        return m
    f = edit.update(f, one)
    if lap_gap:
        f = laps.laps(f, every='20s').file
        later = list(f.messages(P.LAP))[1]
        f = edit.update(f, lambda m: edit.with_values(m, {2: m.get('start_time') + 1, 7: edit.to_raw(P.LAP, 7, 19)})
                        if m is later else m)
    return f


class AsDevicesWriteThem(unittest.TestCase):
    def test_laps_stamped_at_their_start_are_kept_by_a_trim(self):
        f = sound(self, trim.trim(as_devices_write_them(ride(), lap_at_start=True), T + 10, T + 50).file)
        self.assertEqual(f.first(P.LAP).get('total_elapsed_time'), 40)

    def test_a_lap_stamped_at_its_start_is_summarised_over_its_whole_time(self):
        from trainingload.fittools.edits import power
        f = power.scale(as_devices_write_them(ride(), lap_at_start=True), 0.5).file
        watts = [180 + i % 40 for i in range(70)]
        self.assertEqual(f.first(P.SESSION).get('avg_power'), round(sum(watts) / 70 * 0.5))

    def test_new_laps_add_up_to_a_session_saved_after_it_ended(self):
        sound(self, laps.laps(as_devices_write_them(ride(), saved_after=300), every='20s').file)

    def test_new_laps_add_up_to_a_session_distance_from_a_wheel_sensor(self):
        f = sound(self, laps.laps(as_devices_write_them(ride(), wheel=50), every='20s').file)
        self.assertEqual(sum(m.get('total_distance') for m in f.messages(P.LAP)), 552 + 50)

    def test_new_laps_stay_in_a_session_that_ended_before_its_records(self):
        f = edit.update(ride(), lambda m: edit.with_values(m, {7: edit.to_raw(P.SESSION, 7, 40)}) if m.num == P.SESSION else m)
        f = sound(self, laps.laps(f, every='15s').file)
        self.assertEqual([m.get('total_elapsed_time') for m in f.messages(P.LAP)], [15, 15, 10])

    def test_laps_a_second_apart_add_up_after_a_cut_and_a_trim(self):
        f = as_devices_write_them(ride(), lap_gap=True)
        sound(self, trim.cut(f, T + 30, T + 45).file)
        sound(self, trim.trim(f, T + 3, T + 66).file)


class FromTheCommandLine(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(lambda: [os.remove(os.path.join(self.d, x)) for x in os.listdir(self.d)] and os.rmdir(self.d))
        self.a, self.b = os.path.join(self.d, 'a.fit'), os.path.join(self.d, 'b.fit')
        with open(self.a, 'wb') as fh:
            fh.write(fit_activity().build())
        with open(self.b, 'wb') as fh:
            fh.write(fit_activity(start=T0 + timedelta(minutes=3)).build())

    def test_join_reads_the_files_it_is_given_and_writes_one(self):
        r = fit_run.edit_file(self.a, 'join', {}, apply=True, others=[self.b])
        self.assertEqual(r['output'], os.path.join(self.d, 'a.join.fit'))
        self.assertEqual(r['others'], [self.b])
        self.assertEqual(r['after']['sessions'][0]['total_distance'], 1104)

    def test_a_place_and_its_option_names_are_the_ones_people_type(self):
        with self.assertRaisesRegex(DataError, '--from and --to'):
            fit_run.edit_file(self.a, 'cut', dict(begin='+10s'))
        with self.assertRaisesRegex(DataError, "doesn't take --from"):
            tools.apply(ride(), 'laps', dict(begin='+10s'))
        with self.assertRaisesRegex(DataError, '--with'):
            fit_run.edit_file(self.a, 'merge', dict(take=['heart_rate']))

    def test_a_join_refused_for_its_result_writes_nothing(self):
        def no_session(fs):
            out = edit.copy(fs[0])
            out.segments[0].items = [i for i in out.segments[0].items if getattr(i, 'num', None) != P.SESSION]
            return edit.Edited(out, ['lost the session'])
        with mock.patch.object(combine, 'join', no_session):
            with self.assertRaisesRegex(DataError, 'nothing written'):
                fit_run.edit_file(self.a, 'join', {}, apply=True, others=[self.b])
        self.assertFalse(os.path.exists(os.path.join(self.d, 'a.join.fit')))
