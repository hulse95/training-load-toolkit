"""A FIT file as the tools hold it: segments (a file can be several chained together), each a list of definition
and data messages in file order. A data message keeps its own bytes, so whatever the tools don't change (unknown
messages, developer fields, position, compressed timestamps) is written back exactly as it was read."""
import functools, math, struct
from dataclasses import dataclass, field as dfield

from trainingload.domain import schema
from trainingload.fittools import profile


@dataclass(frozen=True)
class Definition:
    """The layout of one local message type: [(field number, size, base type)] and developer fields
    [(field number, size, developer data index)]."""
    header: int   # the record header byte, as read (0x40 | local, plus 0x20 when it has developer fields)
    arch: int     # 0 little-endian, 1 big-endian
    global_num: int
    fields: tuple
    dev_fields: tuple = ()
    reserved: int = 0

    @property
    def local(self):
        return self.header & 0x0F

    @property
    def endian(self):
        return '>' if self.arch == 1 else '<'

    @property
    def size(self):
        """Bytes in each data message of this layout."""
        return sum(f[1] for f in self.fields) + sum(f[1] for f in self.dev_fields)

    @property
    def name(self):
        return profile.message_name(self.global_num)


@dataclass
class Message:
    """A data message: its record header byte, its layout and its bytes (without the header). timestamp is
    field 253, or for a compressed-timestamp message the time it stands for; None when it has neither."""
    header: int
    definition: Definition
    payload: bytes
    timestamp: int | None = None

    @property
    def num(self):
        return self.definition.global_num

    @property
    def name(self):
        return self.definition.name

    @property
    def compressed(self):
        return bool(self.header & 0x80)

    def raw(self):
        """{field number: value as stored}: a number, a tuple for an array, a str or bytes; None when invalid."""
        st, steps = _layout(self.definition)
        vals, out, i = st.unpack_from(self.payload), {}, 0
        for kind, num, n, invalid in steps:
            if kind in ('num', 'float'):
                v = vals[i:i + n]
                i += n
                v = tuple(None if x == invalid or kind == 'float' and math.isnan(x) else x for x in v)
                out[num] = v[0] if n == 1 else v if any(x is not None for x in v) else None
            else:
                out[num] = _text(vals[i]) if kind == 'str' else _bytes(vals[i])
                i += 1
        return out

    def dev(self):
        """[(developer data index, field number, bytes)] of its developer fields, as stored."""
        d = self.definition
        out, at = [], sum(f[1] for f in d.fields)
        for num, size, index in d.dev_fields:
            out.append((index, num, self.payload[at:at + size]))
            at += size
        return out

    def values(self):
        """{field name: value in its units} for the fields with a value, scaled by the profile."""
        out = {}
        for num, v in self.raw().items():
            if v is None:
                continue
            name, scale, offset, _ = profile.field(self.num, num)
            out[name] = v / scale - offset if (scale != 1 or offset) and isinstance(v, (int, float)) else v
        if self.compressed and self.timestamp is not None:
            out.setdefault('timestamp', self.timestamp)
        return out

    def get(self, name, default=None):
        return self.values().get(name, default)


@dataclass
class Segment:
    """One FIT file of a chain: its header as read and its definitions and messages in order."""
    header_size: int = 14
    protocol: int = 0x20
    profile_version: int = 2100
    header_crc: int | None = None   # as stored; 0 means the writer left it out, which the protocol allows
    items: list = dfield(default_factory=list)


@dataclass
class FitFile:
    segments: list = dfield(default_factory=list)
    trailer: bytes = b''   # bytes after the last segment that are not a FIT file
    problems: list = dfield(default_factory=list)   # [(code, message)] found while reading

    def messages(self, num=None):
        for s in self.segments:
            for m in s.items:
                if isinstance(m, Message) and (num is None or m.num == num):
                    yield m

    def first(self, num):
        return next(self.messages(num), None)


@functools.lru_cache(maxsize=4096)
def _layout(d):
    """One struct for a definition's fields (developer fields skipped) and how to read each value from it:
    [(kind, field number, count, invalid)]. Compiled once per layout, as ingest's reader does."""
    fmt = d.endian
    steps: list[tuple[str, int, int, int | None]] = []
    for num, size, base in d.fields:
        kind = profile.BASE_TYPES.get(base)
        if base == profile.STRING:
            fmt += f'{size}s'
            steps.append(('str', num, 1, None))
        elif kind is None or kind[2] is None or size % kind[1]:
            fmt += f'{size}s'   # byte arrays, or a size the base type doesn't divide
            steps.append(('bytes', num, 1, None))
        else:
            fmt += f'{size // kind[1]}{kind[2]}'   # a float is invalid when all its bits are set: NaN
            steps.append(('float' if kind[2] in 'fd' else 'num', num, size // kind[1], kind[3]))
    dev = sum(f[1] for f in d.dev_fields)
    return struct.Struct(fmt + (f'{dev}x' if dev else '')), tuple(steps)


def _text(b):
    return schema.clean_text(b.split(b'\0', 1)[0].decode('utf-8', 'replace')) or None   # to show: written back from its bytes


def _bytes(b):
    return b if any(x != 0xFF for x in b) else None
