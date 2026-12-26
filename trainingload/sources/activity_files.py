"""Activity files (FIT, TCX, GPX; optionally .gz) -> canonical activities. Also the "file" adapter for one file.

  tl ingest ride.fit                          # source key "file"
  tl ingest ride.fit --option source=wahoo    # name the source
  tl ingest ride.gpx --option tz=Europe/London

Times: FIT files carry the device's local-time offset. TCX and GPX hold UTC only, so local time comes from the
"tz" option (an IANA zone name), else this computer's time zone. The zone used is recorded in the manifest.
GPS points are read only to total the distance and climbing; no position is stored.
"""
import math, os, re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
# the scanner's warning about untrusted XML is answered in _check_prolog: it only looks for a document type to refuse
from xml.parsers import expat   # nosec B407

from trainingload.domain import devices, ratings, recording, schema
from trainingload.platform.errors import DataError
from trainingload.platform.numbers import to_float as _num
from trainingload.platform import clock, fit, unpack

KEY = 'file'
METHOD = 'file'   # how the data was got; part of the extract folder's name
EXTENSIONS = ('.fit', '.fit.gz', '.tcx', '.tcx.gz', '.gpx', '.gpx.gz')

# TCX Sport attribute / GPX <type> (lowercased, letters only) -> canonical sport
TEXT_SPORT = {'biking': 'ride', 'cycling': 'ride', 'ride': 'ride', 'roadbiking': 'ride', 'virtualride': 'virtual_ride',
              'mountainbiking': 'mtb_ride', 'running': 'run', 'run': 'run', 'trailrunning': 'trail_run',
              'walking': 'walk', 'walk': 'walk', 'hiking': 'hike', 'hike': 'hike', 'swimming': 'swim',
              'other': 'other',
              # Garmin's and Strava's names for the variants, as their GPX files write them
              'roadcycling': 'ride', 'trackcycling': 'ride', 'indoorcycling': 'indoor_ride', 'indoorride': 'indoor_ride',
              'gravelcycling': 'gravel_ride', 'gravelride': 'gravel_ride', 'cyclocross': 'gravel_ride',
              'mountainbikeride': 'mtb_ride', 'ebikeride': 'ebike_ride', 'ebikefitness': 'ebike_ride',
              'trailrun': 'trail_run', 'trackrunning': 'track_run', 'treadmillrunning': 'treadmill_run',
              'indoorrunning': 'treadmill_run', 'virtualrun': 'virtual_run', 'streetrunning': 'run', 'ultrarun': 'run',
              'swim': 'swim', 'lapswimming': 'swim', 'openwaterswimming': 'open_water_swim', 'rowing': 'row',
              'indoorrowing': 'row', 'crosscountryskiing': 'nordic_ski', 'skateskiing': 'nordic_ski', 'nordicski': 'nordic_ski',
              '1': 'ride', '9': 'run', '10': 'walk', '4': 'hike'}


def local_tz_name():
    """This computer's IANA time zone, e.g. "Europe/London", or None if it can't be found."""
    if os.environ.get('TZ') and '/' in os.environ['TZ']:
        return os.environ['TZ'].lstrip(':')
    try:
        target = os.path.realpath('/etc/localtime')
        return target.split('zoneinfo/', 1)[1] if 'zoneinfo/' in target else None
    except OSError:
        return None


def resolve_tz(options):
    """Fill options["tz"] (recorded in the manifest) and return a tzinfo. A tz with trips (clock.zone_text: "home;
    first..last=Zone;...") gives each moment the zone the athlete was in: a ride on a trip is dated where it was."""
    from zoneinfo import ZoneInfo
    options.setdefault('tz', local_tz_name() or 'UTC')
    if options['tz'].startswith(';'):   # trips, and no home zone set: this computer's, written down
        options['tz'] = (local_tz_name() or 'UTC') + options['tz']
    try:
        return clock.from_text(options['tz']) if ';' in options['tz'] else ZoneInfo(options['tz'])
    except (KeyError, ValueError, OSError):   # no such zone, or a folder of them ("Europe")
        raise DataError(f"unknown time zone {options['tz']!r}: use a name such as Europe/London") from None


def _fmt(dt):
    return dt.strftime('%Y-%m-%d %H:%M:%S')


def _haversine(p, q):
    r = 6371000.0
    la1, lo1, la2, lo2 = map(math.radians, (p[0], p[1], q[0], q[1]))
    a = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * r * math.asin(math.sqrt(min(1.0, a)))


def _streams(points, t0):
    """points: [(utc datetime, hr|None, watts|None)] -> canonical streams (or None)."""
    if not points:
        return None
    st = {'time': [round((t - t0).total_seconds(), 1) for t, _, _ in points]}
    if any(h for _, h, _ in points):
        st['heartrate'] = [h for _, h, _ in points]
    if any(w for _, _, w in points):
        st['watts'] = [w for _, _, w in points]
    return st if len(st) > 1 else None


# ---------------------------------------------------------------- FIT
MAX_OFFSET_S = 14 * 3600   # the widest UTC offset in use (UTC+14); anything larger isn't a time zone


def _fit_recorded(recs):
    """The data types in a FIT file's records (recording.channels)."""
    fields = dict(heartrate=('heart_rate',), watts=('power',), cadence=('cadence',), velocity_smooth=('enhanced_speed', 'speed'),
                  distance=('distance',), altitude=('enhanced_altitude', 'altitude'), temp=('temperature',))
    return recording.channels({k: [r.get(f) for r in recs for f in fs] for k, fs in fields.items()})


def _last_distance(recs):
    """The distance a file's samples reached, for a recording without a summary."""
    return next((r['distance'] for r in reversed(recs) if r.get('distance')), None)


def _fit_rating(s, maker):
    """The athlete's rating in a FIT session: the standard fields, on Garmin's scale, or Suunto's own feeling."""
    out = ratings.convert('garmin', s.get('workout_rpe'), s.get('workout_feel'))
    if 'rated_feel' not in out:
        out.update(ratings.convert('suunto', feel=s.get('suunto_feeling')))
    name = devices.MANUFACTURERS.get(maker)
    return dict(out, rated_source=name.lower().replace(' ', '_')) if out and name else out


def parse_fit(data, tz, problems=None):
    msgs = fit.read(data)
    if problems is not None:
        problems.extend(msgs['problems'])
    acts = []
    act = msgs['activity'][0] if msgs['activity'] else {}
    made = msgs['file_id'][0] if msgs['file_id'] else {}
    sensor = fit.power_sensor(msgs['device_info']) or {}
    offset = (act['local_timestamp'] - act['timestamp']) if 'local_timestamp' in act and 'timestamp' in act else None
    if offset is not None and (not fit.is_absolute(act['local_timestamp']) or abs(offset) > MAX_OFFSET_S):
        offset = None   # some apps write 0 or junk: not an offset (local time then comes from the time zone)
    for s in msgs['session'] or [{}]:
        recs = msgs['record']
        start = s.get('start_time') or next((r['timestamp'] for r in recs if 'timestamp' in r), None)
        if start is None:
            continue
        end = start + (s.get('total_elapsed_time') or 0) if s.get('total_elapsed_time') else None
        if len(msgs['session']) > 1 and end:   # multisport: each session gets its own records
            recs = [r for r in recs if 'timestamp' in r and start <= r['timestamp'] <= end]
        t0 = fit.to_datetime(start)
        points = [(fit.to_datetime(r['timestamp']), r.get('heart_rate'), r.get('power')) for r in recs if 'timestamp' in r]
        local = t0 + timedelta(seconds=offset) if offset is not None else t0.astimezone(tz)
        last = points[-1][0] if points else t0
        # relative clock: the samples line up with each other, but the file doesn't say when it was; the start is
        # left out (an export's summary has it; a lone file is refused)
        dated = fit.is_absolute(start)
        if not dated and problems is not None:
            problems.append('its clock counts from when the device was switched on, so it has no date')
        acts.append(dict(
            start_utc=_fmt(t0) if dated else None, start_local=_fmt(local) if dated else None,
            sport=fit.sport(s.get('sport'), s.get('sub_sport')), sport_raw=f"fit:{s.get('sport')}/{s.get('sub_sport')}",
            duration_s=s.get('total_elapsed_time') or (last - t0).total_seconds(), moving_s=s.get('total_timer_time'),
            distance_m=s.get('total_distance') or (None if s else _last_distance(recs)), elev_gain_m=s.get('total_ascent'), avg_hr=s.get('avg_heart_rate'),
            max_hr=s.get('max_heart_rate'), avg_power_w=s.get('avg_power'), np_w=s.get('normalized_power'),
            vendor_tss=s.get('training_stress_score'), intensity_factor=s.get('intensity_factor'),
            calories=s.get('total_calories'), streams=_streams(points, t0), recorded=_fit_recorded(recs),
            device=devices.name(made.get('manufacturer'), made.get('product')),
            **(dict(power_meter=devices.meter(sensor), power_meter_id=sensor.get('id')) if any(r.get('power') for r in recs) else {}),
            **_fit_rating(s, made.get('manufacturer')),
            **recording.temperature(dict(time=[r.get('timestamp') for r in recs], temp=[r.get('temperature') for r in recs]))))
    return acts


# ---------------------------------------------------------------- TCX / GPX (namespace-agnostic)
CLIMB_STEP_M = 3.0   # a rise counts once it passes this: GPS heights wander by a metre or two from point to point


def climb(heights):
    """Metres climbed over a track's heights (None where a point has none), or None without any climbing."""
    total, low = 0.0, None
    for h in heights:
        if h is None:
            continue
        if low is None or h < low:
            low = h
        elif h - low >= CLIMB_STEP_M:
            total, low = total + h - low, h
    return round(total, 1) or None


def _tag(e):
    return e.tag.rsplit('}', 1)[-1]


def _find(e, name):
    return next((c for c in e.iter() if _tag(c) == name), None)


def _child(e, name):
    """A direct child only: a lap's own totals, never a trackpoint's inside it."""
    return next((c for c in e if _tag(c) == name), None)


def _utc(s):
    dt = datetime.fromisoformat(s.strip().replace('Z', '+00:00'))
    return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)


class _AtRoot(Exception):
    pass


def _check_prolog(data):
    """Refuse a document type, which is where entities are declared. The XML parser itself looks for it, so no text
    encoding hides it (a search of the bytes missed UTF-16). It can only come before the first element."""
    def refuse(*_):
        raise ValueError('declares a document type or entities, which TCX and GPX files never do; not read')

    def root(*_):
        raise _AtRoot

    p = expat.ParserCreate()
    p.StartDoctypeDeclHandler, p.StartElementHandler = refuse, root
    try:
        p.Parse(data, True)
    except _AtRoot:
        pass
    except expat.ExpatError as e:
        raise ValueError(f'not readable XML ({e})')


def _xml(data):
    """Parse a TCX or GPX file. Neither format declares a document type or entities, and a file that does could be
    built to make the parser expand them without end, so such a file is refused before it is parsed."""
    _check_prolog(data)
    # the scanner's warning about untrusted XML is answered by the check above
    return ET.fromstring(data)   # nosec B314


def parse_tcx(data, tz):
    root = _xml(data)
    acts = []
    for a in (e for e in root.iter() if _tag(e) == 'Activity'):
        laps = [e for e in a.iter() if _tag(e) == 'Lap']
        points, heights = [], []
        for tp in (e for e in a.iter() if _tag(e) == 'Trackpoint'):
            t = _find(tp, 'Time')
            if t is None:
                continue
            hr = _find(tp, 'HeartRateBpm')
            hr = _num(_find(hr, 'Value').text) if hr is not None and _find(hr, 'Value') is not None else None
            w, alt = _find(tp, 'Watts'), _find(tp, 'AltitudeMeters')
            heights.append(_num(alt.text) if alt is not None else None)
            points.append((_utc(t.text), hr, _num(w.text) if w is not None else None))
        idn = _find(a, 'Id')
        t0 = _utc(idn.text) if idn is not None else (points[0][0] if points else None)
        if t0 is None:
            continue
        lap_num = lambda name: sum(_num(_child(l, name).text) or 0 for l in laps if _child(l, name) is not None) or None  # noqa: B023 - used in this pass only
        sp = a.get('Sport') or ''
        acts.append(dict(
            start_utc=_fmt(t0), start_local=_fmt(t0.astimezone(tz)),
            sport=TEXT_SPORT.get(re.sub(r'[^a-z0-9]', '', sp.lower()), 'unknown'), sport_raw=f'tcx:{sp}',
            duration_s=_lasted(points, t0) if points else lap_num('TotalTimeSeconds'),
            moving_s=lap_num('TotalTimeSeconds'), distance_m=lap_num('DistanceMeters'), calories=lap_num('Calories'),
            elev_gain_m=climb(heights),
            streams=_streams(points, t0)))
    return acts


def _lasted(points, t0):
    """Seconds from t0 to the latest point; points can be out of order, but a session never lasts less than nothing."""
    return max(0.0, (max(p[0] for p in points) - t0).total_seconds())


def parse_gpx(data, tz):
    root = _xml(data)
    acts = []
    for trk in (e for e in root.iter() if _tag(e) == 'trk'):
        points, geo = [], []
        for p in (e for e in trk.iter() if _tag(e) == 'trkpt'):
            t = _find(p, 'time')
            if t is None:
                continue
            hr, w, ele = _find(p, 'hr'), _find(p, 'power'), _find(p, 'ele')
            points.append((_utc(t.text), _num(hr.text) if hr is not None else None, _num(w.text) if w is not None else None))
            geo.append((_num(p.get('lat')), _num(p.get('lon')), _num(ele.text) if ele is not None else None))
        if not points:
            continue
        dist = sum(_haversine(a, b) for a, b in zip(geo, geo[1:]) if None not in (a[0], a[1], b[0], b[1]))
        ty = _find(trk, 'type')
        sp = ty.text if ty is not None and ty.text else ''
        name = _find(trk, 'name')
        t0 = points[0][0]
        acts.append(dict(
            start_utc=_fmt(t0), start_local=_fmt(t0.astimezone(tz)),
            sport=TEXT_SPORT.get(re.sub(r'[^a-z0-9]', '', sp.lower()), 'unknown'), sport_raw=f'gpx:{sp}',
            name=name.text if name is not None else None,
            duration_s=_lasted(points, t0), distance_m=round(dist, 1) or None,
            elev_gain_m=climb(g[2] for g in geo), streams=_streams(points, t0)))
    return acts


def parse(name, data, options, problems=None):
    """One file's bytes -> list of partial canonical activities (no uid/source yet). problems collects warnings."""
    n = name.lower()
    if n.endswith('.gz'):
        data, n = unpack.gunzip(data, name), n[:-3]
    tz = resolve_tz(options)
    if n.endswith('.fit'):
        return parse_fit(data, tz, problems)
    if n.endswith('.tcx'):
        return parse_tcx(data.strip(), tz)   # some exporters pad TCX with leading whitespace
    if n.endswith('.gpx'):
        return parse_gpx(data, tz)
    raise ValueError(f'unsupported activity file: {name}')


def _read(path):
    with open(path, 'rb') as f:
        return f.read()


def finish(a, source, source_id):
    a = dict(a, uid=f'{source}:{source_id}', source=source, source_id=str(source_id))
    return {k: v for k, v in a.items() if v not in (None, '')}


# ---------------------------------------------------------------- "file" adapter: one activity file
def read(path, options, progress=None):
    src = options.get('source', KEY)
    if not re.fullmatch(r'[a-z][a-z0-9_]*', src):
        return None, [f'source name "{src}" must be lowercase letters, digits or _'], []
    problems = []
    try:
        acts = parse(path, _read(path), options, problems)
    except Exception as e:   # noqa: BLE001 - malformed files are rejected, never half-ingested
        return None, [f'could not read {os.path.basename(path)}: {e}'], []
    if not acts:
        return None, [f'no activity found in {os.path.basename(path)}'], []
    if any(not a.get('start_utc') for a in acts):
        return None, [f'{os.path.basename(path)} has no date: its clock counts from when the device was switched on. '
                      "Ingest it from the app's own export (e.g. a Strava export), which records when it was done."], []
    out = [finish(a, src, a['start_utc'].replace('-', '').replace(':', '').replace(' ', 'T') + (f'_{i}' if i else ''))
           for i, a in enumerate(acts)]
    bundle = dict(schema=schema.CANONICAL_SCHEMA,
                  meta=dict(source=src, adapter=KEY, source_detail=f'activity file ({os.path.splitext(path)[1]})',
                            # the file's own time (kept by the stored copy), not now: rebuild must give the same bundle
                            pulled_at=datetime.fromtimestamp(os.path.getmtime(path)).isoformat(timespec='seconds')),
                  activities=out)
    is_fit = path.lower().endswith(('.fit', '.fit.gz'))
    warns = [f'{os.path.basename(path)}: {p}; ingested what could be read' for p in problems]
    if not is_fit:
        warns.append(f"local time taken from time zone {options['tz']} (set with --option tz=...)")
    return bundle, [], warns
