"""Builders for test inputs: canonical activities and bundles, a config, a temporary toolkit root, FIT bytes."""
import json, os, shutil, struct, tempfile
from datetime import datetime, timezone

from trainingload.domain import schema
from trainingload.platform.paths import Paths
from trainingload.platform import fit

CONFIG = {
    'baseline_window': {'name': 'Base', 'start': '2026-01-05', 'end': '2026-02-01'},
    'goal': {'name': 'Goal', 'ctl': 80},
    'chart_start': '2026-01-01',
    'thresholds': {'lthr': 170, 'resting_hr': 45, 'ftp_override_w': None},
    'power_curve_windows': [{'name': 'All-time', 'start': '2000-01-01', 'end': None}, {'name': 'Last 28 days', 'days': 28}],
    'events': [], 'markers': [],
}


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


class TempRoot:
    """A throwaway toolkit root with scripts/config.json; use as a context manager. .paths is its Paths."""

    def __init__(self, cfg=CONFIG):
        self.cfg = cfg

    def __enter__(self):
        self.dir = tempfile.mkdtemp(prefix='trainingload-test-')
        os.makedirs(os.path.join(self.dir, 'scripts'))
        with open(os.path.join(self.dir, 'scripts', 'config.json'), 'w') as f:
            json.dump(self.cfg, f)
        self.paths = Paths(self.dir)
        return self

    def write(self, name, obj):
        p = os.path.join(self.dir, name)
        with open(p, 'w') as f:
            json.dump(obj, f)
        return p

    def __exit__(self, *exc):
        for dirpath, _dirs, files in os.walk(self.dir):   # extracts are read-only
            for n in files:
                os.chmod(os.path.join(dirpath, n), 0o600)
        shutil.rmtree(self.dir)


# ---------------------------------------------------------------- a minimal FIT encoder (enough for the reader's tests)
def _fit_ts(dt):
    return int((dt - fit.FIT_EPOCH).total_seconds())


def fit_file(start, watts, hr, sport=2, sub_sport=0, local_offset_s=3600, cut_last=0, device=None):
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


def strava_zip(path, rows, files=None, km_only=False):
    """A Strava account export: activities.csv with Strava's repeated headers, plus activity files.
    rows: dicts with id, date (Strava's "Jan 5, 2026, 6:00:00 AM" form), type, elapsed, metres, optional
    watts / np / hr / file. files: {name inside the zip: bytes}."""
    import csv, io, zipfile
    head = ['Activity ID', 'Activity Date', 'Activity Name', 'Activity Type', 'Elapsed Time', 'Distance', 'Filename']
    if not km_only:
        head += ['Elapsed Time', 'Distance']   # Strava repeats these: seconds, then metres
    head += ['Moving Time', 'Average Heart Rate', 'Max Heart Rate', 'Weighted Average Power', 'Average Watts', 'Calories']
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(head)
    for r in rows:
        dist = r['metres'] / 1000
        line = [r['id'], r['date'], r.get('name', 'Ride'), r['type'], r['elapsed'], f'{dist:.2f}', r.get('file', '')]
        if not km_only:
            line += [r['elapsed'], r['metres']]
        line += [r['elapsed'], r.get('hr', ''), '', r.get('np', ''), r.get('watts', ''), '1,234']
        w.writerow(line)
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('export_1/activities.csv', '\ufeff' + buf.getvalue())
        for name, data in (files or {}).items():
            z.writestr('export_1/' + name, data)
    return path


UTC = timezone.utc
T0 = datetime(2026, 1, 5, 6, 0, 0, tzinfo=UTC)
