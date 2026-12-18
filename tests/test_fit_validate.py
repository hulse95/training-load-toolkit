"""What tl fit validate finds wrong with a file, and what tl fit info says it holds, with no coordinates or
serial numbers (ADR 0051)."""
import json, unittest

from tests.helpers import FAKE_LAT, FAKE_LONG, FAKE_SERIAL, T0, FitBuilder, fit_activity, fit_file
from trainingload.fittools import codec, info, validate
from trainingload.platform import fit

T = int((T0 - fit.FIT_EPOCH).total_seconds())
FILE_ID = [(0, 1, 0x00), (1, 2, 0x84), (2, 2, 0x84)]
RECORD = [(253, 4, 0x86), (3, 1, 0x02)]
LAP = [(253, 4, 0x86), (7, 4, 0x86), (9, 4, 0x86)]
SESSION = [(253, 4, 0x86), (2, 4, 0x86), (5, 1, 0x00), (7, 4, 0x86), (9, 4, 0x86)]
ACTIVITY = [(253, 4, 0x86), (1, 2, 0x84), (5, 4, 0x86)]


def activity(times=range(T, T + 10), laps=((10, 80),), sessions=((10, 80),), num_sessions=None, file_type=4,
             file_id_first=True, activity_message=True):
    """An activity file from parts: record times, laps and sessions as (seconds, metres)."""
    b = FitBuilder()
    if not file_id_first:
        b.define(1, 20, RECORD).data(1, T, 120)
    b.define(0, 0, FILE_ID).data(0, file_type, 1, 3122)
    b.define(1, 20, RECORD)
    for t in times:
        b.data(1, t, 130)
    b.define(2, 19, LAP)
    for s, m in laps:
        b.data(2, T + s, s * 1000, m * 100)
    b.define(3, 18, SESSION)
    for s, m in sessions:
        b.data(3, T + s, T, 2, s * 1000, m * 100)
    if activity_message:
        b.define(4, 34, ACTIVITY).data(4, T + 10, len(sessions) if num_sessions is None else num_sessions, T + 3610)
    return codec.decode(b.build())


def found(f):
    return [x['code'] for x in validate.check(f)]


class Validate(unittest.TestCase):
    def test_a_sound_file_has_nothing_to_report(self):
        self.assertEqual(found(activity()), [])
        self.assertEqual(found(codec.decode(fit_activity().build())), [])

    def test_structure(self):
        whole = fit_activity().build()
        self.assertEqual(found(codec.decode(whole[:-9])), ['truncated', 'partial_message', 'no_activity'])
        f = codec.decode(whole[:-9])
        self.assertTrue(validate.errors(validate.check(f)))
        self.assertEqual(found(activity(file_id_first=False)), ['file_id_first'])

    def test_what_an_activity_file_needs(self):
        self.assertEqual(found(activity(times=(), laps=(), sessions=())), ['no_records', 'no_session', 'no_lap'])
        self.assertEqual(found(activity(activity_message=False)), ['no_activity'])
        self.assertEqual(found(activity(num_sessions=2)), ['num_sessions'])

    def test_other_kinds_of_file_skip_the_activity_checks(self):
        self.assertEqual(found(activity(times=(), laps=(), sessions=(), file_type=5)), ['not_activity'])

    def test_time(self):
        self.assertEqual(found(activity(times=[T, T + 1, T + 200000, T + 200001])), ['time_jump'])
        self.assertEqual(found(activity(times=[T, T + 2, T + 1])), ['time_backwards'])
        self.assertEqual(found(activity(times=[100, 101])), ['system_time'])
        f = activity(times=[T, T + 200000])
        self.assertEqual(validate.errors(validate.check(f))[0]['code'], 'time_jump')   # what Strava refuses

    def test_laps_that_do_not_add_up_to_the_session(self):
        self.assertEqual(found(activity(laps=((4, 40), (3, 40)))), ['lap_totals'])   # 3 s short; 1 s is allowed
        self.assertEqual(found(activity(laps=((10, 70),), sessions=((10, 2000),))), ['lap_totals'])
        self.assertEqual(found(activity(laps=((5, 40), (5, 40)))), [])

    def test_a_developer_field_with_no_description(self):
        b = FitBuilder().define(0, 0, FILE_ID).data(0, 5, 1, 3122)
        b.define(1, 20, RECORD, dev=[(7, 1, 0)]).data(1, T, 130, b'\x01')
        self.assertEqual(found(codec.decode(b.build())), ['not_activity', 'undescribed_developer_field'])


class Info(unittest.TestCase):
    def test_what_the_file_holds(self):
        data = fit_activity().build()
        r = info.summary(codec.decode(data), len(data))
        self.assertEqual((r['type'], r['segments'], r['laps'], r['valid']), ('activity', 1, 1, True))
        self.assertEqual([(d['role'], d['name'], d['software']) for d in r['devices']],
                         [('file', 'Edge 830', None), ('creator', 'Edge 830', 20.5)])
        self.assertEqual(r['sessions'][0]['sport'], 'ride')
        self.assertEqual(r['records']['count'], 70)
        self.assertEqual(r['records']['gps_points'], 70)
        self.assertEqual(r['records']['channels'], {'heart_rate': 70, 'power': 70, 'distance': 70, 'altitude': 70})
        self.assertEqual(r['developer_fields'], [dict(name='core_temp', units='C', index=0, number=0)])
        self.assertEqual(r['messages']['record'], 70)

    def test_no_coordinates_or_serial_numbers_in_what_it_says(self):
        data = fit_activity().build()
        text = json.dumps(info.summary(codec.decode(data), len(data)))
        for secret in (FAKE_SERIAL, FAKE_LAT, FAKE_LONG, FAKE_LAT + 100, FAKE_LONG - 100):
            self.assertNotIn(str(secret), text)
        self.assertIn('"serial_number": "present"', text)

    def test_device_time_is_not_a_date(self):
        self.assertEqual(info.when(100), 'device time +100s')
        self.assertEqual(info.when(T), '2026-01-05T06:00:00+00:00')

    def test_the_simple_file(self):
        data = fit_file(T0, [200] * 5, [140] * 5)
        r = info.summary(codec.decode(data), len(data))
        self.assertEqual((r['records']['gps_points'], r['devices']), (0, []))


if __name__ == '__main__':
    unittest.main()
