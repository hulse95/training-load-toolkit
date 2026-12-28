"""A GPX file as a FIT activity (ADR 0111). A recording keeps its own times, heart rate, power, cadence and temperature.
A route has none: given when it started and finished (or how long was spent moving) and the stops, each point gets the
time it was probably passed, slower uphill and faster down. Such a file is a reconstruction, and says so: nothing that
wasn't given or drawn is added, and the device is FIT's "development" one, never a real model. Pure."""
import bisect, math, re
from datetime import datetime, timezone

from trainingload.fittools import profile as P, structure as S
from trainingload.fittools.edits import shift, sport as sport_edit
from trainingload.fittools.formats import gpx
from trainingload.fittools.model import FitFile, Segment
from trainingload.platform import fit, safe_xml
from trainingload.platform.errors import DataError
from trainingload.platform.numbers import to_float

DEVELOPMENT = 255          # the FIT manufacturer for a file no device made
STEP_S = 5                 # a retimed route has a record this often
GRID_M = 10.0              # the route is cut this finely to give each part its speed
SMOOTH_M = 50.0            # heights are averaged this far to each side before climbing is counted
CLIMB_STEP_M = 3.0         # and a rise counts once it reaches this
NEAR_M = 250.0             # a stop given as a position has to be this close to the route
PAUSE_GAP_S, PAUSE_MS = 30, 0.5   # a recording was paused where points are this far apart and this slow
SPEED_LIMITS = (0.3, 25.0)        # m/s: an average outside these is a mistake in the times
FOOT = {'run', 'trail_run', 'track_run', 'walk', 'hike'}
OUTDOOR = ('ride', 'mtb_ride', 'gravel_ride', 'ebike_ride', 'run', 'trail_run', 'walk', 'hike')
FAST_MS = dict(foot=5.0, bike=11.0)      # an average above this is worth a second look
SEMICIRCLES = 2 ** 31 / 180
CHANNELS = dict(hr=(3, 1, 0x02), cad=(4, 1, 0x02), power=(7, 2, 0x84), temp=(13, 1, 0x01))   # as records hold them
TYPES = {re.sub('[^a-z]', '', v): k for k, v in gpx.TYPE.items()}
TYPES.update(ride='ride', biking='ride', mountainbikeride='mtb_ride', gravelride='gravel_ride', run='run',
             trailrun='trail_run', walk='walk', hike='hike')


# ---------------------------------------------------------------- reading
def _tag(e):
    return e.tag.rsplit('}', 1)[-1] if isinstance(e.tag, str) else ''


def _text(e, *names):
    return next((c.text for c in e.iter() if c is not e and _tag(c) in names and c.text), None)


def _number(text):
    x = to_float(text)
    return x if x is not None and math.isfinite(x) else None


def _time(text):
    try:
        t = datetime.fromisoformat(text.strip().replace('Z', '+00:00'))
    except (ValueError, AttributeError):
        return None
    return int(((t if t.tzinfo else t.replace(tzinfo=timezone.utc)) - fit.FIT_EPOCH).total_seconds())


def read(data):
    """({name, sport or None}, [{lat, lon, alt, time, hr, cad, power, temp}], warnings) of a GPX file's track, or its route."""
    try:
        root = safe_xml.parse(data)
    except ValueError as e:
        raise DataError(f'Not a GPX file that can be read: {e}.') from None
    if _tag(root) != 'gpx':
        raise DataError('Not a GPX file.')
    tracks = [t for t in root.iter() if _tag(t) == 'trk'] or [t for t in root.iter() if _tag(t) == 'rte']
    pts, bad = [], 0
    for el in (p for t in tracks for p in t.iter() if _tag(p) in ('trkpt', 'rtept')):
        lat, lon = _number(el.get('lat')), _number(el.get('lon'))
        if lat is None or lon is None or not (abs(lat) <= 90 and abs(lon) <= 180):
            bad += 1
            continue
        num = {k: _number(_text(el, *names)) for k, names in
               dict(alt=('ele',), hr=('hr',), cad=('cad',), power=('power',), temp=('atemp',)).items()}
        pts.append(dict(lat=lat, lon=lon, time=_time(_text(el, 'time')), **num))
    if len(pts) < 2:
        raise DataError('The GPX file has no track or route in it (waypoints alone are not one).')
    warnings = [f'{bad} point(s) without a sound position are left out.'] if bad else []
    if len(tracks) > 1:
        warnings.append(f'The file has {len(tracks)} tracks: they are taken as one, in their order.')
    kind = next((c.text for c in tracks[0] if _tag(c) == 'type' and c.text), '')
    return TYPES.get(re.sub('[^a-z]', '', kind.lower())), pts, warnings


def metres(a, b):
    p, q = math.radians(a['lat']), math.radians(b['lat'])
    h = math.sin((q - p) / 2) ** 2 + math.cos(p) * math.cos(q) * math.sin(math.radians(b['lon'] - a['lon']) / 2) ** 2
    return 2 * 6371000.0 * math.asin(math.sqrt(min(1.0, h)))


class Line:
    """The points as a line: how far along each is, and the position and height anywhere on it."""
    def __init__(self, pts):
        self.pts, self.at = [pts[0]], [0.0]
        for p in pts[1:]:
            d = metres(self.pts[-1], p)
            if d > 0:
                self.pts.append(p)
                self.at.append(self.at[-1] + d)
        self.length = self.at[-1]
        if self.length < 100:
            raise DataError('The track is shorter than 100 m.')
        self.heights = _filled([p['alt'] for p in self.pts], self.at)

    def place(self, m):
        i = min(max(bisect.bisect_right(self.at, m) - 1, 0), len(self.at) - 2)
        f = min(1.0, max(0.0, (m - self.at[i]) / (self.at[i + 1] - self.at[i])))
        a, b = self.pts[i], self.pts[i + 1]
        turn = (b['lon'] - a['lon'] + 180) % 360 - 180   # the short way round, across the 180th meridian too
        lon = (a['lon'] + turn * f + 180) % 360 - 180
        alt = self.heights[i] + (self.heights[i + 1] - self.heights[i]) * f if self.heights else None
        return dict(lat=a['lat'] + (b['lat'] - a['lat']) * f, lon=lon, alt=alt)

    def climb(self):
        """(up, down) in metres: heights smoothed first, as a map's wander from point to point."""
        if not self.heights:
            return None, None
        n, w = max(1, int(self.length // GRID_M)), int(SMOOTH_M // GRID_M)
        raw = [self.place(i * self.length / n)['alt'] for i in range(n + 1)]
        smooth = [sum(x) / len(x) for x in (raw[max(0, i - w):i + w + 1] for i in range(len(raw)))]
        up = down = 0.0
        ref = smooth[0]
        for h in smooth:
            if abs(h - ref) >= CLIMB_STEP_M:
                up, down, ref = up + max(0.0, h - ref), down + max(0.0, ref - h), h
        return up, down


def _filled(heights, at):
    """Heights with the missing ones drawn between their neighbours; None if there are none at all."""
    known = [i for i, h in enumerate(heights) if h is not None]
    if not known:
        return None
    out = list(heights)
    for i, h in enumerate(heights):
        if h is None:
            k = bisect.bisect(known, i)
            a, b = known[max(0, k - 1)], known[min(k, len(known) - 1)]
            f = (at[i] - at[a]) / (at[b] - at[a]) if b > a and at[b] > at[a] else 0.0
            out[i] = heights[a] + (heights[b] - heights[a]) * min(1.0, max(0.0, f))
    return out


# ---------------------------------------------------------------- a route given its times
def pace(grade, foot):
    """How fast a gradient is taken, in m/s for an ordinary rider or runner; only the proportions matter."""
    if foot:
        return 3.0 * math.exp(-3.5 * (abs(grade + 0.05) - 0.05))   # Tobler's hiking function, 3 on the flat
    if grade >= 0:
        return max(1.1, 6.0 / (1 + 16 * grade))
    return min(11.0, 6.0 - 60 * grade) if grade > -0.08 else max(4.0, 11.0 + 45 * (grade + 0.08))


def _clock(line, foot, moving):
    """(distances, seconds of moving to reach each) along the route, taking moving seconds in all."""
    n = max(1, int(line.length // GRID_M))
    at = [i * line.length / n for i in range(n + 1)]
    secs = [0.0]
    for a, b in zip(at, at[1:]):
        lo, hi = max(0.0, a - 100), min(line.length, b + 100)
        grade = (line.place(hi)['alt'] - line.place(lo)['alt']) / (hi - lo) if line.heights else 0.0
        secs.append(secs[-1] + (b - a) / pace(grade, foot))
    k = moving / secs[-1]
    return at, [s * k for s in secs]


def _between(xs, ys, x):
    i = min(max(bisect.bisect_right(xs, x) - 1, 0), len(xs) - 2)
    return ys[i] + (ys[i + 1] - ys[i]) * min(1.0, max(0.0, (x - xs[i]) / (xs[i + 1] - xs[i])))


def stop(text, line, warnings):
    """'40km=30m' or '<lat>,<lon>=2h' -> (metres along, seconds)."""
    place, sep, lasted = str(text).rpartition('=')
    secs = shift.seconds(lasted) if sep else 0
    if secs <= 0:
        raise DataError('A stop is a place and how long, like 40km=30m or 25mi=1h15m (or a position: <lat>,<lon>=2h).')
    m = re.fullmatch(r'(\d+(?:\.\d+)?)(km|mi)', place.strip())
    if m:
        along = float(m.group(1)) * (1000 if m.group(2) == 'km' else 1609.344)
    else:
        pos = [_number(x) for x in place.split(',')]
        if len(pos) != 2 or None in pos or abs(pos[0]) > 90 or abs(pos[1]) > 180:
            raise DataError('Where a stop was is a distance (40km, 25mi) or a position (<lat>,<lon>).')
        away = [metres(dict(lat=pos[0], lon=pos[1]), p) for p in line.pts]
        i = min(range(len(away)), key=away.__getitem__)
        if away[i] > NEAR_M:
            raise DataError(f'A stop is {away[i] / 1000:.1f} km from the route: check its position.')
        along = line.at[i]
        again = next((a for a, d in zip(line.at, away) if d <= away[i] + 50 and abs(a - along) > 1000), None)
        if again is not None:
            warnings.append(f'The route passes a stop twice, at {along / 1000:.1f} and {again / 1000:.1f} km: the first '
                            'is the nearer and is used. Give the distance instead if it was the other.')
    if not 0 < along < line.length:
        raise DataError(f'A stop at {along / 1000:.1f} km is not on the way: the route is {line.length / 1000:.1f} km.')
    return along, secs


def _moment(text, option, east=None):
    """(FIT time, seconds east of UTC) of a time given with its offset (or in the zone east, when known)."""
    try:
        t = datetime.fromisoformat(str(text))
    except ValueError:
        t = None
    if t is None or (t.tzinfo is None and east is None):
        raise DataError(f'{option} is a date, a time and its offset from UTC, such as 2026-05-16T07:30+02:00: got {text!r}.')
    if t.tzinfo is None:
        return int((t.replace(tzinfo=timezone.utc) - fit.FIT_EPOCH).total_seconds()) - east, east
    ts = int((t - fit.FIT_EPOCH).total_seconds())
    return ts, int((t.replace(tzinfo=timezone.utc) - fit.FIT_EPOCH).total_seconds()) - ts   # local less UTC


def retime(line, foot, o, warnings):
    """(rows, pauses, seconds east of UTC) for a route: the options start, finish or moving, and stops."""
    start, east = _moment(o['start'], '--start')
    if ('finish' in o) == ('moving' in o):
        raise DataError('Say when it ended or how long you were moving: --finish 2026-05-16T15:10, or --moving 6h20m.')
    stops = sorted(stop(s, line, warnings) for s in o.get('stops') or [])
    still = sum(s for _, s in stops)
    moving = _moment(o['finish'], '--finish', east)[0] - start - still if 'finish' in o else shift.seconds(o['moving'])
    if moving <= 0:
        raise DataError('That leaves no time to move in: check the start, the finish and the stops.')
    speed = line.length / moving
    if not SPEED_LIMITS[0] <= speed <= SPEED_LIMITS[1]:
        raise DataError(f'{line.length / 1000:.1f} km in {S.duration(moving)} is {speed * 3.6:.1f} km/h: check the times.')
    if speed > FAST_MS['foot' if foot else 'bike']:
        warnings.append(f'{speed * 3.6:.1f} km/h on average is fast: check the start, the finish and the stops.')
    at, clock = _clock(line, foot, moving)
    rows, pauses, t, waited = [], [], 0, 0

    def row(t):
        a, b = max(0, t - STEP_S), min(moving, t + STEP_S)
        d = _between(clock, at, t)
        v = (_between(clock, at, b) - _between(clock, at, a)) / (b - a)
        rows.append(dict(line.place(d), time=start + waited + t, dist=d, speed=v))

    for until, secs in [(round(_between(at, clock, m)), s) for m, s in stops] + [(moving, 0)]:
        while t < until:
            row(t)
            t = min(t + STEP_S, until)
        if secs:
            row(until)
            pauses.append((start + waited + until, start + waited + until + secs))
            waited, t = waited + secs, until + 1
    row(moving)
    return rows, pauses, east


# ---------------------------------------------------------------- a recording with its own times
def recorded(pts, warnings):
    """(rows, pauses) of a track that has times: its own, in whole seconds, as FIT keeps them."""
    rows: list[dict] = []
    pauses, dist, back = [], 0.0, 0
    for p in pts:
        if rows and p['time'] <= rows[-1]['time']:
            back += p['time'] < rows[-1]['time']
            continue
        d, dt = (metres(rows[-1], p), p['time'] - rows[-1]['time']) if rows else (0.0, 1)
        dist += d
        if rows and dt > PAUSE_GAP_S and d / dt < PAUSE_MS:
            pauses.append((rows[-1]['time'], p['time']))
        rows.append(dict(p, dist=dist, speed=d / dt))
    if back:
        warnings.append(f'{back} point(s) whose time goes backwards are left out.')
    if len(rows) > 1:
        rows[0]['speed'] = rows[1]['speed']
    return rows, pauses


# ---------------------------------------------------------------- writing
def _file(rows, pauses, codes, east, climbed):
    start, end = rows[0]['time'], rows[-1]['time']
    timer = end - start - sum(b - a for a, b in pauses)
    up, down = climbed
    pos = lambda r: (int(round(r['lat'] * SEMICIRCLES)), int(round(r['lon'] * SEMICIRCLES)))
    has = [c for c in CHANNELS if any(r.get(c) is not None for r in rows)]
    high = any(r['alt'] is not None for r in rows)
    U8, U16, U32, S32, ENUM = (1, 0x02), (2, 0x84), (4, 0x86), (4, 0x85), (1, 0x00)
    made = S.layout(P.FILE_ID, [(0, *ENUM), (1, *U16), (2, *U16), (4, *U32)], 0)
    event = S.layout(P.EVENT, [(253, *U32), (0, *ENUM), (1, *ENUM)], 1)
    record = S.layout(P.RECORD, [(253, *U32), (0, *S32), (1, *S32), (5, *U32), (73, *U32)]
                      + [(78, *U32)] * high + [CHANNELS[c] for c in has], 2)
    items = [made, S.message(made, {0: P.ACTIVITY_FILE, 1: DEVELOPMENT, 2: 0, 4: start}),
             event, S.message(event, {253: start, 0: S.EVENT_TIMER, 1: S.START}), record]
    stopped = dict(pauses)
    for r in rows:
        lat, lon = pos(r)
        values = {253: r['time'], 0: lat, 1: lon, 5: r['dist'] * 100, 73: r['speed'] * 1000,
                  78: None if r['alt'] is None else (r['alt'] + 500) * 5}
        values.update({CHANNELS[c][0]: r.get(c) for c in has})
        items.append(S.message(record, {k: None if v is None else int(round(v)) for k, v in values.items()}))
        if r['time'] in stopped:
            items += [S.message(event, {253: r['time'], 0: S.EVENT_TIMER, 1: S.STOP_ALL}),
                      S.message(event, {253: stopped[r['time']], 0: S.EVENT_TIMER, 1: S.START})]
    items.append(S.message(event, {253: end, 0: S.EVENT_TIMER, 1: S.STOP_ALL}))
    dist, top = rows[-1]['dist'], max(r['speed'] for r in rows)
    (la0, lo0), (la1, lo1) = pos(rows[0]), pos(rows[-1])
    both = {253: end, 1: S.STOP, 2: start, 3: la0, 4: lo0, 7: (end - start) * 1000, 8: timer * 1000,
            9: int(round(dist * 100))}
    speeds = int(round(dist / timer * 1000)), int(round(top * 1000))
    ups = tuple(None if x is None else int(round(x)) for x in (up, down))
    times = [(253, *U32), (0, *ENUM), (1, *ENUM), (2, *U32), (3, *S32), (4, *S32), (7, *U32), (8, *U32), (9, *U32)]
    lap = S.layout(P.LAP, times + [(5, *S32), (6, *S32), (21, *U16), (22, *U16), (25, *ENUM), (39, *ENUM),
                                   (110, *U32), (111, *U32)], 3)
    items += [lap, S.message(lap, {**both, 0: S.EVENT_LAP, 5: la1, 6: lo1, 21: ups[0], 22: ups[1], 25: codes[0],
                                   39: codes[1], 110: speeds[0], 111: speeds[1]})]
    beats = {n: v for c, a, b in (('hr', 16, 17), ('cad', 18, 19), ('power', 20, 21)) if c in has
             for n, v in zip((a, b), _avg_max(r.get(c) for r in rows))}
    ses = S.layout(P.SESSION, times + [(5, *ENUM), (6, *ENUM), (22, *U16), (23, *U16), (25, *U16), (26, *U16), (124, *U32),
                                       (125, *U32)] + [(n, *(U16 if n in (20, 21) else U8)) for n in beats], 4)
    items += [ses, S.message(ses, {**both, 0: S.EVENT_SESSION, 5: codes[0], 6: codes[1], 22: ups[0], 23: ups[1], 25: 0,
                                   26: 1, 124: speeds[0], 125: speeds[1], **beats})]
    act = S.layout(P.ACTIVITY, [(253, *U32), (0, *U32), (1, *U16), (2, *ENUM), (3, *ENUM), (4, *ENUM), (5, *U32)], 5)
    items += [act, S.message(act, {253: end, 0: timer * 1000, 1: 1, 2: 0, 3: S.EVENT_ACTIVITY, 4: S.STOP,
                                   5: None if east is None else end + east})]
    return FitFile(segments=[Segment(items=items)]), timer


def _avg_max(xs):
    xs = [x for x in xs if x is not None]
    return int(round(sum(xs) / len(xs))), int(round(max(xs)))


def convert(data, options):
    """(FitFile, what it holds) of a GPX file. options: start (with finish or moving, and stops) for a route, or to
    give a recording other times; utc_offset for a recording; sport for either."""
    o = {k: v for k, v in options.items() if v is not None and v != []}
    kind, pts, warnings = read(data)
    name = o.get('sport') or kind or 'ride'
    if name not in OUTDOOR:
        raise DataError(f"A GPX file is a track outdoors: --sport is one of {', '.join(OUTDOOR)}.")
    if not (o.get('sport') or kind):
        warnings.append("The file doesn't say which sport it was: taken as a ride (--sport mtb_ride, run, ...).")
    line = Line(pts)
    timed = all(p['time'] is not None for p in pts) and pts[-1]['time'] > pts[0]['time']
    if 'start' in o:
        if 'utc_offset' in o:
            raise DataError('--start has the offset from UTC in it: leave out --utc-offset.')
        rows, pauses, east = retime(line, name in FOOT, o, warnings)
        warnings.append('Its times and speeds are estimates: name it as reconstructed, and keep it out of segments '
                        'and records where you upload it.')
        if timed:
            warnings.append("The file's own times, heart rate and power are not used, as you gave a start.")
    else:
        extra = [f for k, f in (('finish', '--finish'), ('moving', '--moving'), ('stops', '--stop')) if k in o]
        if not timed or extra:
            raise DataError(('The GPX file has no times' if not timed else f"{' and '.join(extra)} needs --start") +
                            ': say when it was, with --start 2026-05-16T07:30+02:00 and --finish or --moving '
                            '(and --stop 40km=30m for each stop).')
        rows, pauses = recorded(pts, warnings)
        east = shift.offset(o['utc_offset']) if 'utc_offset' in o else None
    if not line.heights:
        warnings.append('The file has no heights: no climbing, and hills are not allowed for.')
    climbed = line.climb()
    f, timer = _file(rows, pauses, sport_edit.codes(name), east, climbed)
    km = lambda t: round(next(r['dist'] for r in rows if r['time'] == t) / 1000, 1)
    local = lambda t: fit.to_datetime(t + (east or 0)).strftime('%Y-%m-%d %H:%M')
    return f, dict(format='fit', times='estimated' if 'start' in o else 'recorded', sport=name, points=len(rows),
                   distance_m=round(rows[-1]['dist']), climb_m=None if climbed[0] is None else round(climbed[0]),
                   start=local(rows[0]['time']), finish=local(rows[-1]['time']), utc_offset_s=east,
                   elapsed_s=rows[-1]['time'] - rows[0]['time'], moving_s=timer,
                   avg_kmh=round(rows[-1]['dist'] / timer * 3.6, 1),
                   stops=[dict(km=km(a), at=local(a), seconds=b - a) for a, b in pauses], warnings=warnings)
