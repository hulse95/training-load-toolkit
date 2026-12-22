"""What every edit is made of: a new FitFile in which some messages have new values. A message is re-packed in its
own layout, so everything an edit doesn't touch stays byte for byte; a field a layout lacks is added to that layout
(and to every message that uses it) first. The FitFile given is never changed. Values here are raw, as stored:
to_raw() turns a value in its units (100 m, 1.5 s) into one."""
import struct
from dataclasses import dataclass, field as dfield, replace

from trainingload.fittools import profile as P
from trainingload.fittools.model import Definition, FitFile, Message


@dataclass
class Edited:
    """An edit's result: the new file, what changed (sentences) and what the athlete should know (warnings)."""
    file: FitFile
    changes: list = dfield(default_factory=list)
    warnings: list = dfield(default_factory=list)


def to_raw(msg, num, value):
    """A value in its units -> the number stored, by the profile's scale and offset (None stays None)."""
    if value is None:
        return None
    _, scale, offset, _ = P.field(msg, num)
    return int(round((value + offset) * scale))


def pack(definition, raw, dev=b''):
    """{field number: raw value} -> a payload in definition's layout; a field not given, or None, is invalid."""
    out = b''
    for num, size, base in definition.fields:
        out += _pack_field(raw.get(num), size, base, definition.endian)
    return out + dev


def offsets(d):
    """{field number: (start, size, base type)} within a payload of layout d."""
    out, at = {}, 0
    for num, size, base in d.fields:
        out[num] = (at, size, base)
        at += size
    return out


def _pack_field(v, size, base, endian):
    _, width, code, invalid = P.BASE_TYPES.get(base, ('', 1, None, None))
    if base == P.STRING:
        return (v.encode('utf-8') if isinstance(v, str) else b'')[:size - 1].ljust(size, b'\0')
    if code is None or size % width:
        return v[:size].ljust(size, b'\xff') if isinstance(v, bytes) else b'\xff' * size
    n = size // width
    vals = list(v) if isinstance(v, (tuple, list)) else [v] * n if v is None else [v]
    vals = (vals + [None] * n)[:n]
    if code in ('f', 'd'):
        return b''.join(b'\xff' * width if x is None else struct.pack(endian + code, x) for x in vals)
    return struct.pack(f'{endian}{n}{code}', *(invalid if x is None else _clamp(x, code) for x in vals))


def _clamp(x, code):
    """A number into what its type holds (a value one past would wrap round into nonsense)."""
    bits = struct.calcsize(code) * 8
    lo, hi = (-(1 << (bits - 1)), (1 << (bits - 1)) - 2) if code.islower() else (0, (1 << bits) - 2)
    return max(lo, min(hi, int(x)))


def with_values(m, values):
    """A copy of message m with {field number: raw value} set; only those fields' bytes change, and fields its
    layout lacks are ignored (see widen)."""
    payload, where = bytearray(m.payload), offsets(m.definition)
    for num, v in values.items():
        if num in where:
            at, size, base = where[num]
            payload[at:at + size] = _pack_field(v, size, base, m.definition.endian)
    ts = values[P.TIMESTAMP] if P.TIMESTAMP in values and P.TIMESTAMP in where else m.timestamp
    return replace(m, payload=bytes(payload), timestamp=ts)


def copy(f):
    return FitFile(segments=[replace(s, items=list(s.items)) for s in f.segments], trailer=f.trailer,
                   problems=list(f.problems))


def update(f, fn):
    """A new file with each data message m replaced by fn(m) (return m itself to keep it)."""
    out = copy(f)
    for s in out.segments:
        s.items = [fn(i) if isinstance(i, Message) else i for i in s.items]
    return out


def set_fields(f, num, values, where=lambda m: True):
    """Set {field number: raw value} in every message num (for which where(m)), adding any field its layout lacks.
    -> (new file, how many messages changed)."""
    f = widen(f, num, [spec(num, k) for k in values])
    n = 0

    def one(m):
        nonlocal n
        if m.num != num or not where(m):
            return m
        new = with_values(m, values)
        n += new.payload != m.payload
        return new
    return update(f, one), n


def spec(msg, num):
    """(field number, size, base type) for a field to add: the type the profile gives it, as devices write it."""
    return (num,) + ADDED.get((msg, num), (4, 0x86))


# the size and type of the fields an edit may add to a layout that lacks them
ADDED = {(P.FILE_ID, 1): (2, 0x84), (P.FILE_ID, 2): (2, 0x84), (P.FILE_ID, 3): (4, 0x8C),
         (P.DEVICE_INFO, 2): (2, 0x84), (P.DEVICE_INFO, 4): (2, 0x84), (P.DEVICE_INFO, 3): (4, 0x8C),
         (P.SESSION, 5): (1, 0x00), (P.SESSION, 6): (1, 0x00), (P.LAP, 25): (1, 0x00), (P.LAP, 39): (1, 0x00),
         (P.SPORT_MESSAGE, 0): (1, 0x00), (P.SPORT_MESSAGE, 1): (1, 0x00), (P.RECORD, 2): (2, 0x84),
         (P.SESSION, 22): (2, 0x84), (P.SESSION, 23): (2, 0x84), (P.LAP, 21): (2, 0x84), (P.LAP, 22): (2, 0x84),
         (P.ACTIVITY, 5): (4, 0x86)}


def widen(f, num, specs):
    """Every layout of message num gains the fields in specs it lacks (after its own fields, before developer
    fields), and every message in such a layout gains them as invalid. Layouts that have them all are kept as they are."""
    specs = list(specs)
    new_defs = {}

    def grown(d):
        have = {x[0] for x in d.fields}
        extra = tuple(tuple(s) for s in specs if s[0] not in have)
        if d.global_num != num or not extra:
            return d
        if d not in new_defs:
            new_defs[d] = replace(d, fields=d.fields + extra)
        return new_defs[d]

    out = copy(f)
    for s in out.segments:
        items = []
        for i in s.items:
            if isinstance(i, Definition):
                items.append(grown(i))
            elif grown(i.definition) is not i.definition:
                d, at = grown(i.definition), sum(x[1] for x in i.definition.fields)
                added = b''.join(_pack_field(None, size, base, d.endian) for _, size, base in d.fields[len(i.definition.fields):])
                items.append(replace(i, definition=d, payload=i.payload[:at] + added + i.payload[at:]))
            else:
                items.append(i)
        s.items = items
    return out


def has_developer_fields(f):
    """Whether any message carries developer (Connect IQ) data."""
    return any(isinstance(i, Definition) and i.dev_fields for s in f.segments for i in s.items)


def drop_developer_fields(f):
    """Every layout loses its developer fields, every message their bytes, and the developer data id and field
    description messages go. -> (new file, how many messages lost developer data)."""
    new_defs: dict[Definition, Definition] = {}
    n = 0
    out = copy(f)
    for s in out.segments:
        items = []
        for i in s.items:
            if isinstance(i, Definition):
                if i.global_num in (P.FIELD_DESCRIPTION, P.DEVELOPER_DATA_ID):
                    continue
                if i.dev_fields:
                    i = new_defs.setdefault(i, replace(i, header=i.header & ~0x20, dev_fields=()))
            elif i.num in (P.FIELD_DESCRIPTION, P.DEVELOPER_DATA_ID):
                continue
            elif i.definition.dev_fields:
                d = new_defs.setdefault(i.definition, replace(i.definition, header=i.definition.header & ~0x20,
                                                               dev_fields=()))
                i = replace(i, definition=d, payload=i.payload[:d.size])
                n += 1
            items.append(i)
        s.items = items
    return out, n
