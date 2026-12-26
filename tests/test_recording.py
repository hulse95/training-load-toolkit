"""What a recording holds and on what device, lost speed signals, and a speed sensor's own copies (ADR 0043)."""
import unittest
from datetime import datetime, timezone

from tests.helpers import activity, fit_file
from trainingload.analysis import report
from trainingload.domain import combine, devices, load, power_meters, recording, schema
from trainingload.platform import fit
from trainingload.sources import activity_files, garmin, strava_api


def samples(*parts):
    """1-sample-a-second recording from (seconds, metres per second, signal lost?, heart rate) parts.
    While the signal is lost the distance stands still, and the next sample has the distance covered meanwhile."""
    out: dict = dict(time=[], distance=[], velocity_smooth=[], heartrate=[])
    t, shown, true = 0, 0.0, 0.0
    for secs, speed, lost, beat in parts:
        for _ in range(secs):
            true += speed
            if not lost:
                shown = true
            out['time'].append(t)
            out['distance'].append(round(shown, 1))
            out['velocity_smooth'].append(None if lost else speed)
            out['heartrate'].append(beat)
            t += 1
    return out


class SignalGap(unittest.TestCase):
    def test_riding_while_the_signal_was_lost_is_counted(self):
        gap = recording.signal_gap(samples((300, 6, False, 120), (600, 6, True, 125), (300, 6, False, 120)))
        self.assertAlmostEqual(gap, 600, delta=2)

    def test_a_stop_is_not_a_gap(self):
        for lost in (False, True):   # speed 0, or no speed at all
            with self.subTest(lost=lost):
                self.assertEqual(recording.signal_gap(samples((300, 6, False, 120), (900, 0, lost, 70), (300, 6, False, 120))), 0)

    def test_a_position_error_is_not_a_gap(self):
        s = samples((300, 6, False, 120), (100, 100, True, 120), (300, 6, False, 120))   # 10 km in 100 s
        self.assertEqual(recording.signal_gap(s), 0)

    def test_setting_off_after_a_stop_between_sparse_samples_is_not_a_gap(self):
        s = {'time': [0, 10, 40, 70, 90, 110], 'distance': [0, 60, 60, 60, 180, 300]}   # 120 m in 20 s: riding on
        self.assertEqual(recording.signal_gap(s), 0)

    def test_a_crawl_after_a_long_stop_is_not_a_gap(self):
        self.assertEqual(recording.signal_gap(samples((300, 6, False, 120), (3000, 0.1, True, 70), (300, 6, False, 120))), 0)

    def test_a_sensor_that_wakes_late_is_told_from_a_wait_by_heart_rate(self):
        def late(beat):
            s = samples((1500, 0, True, beat), (180, 5, False, 110))
            return recording.signal_gap(s)
        self.assertAlmostEqual(late(112), 1500, delta=2)
        self.assertEqual(late(80), 0)
        self.assertEqual(late(None), 0)   # nothing to tell them apart

    def test_without_distance_or_time_there_is_none(self):
        for s in (None, {}, {'time': [0, 1]}, {'time': [0, 1], 'distance': [0]}, {'distance': [1, 2]}):
            with self.subTest(s=s):
                self.assertEqual(recording.signal_gap(s), 0)

    def test_load_uses_the_riding_the_moving_time_missed(self):
        th = {'lthr': 170, 'resting_hr': 50}
        a = activity('garmin:1', '2026-01-05 07:00:00', hours=0.5, avg_hr=110, moving_s=300.0)
        short = load.tss_for(a, 'bike', th).tss
        full = load.tss_for(dict(a, signal_gap_s=1500), 'bike', th).tss
        self.assertAlmostEqual(full / short, 6)
        self.assertEqual(load.moving_seconds(dict(a, signal_gap_s=9000)), 1800)     # never more than the session
        self.assertEqual(load.moving_seconds(dict(a, moving_s=2000.0)), 2000)      # nor less than the source says
        self.assertEqual(load.moving_seconds(dict(a, moving_s=0)), 1800)


class Recorded(unittest.TestCase):
    def test_channels_that_sent_nothing_are_not_recorded(self):
        self.assertEqual(recording.channels({'time': [0, 1], 'heartrate': [None, 120], 'watts': [0, 0], 'distance': [0, 5.1],
                                             'altitude': [0, 0]}), ['hr', 'distance', 'altitude'])
        self.assertIsNone(recording.channels({'time': [0, 1]}))
        self.assertEqual(tuple(recording.CHANNELS.values()), schema.RECORDED)

    def test_garmin_activity_carries_types_gap_and_device(self):
        raw = dict(activityId=1, startTimeLocal='2026-01-05 07:00:00', activityType={'typeKey': 'cycling'}, duration=1200,
                   movingDuration=600)
        st = samples((300, 6, False, 120), (600, 6, True, 125), (300, 6, False, 120))
        a = garmin.activity(raw, st, {'manufacturer': 1, 'product': 3121})
        self.assertEqual((a['recorded'], a['device']), (['hr', 'speed', 'distance'], 'Edge 530'))
        self.assertAlmostEqual(load.moving_seconds(a), 1200, delta=2)
        self.assertFalse({'recorded', 'device', 'signal_gap_s'} & set(garmin.activity(raw)))   # unknown, not empty

    def test_strava_estimated_power_is_not_recorded(self):
        st = {'watts': {'data': [200, 210]}, 'heartrate': {'data': [120, 121]}}
        self.assertEqual(strava_api.recorded(st, False), ['hr'])
        self.assertEqual(strava_api.recorded(st, True), ['hr', 'power'])
        self.assertIsNone(strava_api.recorded(None, True))

    def test_device_names(self):
        self.assertEqual([devices.name(*x) for x in ((1, 3121), (1, 3349), (1, 64999), (1, None), (260, 4), (9999, 1), (None, None))],
                         ['Edge 530', 'Edge 530', 'Garmin product 64999', 'Garmin', 'Zwift', None, None])

    def test_temperature_is_the_settled_one(self):
        def of(minutes, temp_at):   # a sample every 5 s; temp_at(minute) is the reading
            time = list(range(0, minutes * 60 + 1, 5))
            return recording.temperature(dict(time=time, temp=[temp_at(t / 60) for t in time]))
        settled = dict(avg_temp_c=12, max_temp_c=12)
        for minutes, warm, room in ((90, 8, 25), (90, 25, 25), (90, 25, 2), (30, 14, 25)):   # 2: a cold garage, in summer
            self.assertEqual(of(minutes, lambda m, w=warm, r=room: r if m < w else 12), settled)
        self.assertEqual(of(90, lambda m: 25 if m < 35 else 12)['max_temp_c'], 25)   # no more than 30 minutes is left out
        self.assertEqual(of(19, lambda m: 25 if m < 5 else 12), {})                  # too short to tell
        cooling = of(90, lambda m: round(12 + 13 * 0.8 ** m))
        self.assertTrue(cooling['max_temp_c'] <= 14 and cooling['avg_temp_c'] <= 12.1, cooling)
        # outside from the start: every reading counts, and a hot spell later on does too
        self.assertEqual(of(60, lambda m: 13 if m < 6 else 12), dict(avg_temp_c=12.1, max_temp_c=13))
        self.assertEqual(of(90, lambda m: 20 if m > 70 else 12)['max_temp_c'], 20)
        gap = recording.temperature(dict(time=[0, 60, 2400, 9000], temp=[25, 24, None, 12]))   # nothing to settle at: half is left out
        self.assertEqual(gap, settled)
        self.assertEqual(recording.temperature(dict(temp=[None, 0, -2])), dict(avg_temp_c=-1, max_temp_c=0))   # 0 is a reading
        for none in (None, {}, dict(time=[0], temp=[None])):
            self.assertEqual(recording.temperature(none), {})

    def test_every_source_with_samples_gives_the_temperature(self):
        a = dict(id=1, start_date_local='2026-01-05T07:00:00Z', elapsed_time=2, type='Ride')
        want = dict(avg_temp_c=11, max_temp_c=12)
        for st in ({'temp': {'data': [10, 12]}}, [{'type': 'temp', 'data': [10, 12]}]):
            got = strava_api.activity(a, st)
            self.assertEqual({k: got[k] for k in want}, want)
        raw = dict(activityId=1, startTimeLocal='2026-01-05 07:00:00', activityType={'typeKey': 'cycling'}, duration=1400)
        got = garmin.activity(raw, dict(time=[0, 700, 1400], temp=[30, 10, 12]))
        self.assertEqual({k: got[k] for k in want}, want)

    def test_the_power_sensor_is_found_among_a_files_devices(self):
        strap, stages, ble, trainer = (1, 120, 1, 4130, 5), (1, 11, 69, 3), (3, 2, None, None), (1, 17, 89, 1)
        for sensors, want in (((), None), ((strap,), None), ((strap, stages), 'Stages'), ((ble,), 'Bluetooth power meter'),
                              ((trainer, stages), 'Stages'), ((trainer,), 'Tacx'), (((1, 11, None, 3), stages), 'Stages'),
                              (((1, 2, 69, 3),), None), (((1, 11, 9999, 3),), 'Power meter (make 9999)')):
            with self.subTest(sensors=sensors):
                data = fit_file(datetime(2026, 1, 5, 7, tzinfo=timezone.utc), [200] * 60, [120] * 60, sensors=sensors)
                info = fit.read(data)['device_info']
                self.assertNotIn('123456789', str(fit.power_sensor(info)) + str(activity_files.parse_fit(data, timezone.utc)))
                self.assertEqual(devices.meter(fit.power_sensor(info)), want)
                self.assertEqual(activity_files.parse_fit(data, timezone.utc)[0]['power_meter'], want)

    def test_a_meter_goes_by_its_own_name_once_it_has_given_it(self):
        def ride(n, *sensor):
            data = fit_file(datetime(2026, 1, n, 7, tzinfo=timezone.utc), [200] * 60, [120] * 60, sensors=(sensor,))
            return activity_files.finish(activity_files.parse_fit(data, timezone.utc)[0], 'fit', n)
        ant, ble, mystery, no_id = ride(5, 1, 11, 29, 1033, 111), ride(1, 3, 2, None, None, 111), ride(2, 1, 11, None, None, 222), ride(3, 3, 2, None, None, 0)
        self.assertEqual(ant['power_meter_id'], ble['power_meter_id'])   # one meter over either radio
        self.assertNotEqual(ant['power_meter_id'], mystery['power_meter_id'])
        self.assertNotIn('power_meter_id', no_id)
        def shown(names=None):
            return [a['power_meter'] for a in power_meters.named([ant, ble, mystery, no_id], [ant, ble, mystery, no_id], names)]
        code = mystery['power_meter_id']
        self.assertEqual(shown(), ['power2max', 'power2max', f'ANT+ power meter {code}', 'Bluetooth power meter'])
        self.assertEqual(shown({code.upper(): 'Pedals', ant['power_meter_id']: 'P2M'}), ['P2M', 'P2M', 'Pedals', 'Bluetooth power meter'])

    def test_another_sensors_number_logged_as_a_meter_is_not_the_meter(self):
        def code(*sensors):
            data = fit_file(datetime(2026, 1, 5, 7, tzinfo=timezone.utc), [200] * 60, [120] * 60, sensors=sensors)
            return fit.power_sensor(fit.read(data)['device_info'])
        meter, speed = (3, 2, None, None, 111), (3, 4, 1, 3192, 222)
        want = code(meter)
        self.assertEqual(want['link'], 'ble')
        self.assertEqual(code((1, 11, None, None, 222), speed, meter), want)              # the file says 222 is a speed sensor
        self.assertEqual(code((1, 11, None, None, 333), meter, meter), want)              # it doesn't: the one listed most
        self.assertEqual(code((1, 11, None, None, 0), (1, 11, None, None, 0), meter), want)   # no number says nothing
        self.assertEqual(code((1, 17, 32, 1, 444), (1, 17, 32, 1, 444), meter), want)     # nor is it the trainer
        self.assertIsNone(code((1, 11, None, None, 222), speed))

    def test_a_meter_that_sent_no_power_is_not_its_source(self):
        data = fit_file(datetime(2026, 1, 5, 7, tzinfo=timezone.utc), [0] * 60, [120] * 60, sensors=((1, 11, 69, 3),))
        self.assertFalse({'power_meter', 'power_meter_id'} & set(activity_files.parse_fit(data, timezone.utc)[0]))

    def test_power_lent_by_another_device_says_whose_it_is(self):
        kept = activity('garmin:1', '2026-01-05 07:00:00', device='Edge 530')
        lender = dict(np_w=200, avg_power_w=180, device='Zwift')
        for start, extra, want in (('07:01:00', {}, 'Zwift'), ('07:01:00', {'power_meter': 'Stages'}, 'Stages')):
            with self.subTest(extra=extra):
                best = dict(kept)
                combine._lend(best, activity('strava:1', '2026-01-05 ' + start, **lender, **extra))
                self.assertEqual((best['np_w'], best['device'], best['power_meter']), (200, 'Edge 530', want))
        for power in (dict(np_w=210, avg_power_w=190), dict(avg_power_w=190)):   # its own power: not another's meter
            own = dict(kept, **power)
            combine._lend(own, activity('strava:1', '2026-01-05 07:01:00', **lender))
            self.assertNotIn('power_meter', own)

    def test_the_same_file_from_another_source_names_the_device(self):
        at = dict(start_utc='2026-01-05 07:00:00')
        kept, merges = combine.dedupe([activity('garmin:1', '2026-01-05 07:00:00', **at),
                                       activity('strava:1', '2026-01-05 07:00:00', device='Edge 530', signal_gap_s=60, **at)],
                                      {'source_priority': ['garmin', 'strava']})
        self.assertEqual((kept[0]['device'], merges[0]['filled']), ('Edge 530', []))
        self.assertNotIn('signal_gap_s', kept[0])   # it belongs to the other source's moving time

    def test_numbers_are_written_alike_whatever_the_source_sends(self):
        self.assertEqual([report._plain(v) for v in (156, 156.0, 168.12069, None, 0)], [156, 156, 168.1, '', ''])

    def test_an_unknown_data_type_is_refused(self):
        a = activity('x:1', '2026-01-05 07:00:00', recorded=['hr', 'gps'])
        errs, _ = schema.validate(dict(schema=2, meta=dict(source='x'), activities=[a]))
        self.assertTrue(any('recorded' in e for e in errs), errs)

    def test_they_describe_one_recording_so_are_not_lent_or_counted(self):
        about = dict(recorded=['hr', 'speed'], device='Edge 530', signal_gap_s=600)
        a = activity('a:1', '2026-01-05 07:00:00', start_utc='2026-01-05 07:00:00')
        b = activity('b:1', '2026-01-05 07:00:20', start_utc='2026-01-05 07:00:20', avg_hr=140, **about)
        kept, _ = combine.dedupe([a, b], {'source_priority': ['a', 'b']})
        self.assertEqual(kept[0]['avg_hr'], 140)
        self.assertFalse(set(about) & set(kept[0]))
        self.assertEqual(combine.richness(b), combine.richness({k: v for k, v in b.items() if k not in about}))


class SpeedSensorCopies(unittest.TestCase):
    """A speed sensor saves rides on its own, with a clock that drifts until its copy no longer overlaps the ride."""
    WATCH = dict(sport='ride', recorded=['hr', 'speed', 'distance', 'altitude'], avg_hr=120, distance_m=9000.0)
    SENSOR = dict(sport='ride', recorded=['speed', 'distance'], distance_m=9200.0)

    def left_out(self, *acts):
        kept, dropped, _ = combine.one_recording(list(acts))
        self.assertEqual(len(kept) + len(dropped), len(acts))
        return [x['dropped'] for x in dropped]

    def watch(self, start='2026-01-05 08:00:00', uid='garmin:watch', **kw):
        return activity(uid, start, hours=0.4, **{**self.WATCH, **kw})

    def sensor(self, start, uid='garmin:sensor', hours=0.4, **kw):
        return activity(uid, start, hours=hours, **{**self.SENSOR, **kw})

    def test_a_copy_whose_clock_is_off_is_left_out(self):
        for start in ('2026-01-05 07:43:00', '2026-01-05 07:34:00'):   # a little overlap, then none
            with self.subTest(start=start):
                self.assertEqual(self.left_out(self.watch(), self.sensor(start)), ['garmin:sensor'])

    def test_what_holds_more_or_is_indoors_or_corrected_stays(self):
        early = '2026-01-05 07:43:00'
        for name, kw in (('heart rate', dict(recorded=['hr', 'speed', 'distance'])), ('unknown', dict(recorded=None)),
                         ('indoor', dict(sport='indoor_ride')), ('run', dict(sport='run')),
                         ('corrected', dict(_corrected=['name']))):
            with self.subTest(name):
                self.assertEqual(self.left_out(self.watch(), self.sensor(early, **kw)), [])

    def test_a_ride_only_the_sensor_recorded_stays(self):
        self.assertEqual(self.left_out(self.sensor('2026-01-05 07:43:00')), [])
        self.assertEqual(self.left_out(self.watch(), self.sensor('2026-01-05 06:30:00')), [])                      # too far
        self.assertEqual(self.left_out(self.watch(), self.sensor('2026-01-05 07:34:00', distance_m=6000.0)), [])   # another ride
        self.assertEqual(self.left_out(self.watch(), self.sensor('2026-01-05 07:43:00', distance_m=12000.0)), [])  # it went further

    def test_there_and_back_with_the_watch_on_one_way(self):
        # the sensor copies the ride back; the ride out, the same distance, was only on the sensor
        out, back = self.sensor('2026-01-05 07:33:00', 'garmin:out'), self.sensor('2026-01-05 08:01:00', 'garmin:back')
        self.assertEqual(self.left_out(self.watch(), out, back), ['garmin:back'])

    def test_the_kept_ride_lists_its_copies(self):
        kept, dropped, doubtful = combine.one_recording([self.watch(), self.sensor('2026-01-05 07:43:00')])
        self.assertEqual((kept[0]['merged_from'], dropped[0]['why'], doubtful), (['garmin:sensor'], 'speed sensor', []))
        self.assertEqual(kept[0]['distance_m'], 9000.0)


if __name__ == '__main__':
    unittest.main()
