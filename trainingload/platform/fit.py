"""Minimal FIT file reader (standard library only). Reads the messages the toolkit needs:
file_id, device_info (which sensor sent power), session (summary), record (per-sample timestamp, heart rate, power, cadence, speed, distance, altitude,
temperature), activity (local time). Position (latitude and longitude) is never read: no GPS leaves a file.

FIT layout: header (12 or 14 bytes) -> records -> 2-byte CRC; files may be chained. Each record is a definition
message (field layout for a local message type) or a data message (values in that layout). Developer fields
are skipped, but for a session's SESSION_EXTRAS. Reference: Garmin FIT SDK, "FIT Protocol".
"""
import hashlib, math, struct, sys
from array import array
from datetime import datetime, timedelta, timezone

FIT_EPOCH = datetime(1989, 12, 31, tzinfo=timezone.utc)

# base type -> (struct code, invalid value). z types use 0 as invalid.
BASE = {0x00: ('B', 0xFF), 0x01: ('b', 0x7F), 0x02: ('B', 0xFF), 0x83: ('h', 0x7FFF), 0x84: ('H', 0xFFFF),
        0x85: ('i', 0x7FFFFFFF), 0x86: ('I', 0xFFFFFFFF), 0x88: ('f', None), 0x89: ('d', None),
        0x0A: ('B', 0), 0x8B: ('H', 0), 0x8C: ('I', 0), 0x8E: ('q', 0x7FFFFFFFFFFFFFFF),
        0x8F: ('Q', 0xFFFFFFFFFFFFFFFF), 0x90: ('Q', 0)}

# global message number -> {field number: (name, scale, offset)}
WANTED = {
    0: {1: ('manufacturer', 1, 0), 2: ('product', 1, 0), 4: ('time_created', 1, 0)},
    # file_id field 3 (serial_number) is deliberately absent: it identifies one person's device (ADR 0043)
    18: {253: ('timestamp', 1, 0), 2: ('start_time', 1, 0), 5: ('sport', 1, 0), 6: ('sub_sport', 1, 0),
         7: ('total_elapsed_time', 1000, 0), 8: ('total_timer_time', 1000, 0), 9: ('total_distance', 100, 0),
         11: ('total_calories', 1, 0), 16: ('avg_heart_rate', 1, 0), 17: ('max_heart_rate', 1, 0),
         20: ('avg_power', 1, 0), 22: ('total_ascent', 1, 0), 34: ('normalized_power', 1, 0),
         35: ('training_stress_score', 10, 0), 36: ('intensity_factor', 1000, 0),
         192: ('workout_feel', 1, 0), 193: ('workout_rpe', 1, 0)},
    20: {253: ('timestamp', 1, 0), 3: ('heart_rate', 1, 0), 7: ('power', 1, 0), 5: ('distance', 100, 0),
         4: ('cadence', 1, 0), 53: ('fractional_cadence', 128, 0), 6: ('speed', 1000, 0), 73: ('enhanced_speed', 1000, 0),
         2: ('altitude', 5, 500), 78: ('enhanced_altitude', 5, 500), 13: ('temperature', 1, 0)},
    # record fields 0 and 1 (position_lat, position_long) are deliberately absent
    34: {253: ('timestamp', 1, 0), 5: ('local_timestamp', 1, 0)},
    23: {0: ('device_index', 1, 0), 1: ('device_type', 1, 0), 2: ('manufacturer', 1, 0), 4: ('product', 1, 0),
         25: ('source_type', 1, 0), 3: ('serial_number', 1, 0)},   # the serial only ever leaves as power_sensor's code
}
NAMES = {0: 'file_id', 18: 'session', 20: 'record', 23: 'device_info', 34: 'activity'}
SESSION, FIELD_DESCRIPTION, DEVELOPER_DATA_ID = 18, 206, 207
# developer fields read from a session: (application id, field name) -> name here. By the app's id, since another app's
# field of that name may be on another scale. Suunto: apizone.suunto.com/fit-description
SESSION_EXTRAS = {(b'SuuntoFitExport1', 'feeling'): 'suunto_feeling'}
# device_info: what sends power, as (radio, device_type); device types are numbered per radio
LINKS = {1: 'ant', 3: 'ble'}
TRAINER = ('ant', 17)   # fitness equipment
POWER_SENSORS = {('ant', 11), ('ble', 2), TRAINER}   # bike power over either


class FitError(ValueError):
    pass


# FIT date_time values below this are not dates but seconds since the device powered on ("system time", FIT SDK
# Profile: date_time). Some indoor apps write only these; read as dates they would land on 31 Dec 1989.
MIN_ABSOLUTE = 0x10000000


def is_absolute(v):
    return v is not None and v >= MIN_ABSOLUTE


def to_datetime(v):
    return FIT_EPOCH + timedelta(seconds=v)


def _crc_table():
    t = []
    for i in range(256):
        c = i
        for _ in range(8):
            c = (c >> 1) ^ 0xA001 if c & 1 else c >> 1
        t.append(c)
    return tuple(t)


CRC_TABLE = _crc_table()   # CRC-16/ARC (poly 0xA001 reflected), the FIT checksum, one table lookup per byte


_CRC_TABLE16 = None


def _crc_table16():
    """The CRC after two bytes, for every register value: the register is 16 bits, so two byte steps with the
    word XORed in first are one lookup (built once, on first use)."""
    global _CRC_TABLE16
    if _CRC_TABLE16 is None:
        t, out = CRC_TABLE, []
        for c in range(0x10000):
            c = (c >> 8) ^ t[c & 0xFF]
            out.append((c >> 8) ^ t[c & 0xFF])
        _CRC_TABLE16 = out
    return _CRC_TABLE16


def crc16(data, crc=0):
    """CRC-16/ARC of data, two bytes per step (little-endian words)."""
    t16, n = _crc_table16(), len(data) & ~1
    words = array('H')
    words.frombytes(bytes(data[:n]))
    if sys.byteorder == 'big':
        words.byteswap()
    for w in words:
        crc = t16[crc ^ w]
    if n < len(data):
        crc = (crc >> 8) ^ CRC_TABLE[(crc ^ data[n]) & 0xFF]
    return crc


def read(data):
    """bytes -> {"file_id": [...], "session": [...], "record": [...], "activity": [...], "problems": [...]};
    values scaled, invalid = absent. A truncated or corrupt file reads as far as it can and lists the problem."""
    out = {n: [] for n in NAMES.values()}
    out['problems'] = []
    pos = 0
    while pos + 12 <= len(data):
        hsize = data[pos]
        if hsize not in (12, 14) or data[pos + 8:pos + 12] != b'.FIT':
            if pos == 0:
                raise FitError('not a FIT file')
            break   # trailing bytes after a chained file
        size = struct.unpack_from('<I', data, pos + 4)[0]
        end = pos + hsize + size
        if size == 0 and len(data) > end + 2:
            # the device writes the length when it saves; one that died never did. Read what is there, less the empty
            # space it had set aside (a last message ending in zeros is still read whole)
            end = max(pos + hsize, len(data.rstrip(b'\0')))
            out['problems'].append('the recording was never closed (the device stopped before saving it)')
        elif end + 2 > len(data):
            out['problems'].append('file is truncated')
        elif crc16(data[pos:end]) != struct.unpack_from('<H', data, end)[0]:
            out['problems'].append('file checksum does not match (corrupt?)')
        try:
            _records(data, pos + hsize, min(end, len(data)), out)
        except (struct.error, IndexError, FitError) as e:
            if pos == 0 and not out['record'] and not out['session']:
                raise FitError(f'unreadable: {e}')
            out['problems'].append(f'stopped reading early: {e}')
        pos = end + 2
    return out


def power_sensor(infos):
    """What sent a file's power, from its device_info messages: {"link": "ant" | "ble", "manufacturer"?, "product"?, "id"?},
    or None when the file names no such sensor. A sensor often gives its make only after a while, and over Bluetooth
    never. A bike computer looking for its meter can briefly log another sensor's number (a speed sensor's) as one, so a
    number that is another kind of sensor's in the file is passed over, and the meter listed most often is the one.
    id: 4 characters of a hash of its serial number, the same over either radio: enough to know one of your meters from
    another, while thousands of serial numbers share it, so it can't be turned back into one (ADR 0059)."""
    kind = lambda m: (LINKS.get(m.get('source_type')), m.get('device_type'))
    number = lambda m: m.get('serial_number')
    others = {number(m) for m in infos if m.get('manufacturer') is not None and kind(m) not in POWER_SENSORS}
    listed = [m for m in infos if kind(m) in POWER_SENSORS and not (number(m) and number(m) in others)]
    listed = [m for m in listed if kind(m) != TRAINER] or listed   # a trainer only where there is no power meter
    if not listed:
        return None
    by: dict = {}   # serial number (None: not given) -> its messages
    for m in listed:
        by.setdefault(number(m), []).append(m)
    mine = max(by.items(), key=lambda x: (x[0] is not None, len(x[1]), any(m.get('manufacturer') is not None for m in x[1])))[1]
    named = next((m for m in mine if m.get('manufacturer') is not None), None)
    if named is None and number(mine[0]) is None:
        named = next((m for m in listed if m.get('manufacturer') is not None), None)
    links = [kind(m)[0] for m in mine]
    out = dict(link=max(LINKS.values(), key=links.count), **{k: named[k] for k in ('manufacturer', 'product') if named and named.get(k) is not None})
    if number(mine[0]):
        out['id'] = hashlib.sha256(b'power meter %d' % number(mine[0])).hexdigest()[:4]
    return out


def _compile(endian, gnum, fields, dev, extras):
    """A definition message -> (gnum, Struct, extractors, size). One unpack per data message instead of one per
    field. Fields the toolkit doesn't read are skipped as padding. Extractors, in unpacked-value order:
    (kind, name, scale, offset, invalid, byte offset, struct code); kind "ts" is field 253 (timestamp, uint32),
    kept as the base for compressed timestamps whatever the message. extras: _Extras.fields."""
    want = WANTED.get(gnum) or {}
    fmt, ext, at = endian, [], 0
    for num, size, base in fields:
        code, invalid = BASE.get(base, (None, None))
        if num == 253 and size == 4:
            fmt += 'I'
            ext.append(('ts', 'timestamp' if 253 in want else None, 1, 0, 0xFFFFFFFF, at, endian + 'I'))
        elif num in want and code and struct.calcsize(code) == size:
            fmt += code
            name, scale, offset = want[num]
            ext.append(('val', name, scale, offset, invalid, at, endian + code))
        else:
            fmt += f'{size}x'
        at += size
    for num, size, index in dev:
        name, base = extras.get((index, num), (None, None)) if gnum == SESSION else (None, None)
        code, invalid = BASE.get(base, (None, None))
        if name and code and struct.calcsize(code) == size:
            fmt += code
            ext.append(('val', name, 1, 0, invalid, at, endian + code))
        else:
            fmt += f'{size}x'
        at += size
    st = struct.Struct(fmt)
    return gnum, st, tuple(ext), st.size


def _unpack_partial(data, pos, ext):
    """The last message of a truncated file: read the fields that are present, as long as every field the toolkit
    reads is among them (the bytes cut off are fields it skips anyway). Otherwise raise, as a full read would."""
    vals = []
    for e in ext:
        if pos + e[5] + struct.calcsize(e[6]) > len(data):
            raise struct.error('message cut short by the end of the file')
        vals.append(struct.unpack_from(e[6], data, pos + e[5])[0])
    return vals


class _Extras:
    """The developer fields of one file that are in SESSION_EXTRAS, learned from the messages that describe them."""

    def __init__(self):
        self.apps, self.fields, self.layouts = {}, {}, {}   # fields: (developer data index, field number) -> (name, base type)

    def define(self, local, gnum, fields):
        self.layouts.pop(local, None)
        if gnum in (FIELD_DESCRIPTION, DEVELOPER_DATA_ID):
            self.layouts[local] = (gnum, fields)

    def learn(self, data, pos, local):
        if local not in self.layouts:
            return
        gnum, fields = self.layouts[local]
        v = {}
        for num, size, _ in fields:
            v[num] = data[pos:pos + size]
            pos += size
        if gnum == DEVELOPER_DATA_ID:
            self.apps[v.get(3)] = v.get(1)
            return
        name = v.get(3, b'').split(b'\0', 1)[0].decode('utf-8', 'replace').lower()
        known = SESSION_EXTRAS.get((self.apps.get(v.get(0)), name))
        if known and v.get(1) and v.get(2):
            self.fields[v[0][0], v[1][0]] = (known, v[2][0])


def _records(data, pos, end, out):
    defs, last_ts, extras = {}, None, _Extras()
    while pos < end:
        h = data[pos]; pos += 1
        if h & 0x80:   # compressed-timestamp data message
            # offset is 5 bits, relative to the last full timestamp
            local, offset = (h >> 5) & 0x03, h & 0x1F
            if last_ts is None:
                raise FitError('compressed timestamp before any full timestamp')
            ts = (last_ts & ~0x1F) + offset
            if offset < (last_ts & 0x1F):
                ts += 0x20
            last_ts = ts
            pos, msg, _ = _data(data, pos, defs.get(local), out)
            if msg is not None:
                msg.setdefault('timestamp', ts)
            continue
        local = h & 0x0F
        if h & 0x40:   # definition message
            arch = data[pos + 1]
            endian = '>' if arch == 1 else '<'
            gnum = struct.unpack_from(endian + 'H', data, pos + 2)[0]
            n = data[pos + 4]; pos += 5
            fields = [tuple(data[pos + 3 * i:pos + 3 * i + 3]) for i in range(n)]
            if len(fields[-1:]) and len(fields[-1]) < 3:
                raise FitError('definition message cut short')
            pos += 3 * n
            dev = []
            if h & 0x20:   # developer fields
                nd = data[pos]; pos += 1
                dev = [(data[pos + 3 * i], data[pos + 3 * i + 1], data[pos + 3 * i + 2]) for i in range(nd)]
                pos += 3 * nd
            defs[local] = _compile(endian, gnum, fields, dev, extras.fields)
            extras.define(local, gnum, fields)
        else:
            if local not in defs:
                raise FitError(f'data message for undefined local type {local}')
            extras.learn(data, pos, local)
            pos, _, ts = _data(data, pos, defs[local], out)
            if ts is not None:   # any message's timestamp (field 253) is the base for compressed timestamps
                last_ts = ts


def _data(data, pos, d, out):
    if d is None:
        raise FitError('compressed-timestamp message for an undefined local type')
    gnum, st, ext, size = d
    try:
        vals = st.unpack_from(data, pos)
    except struct.error:
        vals = _unpack_partial(data, pos, ext)
    name_of = NAMES.get(gnum) if gnum in WANTED else None
    msg = {} if name_of else None
    ts = None
    for (kind, name, scale, offset, invalid, _, _), v in zip(ext, vals):
        if kind == 'ts':
            if v != 0xFFFFFFFF:
                ts = v
                if name and msg is not None:
                    msg['timestamp'] = v
        elif v != invalid and not (isinstance(v, float) and math.isnan(v)):
            msg[name] = v / scale - offset if scale != 1 or offset else v
    if msg is not None:
        out[name_of].append(msg)
    return pos + size, msg, ts


# FIT sport / sub_sport enums -> canonical sport (unlisted -> unknown, with the numbers kept in sport_raw)
SUB_SPORT = {(2, 6): 'indoor_ride', (2, 58): 'virtual_ride', (2, 8): 'mtb_ride', (2, 46): 'gravel_ride',
             (2, 28): 'ebike_ride', (2, 47): 'ebike_ride', (1, 45): 'treadmill_run', (1, 1): 'treadmill_run', (1, 3): 'trail_run', (1, 4): 'track_run',
             (1, 58): 'virtual_run', (5, 17): 'swim', (5, 18): 'open_water_swim', (10, 20): 'strength',
             (10, 43): 'yoga', (10, 44): 'pilates', (4, 15): 'elliptical', (4, 14): 'row',
             (2, 5): 'indoor_ride', (2, 88): 'indoor_ride', (4, 5): 'indoor_ride', (4, 6): 'indoor_ride',   # spin, hand
             (2, 9): 'mtb_ride', (2, 29): 'mtb_ride', (2, 123): 'mtb_ride', (2, 11): 'gravel_ride', (2, 127): 'ebike_ride',
             (4, 1): 'treadmill_run', (1, 59): 'trail_run', (4, 27): 'walk', (4, 16): 'elliptical', (4, 25): 'nordic_ski',
             (4, 44): 'pilates', (10, 19): 'yoga', (10, 62): 'breathwork', (10, 70): 'strength'}
SPORT = {1: 'run', 2: 'ride', 5: 'swim', 11: 'walk', 12: 'nordic_ski', 13: 'alpine_ski', 14: 'alpine_ski',
         15: 'row', 17: 'hike', 21: 'ebike_ride', 27: 'horse_riding', 31: 'climb', 8: 'racket', 3: 'other', 0: 'other',
         16: 'hike', 35: 'snowshoe', 48: 'elliptical', 62: 'strength', 64: 'racket', 65: 'walk', 66: 'run',
         67: 'breathwork', 86: 'yoga'}


def sport(sp, sub):
    return SUB_SPORT.get((sp, sub)) or SPORT.get(sp, 'unknown')
