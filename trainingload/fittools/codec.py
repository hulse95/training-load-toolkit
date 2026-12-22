"""FIT bytes <-> FitFile, losing nothing: encode(decode(b)) == b for a sound file. A damaged one is read as far as
it is whole, with what is wrong in FitFile.problems, and encode then writes a sound file of what was read: the
right sizes and checksums. Layout: header (12 or 14 bytes) -> records -> 2-byte CRC, possibly chained.
Reference: Garmin, "FIT Protocol" (developer.garmin.com/fit)."""
import struct

from trainingload.fittools import profile
from trainingload.fittools.model import Definition, FitFile, Message, Segment
from trainingload.platform.fit import FitError, crc16

MAGIC = b'.FIT'


def is_fit(data):
    return len(data) >= 12 and data[0] in (12, 14) and data[8:12] == MAGIC


def decode(data):
    """bytes -> FitFile. Raises FitError if it isn't a FIT file at all."""
    if not is_fit(data):
        raise FitError('not a FIT file')
    f, pos = FitFile(), 0
    while pos < len(data):
        if not is_fit(data[pos:pos + 12]) or pos + data[pos] > len(data):   # a header cut short is not a file
            f.trailer = bytes(data[pos:])
            f.problems.append(('trailing_bytes', f'{len(data) - pos} bytes after the end of the file that are not FIT'))
            break
        seg, pos = _segment(data, pos, f.problems)
        f.segments.append(seg)
    return f


def _segment(data, pos, problems):
    """One chained file from pos -> (Segment, where the next one starts)."""
    hsize, protocol, version, size = struct.unpack_from('<BBHI', data, pos)
    seg = Segment(header_size=hsize, protocol=protocol, profile_version=version)
    if hsize == 14:
        seg.header_crc = struct.unpack_from('<H', data, pos + 12)[0]
        if seg.header_crc and crc16(data[pos:pos + 12]) != seg.header_crc:
            problems.append(('header_crc', 'the header checksum does not match'))
    start = pos + hsize
    end = start + size
    if size == 0 and len(data) > start + 2:
        # never closed: the device writes the size when it saves. Read up to the last non-zero byte (the space it set
        # aside is zeros); a last message that itself ends in zeros is still read whole from the bytes after it
        stop, nxt = max(start, len(data.rstrip(b'\0'))), len(data)
        problems.append(('never_closed', 'the recording was never closed (the device stopped before saving it)'))
    elif end + 2 > len(data):
        stop, nxt = min(end, len(data)), len(data)
        problems.append(('truncated', f'the file is cut short: {end + 2 - len(data)} bytes are missing'))
    else:
        stop, nxt = end, end + 2
        if crc16(data[pos:end]) != struct.unpack_from('<H', data, end)[0]:
            problems.append(('crc', 'the file checksum does not match (corrupt?)'))
    seg.items = _items(data, start, stop, problems)
    return seg, nxt


def _items(data, pos, stop, problems):
    """The definitions and messages from pos while one starts before stop; the bytes of the last one may run past
    stop, up to the end of data (an unclosed file whose last message ends in zeros)."""
    items: list = []
    defs: dict[int, Definition] = {}
    ts_at: dict[Definition, int | None] = {}
    last_ts = None
    while pos < stop:
        h = data[pos]
        try:
            if h & 0x80:
                item, last_ts = _compressed(data, pos, h, defs, last_ts)
            elif h & 0x40:
                item = _definition(data, pos, h)
                defs[item.local] = item
            else:
                item = _data(data, pos, h, defs, ts_at)
                last_ts = item.timestamp if item.timestamp is not None else last_ts
        except _Stop as e:
            problems.append((e.code, f'{e} (at byte {pos}); read up to there'))
            break
        items.append(item)
        pos += 1 + (_definition_size(item) if isinstance(item, Definition) else len(item.payload))
    return items


class _Stop(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def _take(data, pos, n, what):
    if pos + n > len(data):
        raise _Stop('partial_message', f'the last {what} is cut short')
    return bytes(data[pos:pos + n])


def _definition(data, pos, h):
    fixed = _take(data, pos + 1, 5, 'definition')
    reserved, arch, n = fixed[0], fixed[1], fixed[4]
    if arch not in (0, 1):
        raise _Stop('bad_definition', f'a definition gives an unknown byte order ({arch})')
    gnum = struct.unpack('>H' if arch == 1 else '<H', fixed[2:4])[0]
    raw = _take(data, pos + 6, 3 * n, 'definition')
    fields = tuple(tuple(raw[i:i + 3]) for i in range(0, len(raw), 3))
    dev: tuple = ()
    if h & 0x20:
        nd = _take(data, pos + 6 + 3 * n, 1, 'definition')[0]
        raw = _take(data, pos + 7 + 3 * n, 3 * nd, 'definition')
        dev = tuple(tuple(raw[i:i + 3]) for i in range(0, len(raw), 3))
    return Definition(header=h, arch=arch, global_num=gnum, fields=fields, dev_fields=dev, reserved=reserved)


def _definition_size(d):
    return 5 + 3 * len(d.fields) + (1 + 3 * len(d.dev_fields) if d.header & 0x20 else 0)


def _data(data, pos, h, defs, ts_at):
    d = defs.get(h & 0x0F)
    if d is None:
        raise _Stop('undefined_local', f'a message uses local type {h & 0x0F}, which nothing has defined')
    payload = _take(data, pos + 1, d.size, f'{d.name} message')
    at = ts_at.get(d, -1)
    if at == -1:
        at = ts_at[d] = _timestamp_offset(d)
    ts = None
    if at is not None:
        ts = struct.unpack_from(d.endian + 'I', payload, at)[0]
        ts = None if ts == 0xFFFFFFFF else ts
    return Message(header=h, definition=d, payload=payload, timestamp=ts)


def _timestamp_offset(d):
    at = 0
    for num, size, _ in d.fields:
        if num == profile.TIMESTAMP and size == 4:
            return at
        at += size
    return None


def _compressed(data, pos, h, defs, last_ts):
    """A compressed-timestamp message: a 5-bit offset from the last full timestamp, rolling over every 32 s."""
    local, offset = (h >> 5) & 0x03, h & 0x1F
    d = defs.get(local)
    if d is None:
        raise _Stop('undefined_local', f'a message uses local type {local}, which nothing has defined')
    if last_ts is None:
        raise _Stop('bad_timestamp', 'a compressed timestamp comes before any full timestamp')
    ts = (last_ts & ~0x1F) + offset
    if offset < (last_ts & 0x1F):
        ts += 0x20
    payload = _take(data, pos + 1, d.size, f'{d.name} message')
    return Message(header=h, definition=d, payload=payload, timestamp=ts), ts


def encode(f):
    """FitFile -> bytes: each segment with its size, header checksum (left at 0 if it was) and file checksum."""
    return b''.join(_encode_segment(s) for s in f.segments) + f.trailer


def _encode_segment(s):
    body = b''.join(_item_bytes(i) for i in s.items)
    head = struct.pack('<BBHI4s', s.header_size, s.protocol, s.profile_version, len(body), MAGIC)
    if s.header_size == 14:
        head += struct.pack('<H', 0 if s.header_crc == 0 else crc16(head))
    whole = head + body
    return whole + struct.pack('<H', crc16(whole))


def _item_bytes(i):
    if isinstance(i, Message):
        return bytes([i.header]) + i.payload
    out = struct.pack('<BBB', i.header, i.reserved, i.arch) + struct.pack(i.endian + 'H', i.global_num)
    out += bytes([len(i.fields)]) + b''.join(bytes(x) for x in i.fields)
    if i.header & 0x20:
        out += bytes([len(i.dev_fields)]) + b''.join(bytes(x) for x in i.dev_fields)
    return out
