"""A FIT file written as another format (ADR 0051, phase 4): TCX, GPX or CSV, for a site or app that won't take FIT.
What they share is here: the records as points, the laps, the sport. Pure: bytes out, nothing written.

  tcx   Garmin's Training Center format: laps, heart rate, cadence, power (in its extension), position
  gpx   GPX 1.1, a track: heart rate, cadence and temperature in Garmin's extension, power as Strava reads it
  csv   one row a record, every channel and developer field, for a spreadsheet
"""
import math, struct
from datetime import datetime

from trainingload.domain import schema
from trainingload.fittools import profile as P, summary
from trainingload.platform import fit
from trainingload.platform.errors import DataError

SEMICIRCLE = 180 / 2 ** 31


def points(f):
    """[{time, lat, lon, alt, dist, speed, hr, cad, power, temp}] for each record with a time, in file order; a value
    is None where the record has none. Position in degrees."""
    out = []
    for m in f.messages(P.RECORD):
        if m.timestamp is None or not fit.is_absolute(m.timestamp):
            continue
        v, raw = m.values(), m.raw()
        lat, lon = raw.get(0), raw.get(1)
        out.append(dict(time=fit.to_datetime(m.timestamp),
                        lat=lat * SEMICIRCLE if lat is not None and lon is not None else None,
                        lon=lon * SEMICIRCLE if lat is not None and lon is not None else None,
                        alt=_first(v, 'enhanced_altitude', 'altitude'), dist=v.get('distance'),
                        speed=_first(v, 'enhanced_speed', 'speed'), hr=v.get('heart_rate'), cad=v.get('cadence'),
                        power=v.get('power'), temp=v.get('temperature')))
    if not out:
        raise DataError('The file has no records with a time to write.')
    return out


def _first(v, *names):
    return next((v[n] for n in names if v.get(n) is not None), None)


def laps(f, pts):
    """[{start, end, timer, distance, calories, avg_hr, max_hr, avg_cad, avg_power, max_power, max_speed,
    trigger, points}] from the lap messages, or one lap over everything if the file has none."""
    out = []
    msgs = [m for m in (list(f.messages(P.LAP)) or list(f.messages(P.SESSION)))
            if m.get('start_time') is not None and summary.end_of(m) is not None]
    for n, m in enumerate(msgs):
        a, b = fit.to_datetime(m.get('start_time')), fit.to_datetime(summary.end_of(m))
        # each point in one lap: from this lap's start to the next one's (the first takes any before it, the last
        # any after it), so a point where two laps meet isn't written twice and none falls between them
        nxt = fit.to_datetime(msgs[n + 1].get('start_time')) if n + 1 < len(msgs) else None
        mine = [p for p in pts if (n == 0 or p['time'] >= a) and (nxt is None or p['time'] < nxt)]
        out.append(dict(start=a, end=b, timer=m.get('total_timer_time'), distance=m.get('total_distance'),
                        calories=m.get('total_calories'), avg_hr=m.get('avg_heart_rate'), max_hr=m.get('max_heart_rate'),
                        avg_cad=m.get('avg_cadence'), avg_power=m.get('avg_power'), max_power=m.get('max_power'),
                        max_speed=m.get('max_speed'), trigger=m.get('lap_trigger'), points=mine))
    if not out:
        a, b = pts[0]['time'], pts[-1]['time']
        dist = [p['dist'] for p in pts if p['dist'] is not None]
        out.append(dict(start=a, end=b, timer=(b - a).total_seconds(), distance=dist[-1] - dist[0] if dist else None,
                        calories=None, avg_hr=None, max_hr=None, avg_cad=None, avg_power=None, max_power=None,
                        max_speed=None, trigger=None, points=pts))
    return out


def sport(f):
    """The toolkit's sport name for the file's (first) session, or its sport message, or 'other'."""
    for num, a, b in ((P.SESSION, 5, 6), (P.SPORT_MESSAGE, 0, 1), (P.LAP, 25, 39)):
        m = f.first(num)
        if m is not None and m.raw().get(a) is not None:
            return fit.sport(m.raw()[a], m.raw().get(b))
    return 'other'


def has_track(pts):
    return any(p['lat'] is not None for p in pts)


def iso(t: datetime):
    return t.strftime('%Y-%m-%dT%H:%M:%SZ')


def number(x, places=None):
    """A number as XML or CSV text: whole numbers without a point, others to places (or as they are)."""
    if x is None:
        return ''
    if isinstance(x, float) and places is not None:
        x = round(x, places)
    if isinstance(x, float) and x.is_integer():
        return str(int(x))
    return str(x)


def developer_fields(f):
    """{(developer data index, field number): (name, units, decode)} from the file's field descriptions; decode
    turns a developer field's bytes into a number (scaled) or text, or None where it is invalid."""
    out = {}
    for m in f.messages(P.FIELD_DESCRIPTION):
        r, v = m.raw(), m.values()
        key = (r.get(0), r.get(1))
        if None in key:
            continue
        base = r.get(2)
        scale, offset = r.get(6) or 1, r.get(7) or 0
        out[key] = (str(v.get('field_name') or f'developer_{key[0]}_{key[1]}'), str(v.get('units') or ''),
                    _decoder(base, scale, offset))
    return out


def _decoder(base, scale, offset):
    name, width, code, invalid = P.BASE_TYPES.get(base, ('', 1, None, None)) if base is not None else ('', 1, None, None)

    def decode(data, endian='<'):
        if name == 'string':
            text = schema.clean_text(data.split(b'\0', 1)[0].decode('utf-8', 'replace'))
            return text or None
        if code is None or len(data) < width:
            return None
        x = struct.unpack(endian + code, data[:width])[0]
        if x == invalid or (isinstance(x, float) and math.isnan(x)):   # NaN is a float's invalid
            return None
        return x / scale - offset if (scale != 1 or offset) else x
    return decode
