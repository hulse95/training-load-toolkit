"""Garmin account export: the zip Garmin emails after Account -> Data Management -> Export Your Data.

  tl ingest ~/Downloads/<name>.zip      (or drop it, or the folder it unzips to, in the inbox, or Import on the dashboard)

Read: every activity's summary (DI-Connect-Fitness/*summarizedActivities*.json), nightly sleep (DI-Connect-Wellness/
*sleepData*.json) and daily resting HR (DI-Connect-Aggregator/UDSFile*.json), found by name wherever they are. Garmin doesn't
document the format. Units are as other importers of real exports found them: distance and climb in centimetres, times in
milliseconds, energy in 4.19ths of a kilocalorie; an export whose speeds make no sense that way is refused (_units_wrong).

Activities have Garmin's own ids, so one also fetched from Garmin Connect is the same activity. The export only fills in what
Garmin Connect hasn't given (meta fills_only), whichever came first. The original recordings (DI-Connect-Uploaded-Files) and HRV aren't read.

trim() is what gets stored: only the fields read. No locations, names of places, messages or profile (ADR 0030, 0105).
"""
import json, math, os, re, statistics, zipfile
from contextlib import contextmanager
from datetime import datetime, timezone

from trainingload.domain import schema
from trainingload.platform import unpack
from trainingload.sources import activity_files, garmin
from trainingload.sources.strava_export import _FIXED_TIME, UNREADABLE, content_digest, stored_digest  # noqa: F401 - stored_digest is part of the trim interface (ADR 0016)

KEY = 'garmin_export'
METHOD = 'export'
SOURCE = garmin.KEY
EXTENSIONS = ('.zip',)
PARTS = {'activities': re.compile(r'summarizedactivities[^/]*\.json$', re.I), 'sleep': re.compile(r'sleepdata[^/]*\.json$', re.I),
         'daily': re.compile(r'udsfile[^/]*\.json$', re.I)}
FIELDS = {'activities': ('activityId', 'name', 'activityType', 'startTimeGmt', 'startTimeLocal', 'beginTimestamp', 'duration',
                         'movingDuration', 'elapsedDuration', 'distance', 'elevationGain', 'avgHr', 'maxHr', 'avgPower', 'normPower',
                         'intensityFactor', 'trainingStressScore', 'calories', 'directWorkoutRpe', 'directWorkoutFeel'),
          'sleep': ('calendarDate', 'sleepStartTimestampGMT', 'sleepEndTimestampGMT', 'deepSleepSeconds', 'lightSleepSeconds',
                    'remSleepSeconds', 'awakeSleepSeconds', 'averageRespiration', 'sleepScores'),
          'daily': ('calendarDate', 'restingHeartRate')}
TRIM_NOTE = 'activity summaries, sleep and resting HR; no locations, recordings, messages or profile (ADR 0105)'
STORED = {'activities': 'summarizedActivities.json', 'sleep': 'sleepData.json', 'daily': 'UDSFile.json'}   # as PARTS finds them
KCAL = 4.19
FASTEST_MPS, SLOWEST_MPS = 20.0, 0.2   # what the middle one of an athlete's activities can't be beyond


def is_export_folder(path):
    """An unzipped export: a folder with DI_CONNECT in it, or DI_CONNECT itself."""
    return os.path.isdir(path) and (os.path.isdir(os.path.join(path, 'DI_CONNECT')) or os.path.isdir(os.path.join(path, 'DI-Connect-Fitness')))


def claims(path):
    try:
        with zipfile.ZipFile(path) as z:
            return any(PARTS['activities'].search(n) for n in z.namelist())
    except UNREADABLE:
        return False


@contextmanager
def _members(src):
    """(names, read) of a zip or a folder."""
    if os.path.isdir(src):
        names = [os.path.relpath(os.path.join(d, f), src).replace(os.sep, '/') for d, _, fs in os.walk(src) for f in fs]

        def read_(n):
            with open(os.path.join(src, n), 'rb') as f:
                return f.read()
        yield names, read_
        return
    try:
        z = zipfile.ZipFile(src)
    except UNREADABLE as e:
        raise ValueError(f'not a zip file: {e}') from None
    with z:
        yield z.namelist(), lambda n: unpack.member(z, n)


def _records(kind, raw):
    """The records of one file: a list, or lists of activities each wrapped in an object."""
    out = []
    for x in raw if isinstance(raw, list) else [raw]:
        if isinstance(x, dict) and kind == 'activities' and isinstance(x.get('summarizedActivitiesExport'), list):
            out += x['summarizedActivitiesExport']
        else:
            out.append(x)
    return [x for x in out if isinstance(x, dict)]


def _score(r):
    s = r.get('sleepScores')
    return s.get('overallScore') if isinstance(s, dict) else None


def trim(src, dest):
    """Write FIELDS of the three kinds of record to dest, a zip: the same bytes every time. Returns {kept, left_out, unreadable,
    content_sha256}."""
    kept: dict[str, list] = {k: [] for k in PARTS}
    bad, used = [], 0
    with _members(src) as (names, read_):
        for n in sorted(names):
            kind = next((k for k, p in PARTS.items() if p.search(n)), None)
            if not kind:
                continue
            try:
                found = _records(kind, json.loads(read_(n)))
            except (*UNREADABLE, RecursionError):
                bad.append(n.rsplit('/', 1)[-1])
                continue
            used += 1
            kept[kind] += [{k: ({'overallScore': _score(r)} if k == 'sleepScores' else r[k]) for k in FIELDS[kind] if r.get(k) is not None} for r in found]
    if not kept['activities']:
        raise ValueError('no activities (summarizedActivities.json) could be read: is this the export of a Garmin account?')
    entries = [(STORED[k], json.dumps(v, sort_keys=True, separators=(',', ':')).encode()) for k, v in kept.items()]
    with zipfile.ZipFile(dest, 'w') as z:
        for name, data in entries:
            info = zipfile.ZipInfo(name, date_time=_FIXED_TIME)
            info.create_system, info.external_attr, info.compress_type = 3, 0o644 << 16, zipfile.ZIP_DEFLATED
            z.writestr(info, data, compresslevel=6)
    mtime = os.path.getmtime(src)
    os.utime(dest, (mtime, mtime))
    return dict(kept=used, left_out=len(names) - used, unreadable=bad, content_sha256=content_digest(entries))


def _number(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


def _by(v, n):
    return None if _number(v) is None else v / n


def _time(v, zone=timezone.utc):
    """Milliseconds since 1970, or ISO text in UTC -> a datetime in zone, or None."""
    try:
        t = datetime.fromtimestamp(v / 1000, timezone.utc) if _number(v) is not None else datetime.fromisoformat(str(v)[:19]).replace(tzinfo=timezone.utc)
    except (ValueError, OverflowError, OSError):
        return None
    return t.astimezone(zone)


def _id(v):
    """An activity's number, given as a number or as text, or None."""
    if _number(v) is not None:
        return int(v)
    return int(v) if isinstance(v, str) and v.isascii() and v.isdigit() else None


def _activity(a, zone):
    """One summary as garmin.activity() takes it from the web, or None without an id, a start or a time."""
    utc = _time(a.get('startTimeGmt') or a.get('beginTimestamp'))
    number = _id(a.get('activityId'))
    if number is None or not utc or not _by(a.get('duration'), 1000):
        return None
    local = _time(a.get('startTimeLocal')) or utc.astimezone(zone)   # given as if it were UTC
    kind = a.get('activityType')
    kind = kind.get('typeKey') if isinstance(kind, dict) else kind
    text = lambda t: t.strftime('%Y-%m-%d %H:%M:%S')
    out = dict(activityId=number, activityType={'typeKey': str(kind or 'other')}, activityName=a.get('name'),
               startTimeGMT=text(utc), startTimeLocal=text(local),
               duration=_by(a['duration'], 1000), movingDuration=_by(a.get('movingDuration'), 1000),
               elapsedDuration=_by(a.get('elapsedDuration'), 1000), distance=_by(a.get('distance'), 100),
               elevationGain=_by(a.get('elevationGain'), 100), calories=_by(a.get('calories'), KCAL),
               averageHR=_number(a.get('avgHr')), maxHR=_number(a.get('maxHr')),
               **{k: _number(a.get(k)) for k in ('avgPower', 'normPower', 'intensityFactor', 'trainingStressScore', 'directWorkoutRpe', 'directWorkoutFeel')})
    return garmin.activity(out)


def _units_wrong(acts):
    """Why the units can't be the ones this reads, or None."""
    v = [a['distance_m'] / a['duration_s'] for a in acts if a.get('distance_m')]
    if v and not SLOWEST_MPS <= statistics.median(v) <= FASTEST_MPS:
        return (f"the activities' typical speed comes out at {statistics.median(v) * 3.6:.1f} km/h, so Garmin's export has other units than "
                'expected; nothing was imported')
    return None


def _night(r, zone):
    mins = {k: _by(r.get(f'{s}SleepSeconds'), 60) for k, s in (('deep_min', 'deep'), ('light_min', 'light'), ('rem_min', 'rem'))}
    total = sum(v or 0 for v in mins.values())
    if not r.get('calendarDate') or not total:
        return None
    start, end = (_time(r[k], zone) if r.get(k) else None for k in ('sleepStartTimestampGMT', 'sleepEndTimestampGMT'))
    row = dict(date=str(r['calendarDate'])[:10], total_min=total, awake_min=_by(r.get('awakeSleepSeconds'), 60), sleep_score=_number(_score(r)),
               respiration=_number(r.get('averageRespiration')), bedtime=start and start.strftime('%H:%M'), wake_time=end and end.strftime('%H:%M'), **mins)
    return {k: round(v, 1) if isinstance(v, float) else v for k, v in row.items() if v is not None}


def read(path, options, progress=None):
    try:
        with zipfile.ZipFile(path) as z:
            got = {k: [r for n in sorted(z.namelist()) if p.search(n) for r in _records(k, json.loads(unpack.member(z, n)))]
                   for k, p in PARTS.items()}
    except (*UNREADABLE, RecursionError) as e:
        return None, [f'could not be read: {e}'], []
    zone = activity_files.resolve_tz(options)   # bedtimes, and starts without a local time
    acts = {a['uid']: a for r in got['activities'] if (a := _activity(r, zone))}
    wrong = _units_wrong(acts.values()) if acts else 'none of its activities has a number, a start and a time: its layout is not the one expected'
    if wrong:
        return None, [wrong], []
    left = len(got['activities']) - len(acts)
    nights = {n['date']: n for r in got['sleep'] if (n := _night(r, zone))}
    rhr = {str(r['calendarDate'])[:10]: r['restingHeartRate'] for r in got['daily'] if r.get('calendarDate') and _number(r.get('restingHeartRate'))}
    warns = [f'{left} activities without a start or a time, or listed twice, were left out'] if left else []
    warns.append('A Garmin export gives summaries: connect a Garmin key for power curves, second-by-second data and HRV')
    return dict(schema=schema.CANONICAL_SCHEMA, activities=list(acts.values()), sleep=[nights[k] for k in sorted(nights)],
                rhr=[dict(date=k, resting_hr=rhr[k]) for k in sorted(rhr)],
                meta=dict(source=SOURCE, adapter=KEY, mode='incremental', fills_only=True, source_detail='Garmin account export',
                          pulled_at=datetime.fromtimestamp(os.path.getmtime(path)).isoformat(timespec='seconds'))), [], warns
