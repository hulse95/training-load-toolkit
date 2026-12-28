"""Builders for test inputs: canonical activities and bundles, a config, a temporary toolkit root, FIT bytes."""
import json, os, shutil, struct, tempfile, unittest
from datetime import date, datetime, timedelta, timezone
from unittest import mock

from trainingload.domain import schema
from trainingload.platform.paths import Paths
from trainingload.platform import clock, fit

CONFIG = {
    'baseline_window': {'name': 'Base', 'start': '2026-01-05', 'end': '2026-02-01'},
    'goal': {'name': 'Goal', 'ctl': 80},
    'thresholds': {'lthr': 170, 'resting_hr': 45, 'ftp_override_w': None},
    'power_curve_windows': [{'name': 'All-time', 'start': '2000-01-01', 'end': None}, {'name': 'Last 28 days', 'days': 28}],
    'events': [], 'markers': [],
}


def hold_today(day):
    """Keep the toolkit's clock on `day`, the date a test module read as it was loaded, until the module is done: a run that passes
    midnight would otherwise see two days. Call it from setUpModule."""
    now, utc_now = clock.now, clock.utc_now

    class Held(date):
        @classmethod
        def today(cls):
            return day
    late = lambda: timedelta(days=(now().date() - day).days)
    for name, value in (('date', Held), ('now', lambda: now() - late()), ('utc_now', lambda: utc_now() - late())):
        patch = mock.patch.object(clock, name, value)
        patch.start()
        unittest.addModuleCleanup(patch.stop)


def activity(uid='garmin:1', start='2026-01-05 07:00:00', sport='ride', hours=1.0, **kw):
    src, sid = uid.split(':', 1)
    a = dict(uid=uid, source=src, source_id=sid, start_local=start, sport=sport, duration_s=hours * 3600)
    a.update(kw)
    return a


def bundle(acts, source='garmin', **kw):
    b = dict(schema=schema.CANONICAL_SCHEMA, meta=dict(source=source, pulled_at='2026-02-01T08:00:00', mode='incremental'),
             activities=acts)
    b.update(kw)
    return b


def has_mode(path, mode):
    """Whether a file has exactly this mode. Windows has none: there the folder's access list says who can open it (test_windows.py)."""
    return os.name == 'nt' or os.stat(path).st_mode & 0o777 == mode


def remove(folder):
    """shutil.rmtree for a data folder: stored extracts are read-only, which Windows won't delete."""
    for dirpath, _dirs, names in os.walk(folder):
        for n in names:
            os.chmod(os.path.join(dirpath, n), 0o600)
    shutil.rmtree(folder)


class TempRoot:
    """A throwaway toolkit root with config.json; use as a context manager. .paths is its Paths."""

    def __init__(self, cfg=CONFIG):
        self.cfg = cfg

    def __enter__(self):
        self.dir = tempfile.mkdtemp(prefix='trainingload-test-')
        with open(os.path.join(self.dir, 'config.json'), 'w', encoding='utf-8') as f:
            json.dump(self.cfg, f)
        self.paths = Paths(self.dir)
        return self

    def write(self, name, obj):
        p = os.path.join(self.dir, name)
        with open(p, 'w', encoding='utf-8') as f:
            json.dump(obj, f)
        return p

    def __exit__(self, *exc):
        remove(self.dir)


# ---------------------------------------------------------------- a minimal FIT encoder (enough for the reader's tests)
def _fit_ts(dt):
    return int((dt - fit.FIT_EPOCH).total_seconds())


def fit_file(start, watts, hr, sport=2, sub_sport=0, local_offset_s=3600, cut_last=0, device=None, sensors=()):
    """FIT bytes: one session, 1 Hz records with power and heart rate, an activity message with local time.
    The activity message ends with a field the reader skips (num_sessions). cut_last > 0 truncates that many bytes
    off the end, as a file whose download stopped short."""
    recs = b''

    def define(local, glob, fields):   # fields: [(number, size, base type)]
        return struct.pack('<BBBHB', 0x40 | local, 0, 0, glob, len(fields)) + b''.join(struct.pack('BBB', *f) for f in fields)
    t0 = _fit_ts(start)
    n = len(watts)
    if device:   # (manufacturer, product), with a serial number the reader must skip
        recs += define(3, 0, [(3, 4, 0x8C), (1, 2, 0x84), (2, 2, 0x84)]) + struct.pack('<BIHH', 3, 123456789, *device)
    for link, kind, maker, product, *serial in sensors:   # device_info: source_type, device_type, make, product (None: not given)
        recs += define(3, 23, [(3, 4, 0x8C), (25, 1, 0x00), (1, 1, 0x02), (2, 2, 0x84), (4, 2, 0x84)])
        recs += struct.pack('<BIBBHH', 3, *(serial or [123456789]), link, kind, *(0xFFFF if x is None else x for x in (maker, product)))
    recs += define(0, 18, [(253, 4, 0x86), (2, 4, 0x86), (5, 1, 0x00), (6, 1, 0x00), (7, 4, 0x86), (8, 4, 0x86)])
    recs += struct.pack('<BIIBBII', 0, t0 + n, t0, sport, sub_sport, n * 1000, n * 1000)
    recs += define(1, 20, [(253, 4, 0x86), (3, 1, 0x02), (7, 2, 0x84)])
    for i, (w, h) in enumerate(zip(watts, hr)):
        recs += struct.pack('<BIBH', 1, t0 + i, h, w)
    recs += define(2, 34, [(253, 4, 0x86), (5, 4, 0x86), (1, 2, 0x84)])
    recs += struct.pack('<BIIH', 2, t0 + n, t0 + n + local_offset_s, 1)
    head = struct.pack('<BBHI4s', 14, 0x10, 2100, len(recs), b'.FIT')
    head += struct.pack('<H', fit.crc16(head))
    body = head + recs
    whole = body + struct.pack('<H', fit.crc16(body))
    return whole[:-cut_last] if cut_last else whole


FIT_CODES = {0x00: 'B', 0x01: 'b', 0x02: 'B', 0x83: 'h', 0x84: 'H', 0x85: 'i', 0x86: 'I', 0x88: 'f', 0x89: 'd',
             0x0A: 'B', 0x8B: 'H', 0x8C: 'I', 0x8E: 'q', 0x8F: 'Q', 0x90: 'Q'}


class FitBuilder:
    """Any FIT file, message by message, for the FIT tools' tests (synthetic values only, never a real track).
    define() a local type, then data() or compressed() messages in it; a string or byte field takes bytes, and
    developer fields follow the fields as bytes."""

    def __init__(self):
        self.segments, self.body, self.defs = [], b'', {}

    def define(self, local, gnum, fields, dev=(), arch=0):
        e = '>' if arch else '<'
        h = 0x40 | (0x20 if dev else 0) | local
        self.body += struct.pack('<BBB', h, 0, arch) + struct.pack(e + 'H', gnum) + bytes([len(fields)])
        self.body += b''.join(bytes(f) for f in fields)
        if dev:
            self.body += bytes([len(dev)]) + b''.join(bytes(f) for f in dev)
        self.defs[local] = (e, fields, dev)
        return self

    def _payload(self, local, values):
        e, fields, dev = self.defs[local]
        out = b''
        for (_, size, base), v in zip(fields, values):
            code = FIT_CODES.get(base)
            if code is None or isinstance(v, bytes):
                out += v.ljust(size, b'\0')[:size]
            else:
                n = size // struct.calcsize(code)
                out += struct.pack(f'{e}{n}{code}', *(v if isinstance(v, (tuple, list)) else (v,)))
        return out + b''.join(values[len(fields):])

    def data(self, local, *values):
        self.body += bytes([local]) + self._payload(local, values)
        return self

    def compressed(self, local, offset, *values):
        """A compressed-timestamp message: local type 0-3, offset 0-31 seconds (from the last full timestamp)."""
        self.body += bytes([0x80 | (local << 5) | offset]) + self._payload(local, values)
        return self

    def chain(self, **header):
        """End this file and start another chained after it."""
        self.segments.append((self.body, header))
        self.body, self.defs = b'', {}
        return self

    def build(self, header_size=14, header_crc=True, size=None):
        out = b''
        for body, header in self.segments + [(self.body, {})]:
            hs, crc = header.get('header_size', header_size), header.get('header_crc', header_crc)
            head = struct.pack('<BBHI4s', hs, 0x20, 2132, len(body) if size is None else size, b'.FIT')
            if hs == 14:
                head += struct.pack('<H', fit.crc16(head) if crc else 0)
            whole = head + body
            out += whole + struct.pack('<H', fit.crc16(whole))
        return out


FAKE_SERIAL = 3999999999
FAKE_LAT, FAKE_LONG = 600000000, -10000000   # semicircles, made up


def fit_activity(start=None, n=70, builder=None):
    """A sound activity file with what real ones have and the simple one above hasn't: a serial number, a developer
    field and its description, device_info, a timer event, GPS, records that mostly have compressed timestamps
    (crossing several 32-second roll-overs), a local type defined twice, a big-endian lap, a session and an
    activity. Returns the builder, so a test can add to it before build()."""
    t0 = _fit_ts(start or T0)
    end, metres = t0 + n, (n - 1) * 8
    b = builder or FitBuilder()
    b.define(0, 0, [(0, 1, 0x00), (1, 2, 0x84), (2, 2, 0x84), (3, 4, 0x8C), (4, 4, 0x86)]).data(0, 4, 1, 3122, FAKE_SERIAL, t0)
    b.define(1, 207, [(1, 16, 0x0D), (3, 1, 0x02)]).data(1, bytes(range(16)), 0)
    b.define(2, 206, [(0, 1, 0x02), (1, 1, 0x02), (2, 1, 0x02), (3, 16, 0x07), (8, 8, 0x07)]).data(2, 0, 0, 0x84, b'core_temp', b'C')
    b.define(3, 23, [(253, 4, 0x86), (0, 1, 0x02), (2, 2, 0x84), (4, 2, 0x84), (3, 4, 0x8C), (5, 2, 0x84)])
    b.data(3, t0, 0, 1, 3122, FAKE_SERIAL, 2050)
    b.define(1, 21, [(253, 4, 0x86), (0, 1, 0x00), (1, 1, 0x00)]).data(1, t0, 0, 0)   # local 1 again: a timer start
    rec = [(0, 4, 0x85), (1, 4, 0x85), (3, 1, 0x02), (7, 2, 0x84), (5, 4, 0x86), (2, 2, 0x84)]
    b.define(0, 20, [(253, 4, 0x86)] + rec, dev=[(0, 2, 0)])
    b.define(2, 20, rec, dev=[(0, 2, 0)])   # the same without the timestamp, which a compressed header carries
    for i in range(n):
        values = (FAKE_LAT + 100 * i, FAKE_LONG - 100 * i, 130 + i % 20, 180 + i % 40, 800 * i, (100 + 500) * 5,
                  struct.pack('<H', 3700 + i))
        if i % 10 == 0:
            b.data(0, t0 + i, *values)
        else:
            b.compressed(2, (t0 + i) & 0x1F, *values)
    b.define(4, 19, [(253, 4, 0x86), (2, 4, 0x86), (7, 4, 0x86), (8, 4, 0x86), (9, 4, 0x86), (3, 4, 0x85), (4, 4, 0x85)], arch=1)
    b.data(4, end, t0, n * 1000, n * 1000, metres * 100, FAKE_LAT, FAKE_LONG)
    b.define(5, 18, [(253, 4, 0x86), (2, 4, 0x86), (5, 1, 0x00), (6, 1, 0x00), (7, 4, 0x86), (8, 4, 0x86), (9, 4, 0x86),
                     (16, 1, 0x02), (20, 2, 0x84), (3, 4, 0x85), (4, 4, 0x85)])
    b.data(5, end, t0, 2, 0, n * 1000, n * 1000, metres * 100, 140, 200, FAKE_LAT, FAKE_LONG)
    b.define(6, 34, [(253, 4, 0x86), (1, 2, 0x84), (5, 4, 0x86)]).data(6, end, 1, end + 3600)
    return b


def strava_zip(path, rows, files=None, km_only=False):
    """A Strava account export: activities.csv with Strava's repeated headers, plus activity files.
    rows: dicts with id, date (Strava's "Jan 5, 2026, 6:00:00 AM" form), type, elapsed, metres, optional
    watts / np / hr / file. files: {name inside the zip: bytes}."""
    import csv, io, zipfile
    head = ['Activity ID', 'Activity Date', 'Activity Name', 'Activity Type', 'Elapsed Time', 'Distance', 'Filename']
    if not km_only:
        head += ['Elapsed Time', 'Distance']   # Strava repeats these: seconds, then metres
    head += ['Moving Time', 'Average Heart Rate', 'Max Heart Rate', 'Weighted Average Power', 'Average Watts', 'Calories', 'Perceived Exertion']
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(head)
    for r in rows:
        dist = r['metres'] / 1000
        line = [r['id'], r['date'], r.get('name', 'Ride'), r['type'], r['elapsed'], f'{dist:.2f}', r.get('file', '')]
        if not km_only:
            line += [r['elapsed'], r['metres']]
        line += [r['elapsed'], r.get('hr', ''), '', r.get('np', ''), r.get('watts', ''), '1,234', r.get('effort', '')]
        w.writerow(line)
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('export_1/activities.csv', '\ufeff' + buf.getvalue())
        for name, data in (files or {}).items():
            z.writestr('export_1/' + name, data)
    return path


UTC = timezone.utc
T0 = datetime(2026, 1, 5, 6, 0, 0, tzinfo=UTC)
