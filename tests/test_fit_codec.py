"""The FIT tools' codec (ADR 0051): every kind of file comes back byte for byte, a damaged one is read as far as it
is whole and written back sound, and it reads the same values as ingest's own reader where both read them."""
import struct, unittest
from datetime import timedelta

from tests.helpers import FAKE_LAT, FAKE_SERIAL, T0, FitBuilder, fit_activity, fit_file
from trainingload.fittools import codec, profile as P
from trainingload.platform import fit


def codes(f):
    return [c for c, _ in f.problems]


class RoundTrip(unittest.TestCase):
    def assertSame(self, data):
        f = codec.decode(data)
        self.assertEqual(f.problems, [])
        self.assertEqual(codec.encode(f), data)
        return f

    def test_the_simple_file_ingest_tests_use(self):
        self.assertSame(fit_file(T0, [200] * 30, [140] * 30))
        self.assertSame(fit_file(T0, [200] * 30, [140] * 30, device=(1, 3122)))

    def test_text_is_shown_without_control_characters_and_written_back_as_it_was(self):
        data = fit_activity().build()
        named = codec.decode(data).first(P.FIELD_DESCRIPTION).get('field_name')
        odd = data[:-2].replace(named.encode(), b'\x1b[2J' + named.encode()[4:])
        odd += struct.pack('<H', fit.crc16(odd))
        f = self.assertSame(odd)
        self.assertEqual(f.first(P.FIELD_DESCRIPTION).get('field_name'), '[2J' + named[4:])

    def test_a_file_with_everything_a_device_writes(self):
        f = self.assertSame(fit_activity().build())
        self.assertEqual(sum(1 for m in f.messages(P.RECORD) if m.compressed), 63)
        self.assertEqual(len({m.definition for m in f.messages()}), 10)   # local types 0, 1 and 2 defined twice

    def test_a_12_byte_header_and_a_header_checksum_left_at_0(self):
        self.assertSame(fit_activity().build(header_size=12))
        data = self.assertSame(fit_activity().build(header_crc=False))
        self.assertEqual(data.segments[0].header_crc, 0)

    def test_chained_files(self):
        b = fit_activity().chain()
        f = self.assertSame(fit_activity(start=T0 + timedelta(hours=2), builder=b).build())
        self.assertEqual((len(f.segments), sum(1 for _ in f.messages(P.SESSION))), (2, 2))


class Values(unittest.TestCase):
    def setUp(self):
        self.f = codec.decode(fit_activity().build())

    def test_compressed_timestamps_count_on_across_roll_overs(self):
        ts = [m.timestamp for m in self.f.messages(P.RECORD)]
        t0 = int((T0 - fit.FIT_EPOCH).total_seconds())
        self.assertEqual(ts, list(range(t0, t0 + 70)))

    def test_big_endian_messages_and_scaled_values(self):
        lap = self.f.first(P.LAP)
        self.assertEqual(lap.definition.arch, 1)
        self.assertEqual((lap.get('total_elapsed_time'), lap.get('total_distance')), (70.0, 552.0))
        rec = self.f.first(P.RECORD).values()
        self.assertEqual((rec['altitude'], rec['heart_rate'], rec['position_lat']), (100.0, 130, FAKE_LAT))

    def test_what_ingest_never_reads_is_kept(self):
        """Position and the serial number: read so that they are written back, by the tools only."""
        self.assertEqual(self.f.first(P.FILE_ID).get('serial_number'), FAKE_SERIAL)
        self.assertEqual(self.f.first(P.RECORD).dev(), [(0, 0, struct.pack('<H', 3700))])
        desc = self.f.first(P.FIELD_DESCRIPTION).values()
        self.assertEqual((desc['field_name'], desc['units']), ('core_temp', 'C'))

    def test_the_same_values_as_ingests_reader(self):
        """platform/fit.py reads a whitelist; where both read a field they agree (the two readers stay in step)."""
        for data in (fit_activity().build(), fit_file(T0, [210] * 20, [150] * 20, device=(1, 3122))):
            old, new = fit.read(data), codec.decode(data)
            for name, num in (('record', P.RECORD), ('session', P.SESSION), ('file_id', P.FILE_ID)):
                ours = [{k: v for k, v in m.values().items() if k in o} for m, o in zip(new.messages(num), old[name])]
                self.assertEqual(ours, old[name], name)


class Damaged(unittest.TestCase):
    def test_a_file_cut_short_is_read_to_its_last_whole_message_and_written_back_sound(self):
        whole = fit_activity().build()
        f = codec.decode(whole[:-9])   # into the activity message
        self.assertEqual(codes(f), ['truncated', 'partial_message'])
        again = codec.decode(codec.encode(f))
        self.assertEqual(again.problems, [])
        self.assertEqual(sum(1 for _ in again.messages(P.RECORD)), 70)
        self.assertIsNone(again.first(P.ACTIVITY))

    def test_a_recording_never_closed(self):
        """The device died before writing the size: it is 0 and the space set aside is zeros."""
        body = fit_activity().build(size=0)[:-2] + b'\0' * 64
        f = codec.decode(body)
        self.assertEqual(codes(f), ['never_closed'])
        self.assertIsNotNone(f.first(P.ACTIVITY))
        self.assertEqual(codec.decode(codec.encode(f)).problems, [])

    def test_a_wrong_checksum_is_reported_and_rewritten(self):
        data = bytearray(fit_activity().build())
        data[-1] ^= 0xFF
        f = codec.decode(bytes(data))
        self.assertEqual(codes(f), ['crc'])
        self.assertEqual(codec.encode(f), fit_activity().build())

    def test_a_wrong_header_checksum(self):
        data = bytearray(fit_activity().build())
        data[12] ^= 0xFF
        self.assertEqual(codes(codec.decode(bytes(data))), ['header_crc', 'crc'])

    def test_a_message_for_a_type_nothing_defined(self):
        b = FitBuilder().define(0, 0, [(0, 1, 0x00)]).data(0, 4)
        b.body += bytes([3]) + b'\0'
        f = codec.decode(b.build())
        self.assertEqual(codes(f), ['undefined_local'])
        self.assertEqual(sum(1 for _ in f.messages()), 1)

    def test_bytes_after_the_end_are_kept_and_reported(self):
        f = codec.decode(fit_activity().build() + b'junk')
        self.assertEqual((codes(f), f.trailer), (['trailing_bytes'], b'junk'))
        self.assertTrue(codec.encode(f).endswith(b'junk'))

    def test_not_a_fit_file(self):
        for data in (b'', b'<?xml version="1.0"?><gpx/>', b'\x0e' + b'\0' * 20):
            with self.assertRaises(fit.FitError):
                codec.decode(data)


if __name__ == '__main__':
    unittest.main()
