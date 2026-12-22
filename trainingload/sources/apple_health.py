"""Apple Health export adapter: the zip the Health app writes (profile picture -> Export All Health Data -> export.zip).

  tl ingest ~/Downloads/export.zip      (or drop it, or the apple_health_export folder it unzips to, in the inbox)

Apple Health has no web API: the export is the only way out, and it is one XML file (export.xml) holding every
record every app and device wrote to Health, often hundreds of MB to a few GB. It is read as a stream, never whole.
What is read (ADR 0038):
  - weigh-ins (BodyMass, BodyFatPercentage, BodyMassIndex) -> the weight dataset: every scale app that writes to
    Health (Withings, Renpho, Eufy, Fitbit, Garmin Connect, ...) and weights typed in by hand;
  - resting HR (RestingHeartRate, from an Apple Watch or another app) -> rhr;
  - sleep (SleepAnalysis segments: core, deep, REM, awake) -> sleep, one night per date;
  - workouts (Workout, with its statistics: average and max HR, distance, energy, power) -> activities.
HRV is not read: Health's HRV is SDNN, a different measure from the overnight RMSSD the readiness rules use.
Steps, heart-rate samples, routes (workout-routes/*.gpx: where you went), ECGs, clinical records (export_cda.xml,
clinical-records/), and the Me element (date of birth, sex, blood type) are never read, and trim() stores none of it.

Several apps often write the same thing to Health (a ride from Zwift, Strava and Garmin Connect; a weigh-in from the
scale's app and Garmin Connect). Workouts that overlap are one session: the one with the most data is kept. Resting HR
and sleep come, per date, from the app that recorded the most of them over all; weigh-ins from every app, with the
same weigh-in written twice counted once.

Times: Health writes each record's time with an offset (the phone's at export). A workout with a time zone in its
metadata (HKTimeZone) is placed in that zone. Workout uids are "apple_health:<UTC start, YYYYMMDDTHHMMSS>": Health's
export gives workouts no id, and two overlapping workouts are kept as one.
"""
import math, os, re, zipfile
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
# the scanner's warning about untrusted XML is answered in _parse: a document declaring entities is refused
from xml.parsers import expat   # nosec B407
from xml.sax.saxutils import quoteattr
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from trainingload.domain import schema
from trainingload.sources import activity_files
from trainingload.sources.strava_export import UNREADABLE, _FIXED_TIME, content_digest, stored_digest  # noqa: F401 - stored_digest is part of the trim interface (ADR 0016)

KEY = 'apple_health_export'
METHOD = 'export'
SOURCE = 'apple_health'
EXTENSIONS = ('.zip',)
EXPORT = 'export.xml'
TRIM_NOTE = 'export.xml cut down to weigh-ins, resting HR, sleep and workouts; no routes, ECGs, clinical records or profile (ADR 0038)'

HK = 'HKQuantityTypeIdentifier'
WEIGHT, FAT, BMI, RHR = f'{HK}BodyMass', f'{HK}BodyFatPercentage', f'{HK}BodyMassIndex', f'{HK}RestingHeartRate'
SLEEP = 'HKCategoryTypeIdentifierSleepAnalysis'
RECORDS = (WEIGHT, FAT, BMI, RHR, SLEEP)
RECORD_ATTRS = ('type', 'sourceName', 'unit', 'value', 'startDate', 'endDate')
WORKOUT_ATTRS = ('workoutActivityType', 'sourceName', 'startDate', 'endDate', 'duration', 'durationUnit',
                 'totalDistance', 'totalDistanceUnit', 'totalEnergyBurned', 'totalEnergyBurnedUnit')
STAT_ATTRS = ('type', 'average', 'maximum', 'sum', 'unit')
META_KEYS = ('HKIndoorWorkout', 'HKTimeZone', 'HKElevationAscended', 'HKSwimmingLocationType')

SPORTS = {'Running': 'run', 'Cycling': 'ride', 'Walking': 'walk', 'Hiking': 'hike', 'Swimming': 'swim',
          'Rowing': 'row', 'Yoga': 'yoga', 'Pilates': 'pilates', 'Elliptical': 'elliptical', 'Climbing': 'climb',
          'TraditionalStrengthTraining': 'strength', 'FunctionalStrengthTraining': 'strength',
          'CoreTraining': 'strength', 'HighIntensityIntervalTraining': 'strength', 'CrossTraining': 'strength',
          'CrossCountrySkiing': 'nordic_ski', 'DownhillSkiing': 'alpine_ski', 'Snowboarding': 'alpine_ski',
          'SnowSports': 'alpine_ski', 'Tennis': 'racket', 'Squash': 'racket', 'Badminton': 'racket',
          'TableTennis': 'racket', 'Racquetball': 'racket', 'Stairs': 'elliptical',
          'StairClimbing': 'elliptical', 'StepTraining': 'elliptical', 'Barre': 'pilates', 'Pickleball': 'racket', 'MindAndBody': 'yoga', 'Flexibility': 'yoga',
          'Cooldown': 'other', 'Other': 'other', 'WheelchairRunPace': 'run',
          # hard sports without a canonical name: scored from heart rate, where "other" would cap them as light
          'HandCycling': 'ride', 'MixedCardio': 'unknown', 'Hockey': 'unknown', 'Soccer': 'unknown', 'Basketball': 'unknown'}
NAMES = {'TraditionalStrengthTraining': 'Strength training', 'FunctionalStrengthTraining': 'Functional strength',
         'HighIntensityIntervalTraining': 'HIIT', 'CrossCountrySkiing': 'Cross-country skiing',
         'DownhillSkiing': 'Downhill skiing', 'MixedCardio': 'Mixed cardio', 'MindAndBody': 'Mind and body'}
ASLEEP = {'HKCategoryValueSleepAnalysisAsleepCore': 'light_min', 'HKCategoryValueSleepAnalysisAsleepDeep': 'deep_min',
          'HKCategoryValueSleepAnalysisAsleepREM': 'rem_min', 'HKCategoryValueSleepAnalysisAsleepUnspecified': None,
          'HKCategoryValueSleepAnalysisAsleep': None}
AWAKE = 'HKCategoryValueSleepAnalysisAwake'
SLEEP_GAP = timedelta(minutes=90)   # segments closer than this are one night
MIN_NIGHT = timedelta(hours=3)      # shorter sleeps are naps: not a night
OVERLAP = 0.8                       # workouts overlapping by this share of the shorter are one session
MASS = {'kg': 1.0, 'g': 0.001, 'lb': 0.45359237, 'st': 6.35029318}
DIST = {'m': 1.0, 'km': 1000.0, 'mi': 1609.344, 'yd': 0.9144, 'ft': 0.3048}
ENERGY = {'kcal': 1.0, 'Cal': 1.0, 'cal': 0.001, 'kJ': 1 / 4.184, 'J': 1 / 4184}
SECONDS = {'s': 1.0, 'min': 60.0, 'hr': 3600.0, 'h': 3600.0}


class _Refused(ValueError):
    pass


# ---------------------------------------------------------------- finding and storing the export
def _name(n):
    return n.rsplit('/', 1)[-1]


def is_export_folder(path):
    """The folder the export unzips to (apple_health_export/): export.xml at its top, a HealthData document."""
    p = os.path.join(path, EXPORT)
    if not (os.path.isdir(path) and os.path.isfile(p)):
        return False
    with open(p, 'rb') as f:
        return b'<HealthData' in f.read(4096)


def claims(path):
    """True for an Apple Health export zip, or a stored trimmed one: it holds export.xml (a HealthData document)."""
    try:
        with zipfile.ZipFile(path) as z:
            m = next((n for n in z.namelist() if _name(n) == EXPORT), None)
            if m is None:
                return False
            with z.open(m) as f:
                return b'<HealthData' in f.read(4096)
    except (zipfile.BadZipFile, OSError, RuntimeError):
        return False


@contextmanager
def _export(src):
    """(binary stream of export.xml, its size in bytes, mtime) for a zip or an unzipped export folder."""
    if os.path.isdir(src):
        p = os.path.join(src, EXPORT)
        with open(p, 'rb') as f:
            yield f, os.path.getsize(p), os.path.getmtime(p), len(os.listdir(src))
        return
    try:
        z = zipfile.ZipFile(src)
    except (zipfile.BadZipFile, OSError) as e:
        raise ValueError(f'not a zip file: {e}')
    with z:
        names = z.namelist()
        # the export itself, not export_cda.xml (clinical documents)
        m = min((n for n in names if _name(n) == EXPORT), key=len, default=None)
        if m is None:
            raise ValueError(f'no {EXPORT}: is this an Apple Health export?')
        with z.open(m) as f:
            yield f, z.getinfo(m).file_size, os.path.getmtime(src), len(names)


class _Counted:
    """A stream that reports how far it has been read (progress through a large export)."""

    def __init__(self, f, total, progress):
        self.f, self.total, self.done, self.progress = f, total, 0, progress

    def read(self, n=-1):
        b = self.f.read(n)
        self.done += len(b)
        if self.progress and self.total:
            self.progress(min(self.done, self.total), self.total)
        return b


def _parse(stream, on_record, on_workout):
    """Stream export.xml: on_record(attrs) for each top-level Record of a type in RECORDS, on_workout(attrs, stats,
    meta) for each Workout. Records nested in a Correlation (blood pressure, food) are not top-level and not read.
    Returns the HealthData attributes and the ExportDate value. A document declaring entities is refused."""
    p = expat.ParserCreate()
    state = dict(depth=0, workout=None, root={}, exported=None)

    def refuse(*_):
        raise _Refused('declares entities, which an Apple Health export never does; not read')

    def start(tag, attrs):
        state['depth'] += 1
        d = state['depth']
        if d == 1:
            state['root'] = attrs
        elif d == 2:
            if tag == 'Record' and attrs.get('type') in RECORDS:
                on_record(attrs)
            elif tag == 'Workout':
                state['workout'] = (attrs, [], {})
            elif tag == 'ExportDate':
                state['exported'] = attrs.get('value')
        elif d == 3 and state['workout'] is not None:
            if tag == 'WorkoutStatistics':
                state['workout'][1].append(attrs)
            elif tag == 'MetadataEntry' and attrs.get('key') in META_KEYS:
                state['workout'][2][attrs['key']] = attrs.get('value')

    def end(tag):
        if state['depth'] == 2 and tag == 'Workout' and state['workout'] is not None:
            on_workout(*state['workout'])
            state['workout'] = None
        state['depth'] -= 1

    p.EntityDeclHandler = refuse
    p.StartElementHandler, p.EndElementHandler = start, end
    p.buffer_text = True
    try:
        p.ParseFile(stream)
    except expat.ExpatError as e:
        raise ValueError(f'{EXPORT} is not readable XML ({e})')
    return state['root'], state['exported']


def _attrs(attrs, keys):
    return ''.join(f' {k}={quoteattr(str(attrs[k]))}' for k in keys if attrs.get(k) not in (None, ''))


def trim(src, dest):
    """Write export.xml cut down to what read() uses (RECORDS, workouts with their statistics and META_KEYS) to dest,
    a zip, the same bytes every time. Returns {kept, left_out, unreadable, content_sha256}."""
    out = []

    def record(a):
        out.append(f' <Record{_attrs(a, RECORD_ATTRS)}/>\n')

    def workout(a, stats, meta):
        kids = [f'  <WorkoutStatistics{_attrs(s, STAT_ATTRS)}/>\n' for s in stats]
        kids += [f'  <MetadataEntry{_attrs(dict(key=k, value=v), ("key", "value"))}/>\n' for k, v in sorted(meta.items())]
        out.append(f' <Workout{_attrs(a, WORKOUT_ATTRS)}>\n' + ''.join(kids) + ' </Workout>\n')

    try:
        with _export(src) as (f, _, mtime, n):
            root, exported = _parse(f, record, workout)
    except UNREADABLE as e:
        raise ValueError(f'{EXPORT} could not be read: {e}')
    head = f'<?xml version="1.0" encoding="UTF-8"?>\n<HealthData{_attrs(root, ("locale",))}>\n'
    head += f' <ExportDate{_attrs(dict(value=exported), ("value",))}/>\n' if exported else ''
    data = (head + ''.join(out) + '</HealthData>\n').encode('utf-8')
    with zipfile.ZipFile(dest, 'w') as z:
        info = zipfile.ZipInfo(EXPORT, date_time=_FIXED_TIME)
        info.create_system, info.external_attr, info.compress_type = 3, 0o644 << 16, zipfile.ZIP_DEFLATED
        z.writestr(info, data, compresslevel=6)
    os.utime(dest, (mtime, mtime))
    return dict(kept=1, left_out=max(n - 1, 0), unreadable=[], content_sha256=content_digest([(EXPORT, data)]))


# ---------------------------------------------------------------- reading
def _t(s):
    try:
        return datetime.strptime((s or '').strip(), '%Y-%m-%d %H:%M:%S %z')
    except ValueError:
        return None


def _f(s):
    try:
        v = float(s)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(v) else v


def _scaled(value, unit, table):
    v, k = _f(value), table.get((unit or '').strip())
    return v * k if v is not None and k is not None else None


def _local(t, zone=None, home=None):
    """A time in the workout's own zone if Health recorded one, else in the athlete's (home, the "tz" option), else in
    the offset the export gives (the phone's when it was exported, which may be a trip's)."""
    if zone:
        try:
            return t.astimezone(ZoneInfo(zone))
        except (ZoneInfoNotFoundError, ValueError):
            pass
    return t.astimezone(home) if home else t


def _primary(by_app):
    """The app with the most dates, then the rest: the order to take a date's value from."""
    return sorted(by_app, key=lambda a: (-len(by_app[a]), a))


def weight_rows(records):
    """[(time, kind, value)] of weigh-ins, body fat and BMI -> weight rows, one per local date."""
    days = {}
    for t, kind, v in sorted(records, key=lambda r: r[0]):
        days.setdefault(t.strftime('%Y-%m-%d'), []).append((t, kind, v))
    rows = []
    for day, rs in sorted(days.items()):
        seen, kg = set(), []
        for t, kind, v in rs:
            if kind == 'kg':
                k = (t.strftime('%H:%M'), round(v, 1))   # the same weigh-in written by two apps counts once
                if k not in seen:
                    seen.add(k)
                    kg.append(v)
        if not kg:
            continue
        last = lambda kind, rs=rs: next((v for _, k, v in reversed(rs) if k == kind), None)
        rows.append({k: v for k, v in dict(date=day, weight_kg=round(kg[-1], 2), min_kg=round(min(kg), 2),
                                           max_kg=round(max(kg), 2), entries=len(kg), bmi=last('bmi'),
                                           body_fat_pct=last('fat')).items() if v is not None})
    return rows


def _minutes(segments):
    """Minutes covered by [(start, end, value)]: time two segments share counts once (one app can write a night twice)."""
    total, upto = timedelta(), None
    for b, e, _ in sorted(segments, key=lambda s: s[:2]):
        b = b if upto is None else max(b, upto)
        if e > b:
            total += e - b
            upto = e
    return total.total_seconds() / 60


def sleep_nights(segments):
    """{app: [(start, end, value)]} -> sleep rows: per app, segments closer than SLEEP_GAP make a night, dated by the
    morning it ended; naps (under MIN_NIGHT asleep) are left out; each date from the primary app that has it."""
    nights = {}
    for app, segs in segments.items():
        segs = sorted(s for s in segs if s[2] in ASLEEP or s[2] == AWAKE)
        cur = []
        for s in segs + [None]:
            if cur and (s is None or s[0] - max(e for _, e, _ in cur) > SLEEP_GAP):
                asleep = [x for x in cur if x[2] in ASLEEP]
                if asleep and _minutes(asleep) >= MIN_NIGHT.total_seconds() / 60:
                    mins = lambda xs: round(_minutes(xs))
                    row = dict(date=max(e for _, e, _ in asleep).strftime('%Y-%m-%d'), total_min=mins(asleep),
                               awake_min=mins([x for x in cur if x[2] == AWAKE]),
                               bedtime=min(b for b, _, _ in asleep).strftime('%H:%M'),
                               wake_time=max(e for _, e, _ in asleep).strftime('%H:%M'))
                    for v, col in ASLEEP.items():
                        if col and any(x[2] == v for x in asleep):
                            row[col] = row.get(col, 0) + mins([x for x in asleep if x[2] == v])
                    best = nights.setdefault(app, {}).get(row['date'])
                    if best is None or row['total_min'] > best['total_min']:
                        nights[app][row['date']] = row
                cur = []
            if s is not None:
                cur.append(s)
    out = {}
    for app in _primary(nights):
        for d, row in nights[app].items():
            out.setdefault(d, row)
    return [out[d] for d in sorted(out)]


def rhr_rows(values):
    """{app: {date: bpm}} -> rows, each date from the primary app that has it."""
    out = {}
    for app in _primary(values):
        for d, v in values[app].items():
            out.setdefault(d, dict(date=d, resting_hr=v))
    return [out[d] for d in sorted(out)]


def workout(a, stats, meta, home=None):
    """One Workout element -> a canonical activity (without uid), or None if it has no usable times. home: the zone
    for a workout Health gives none."""
    start, end = _t(a.get('startDate')), _t(a.get('endDate'))
    if not start or not end or end <= start:
        return None
    raw = (a.get('workoutActivityType') or '').replace('HKWorkoutActivityType', '')
    sport = SPORTS.get(raw, 'unknown')
    indoor = str(meta.get('HKIndoorWorkout', '')).strip() in ('1', 'true')
    if sport == 'ride' and indoor:
        sport = 'indoor_ride'
    elif sport == 'run' and indoor:
        sport = 'treadmill_run'
    elif sport == 'swim' and str(meta.get('HKSwimmingLocationType', '')).strip() == '2':
        sport = 'open_water_swim'
    st = {s.get('type', '').replace(HK, ''): s for s in stats}
    hr = st.get('HeartRate') or {}
    dist = next((st[k] for k in st if k.startswith('Distance')), None)
    power = st.get('CyclingPower') or st.get('RunningPower') or {}
    energy = st.get('ActiveEnergyBurned') or {}
    elev = re.fullmatch(r'\s*([\d.]+)\s*(cm|m|ft)\s*', str(meta.get('HKElevationAscended') or ''))
    local = _local(start, meta.get('HKTimeZone'), home)
    out = dict(
        start_local=local.strftime('%Y-%m-%d %H:%M:%S'),
        start_utc=start.astimezone(timezone.utc).strftime('%Y-%m-%d %H:%M:%S'),
        sport=sport, sport_raw=raw, name=NAMES.get(raw, re.sub(r'(?<=[a-z])(?=[A-Z])', ' ', raw).capitalize() or 'Workout'),
        duration_s=float((end - start).total_seconds()),
        moving_s=_scaled(a.get('duration'), a.get('durationUnit') or 'min', SECONDS),
        distance_m=_scaled(dist.get('sum'), dist.get('unit'), DIST) if dist else
        _scaled(a.get('totalDistance'), a.get('totalDistanceUnit'), DIST),
        avg_hr=_f(hr.get('average')), max_hr=_f(hr.get('maximum')), avg_power_w=_f(power.get('average')),
        calories=_scaled(energy.get('sum'), energy.get('unit'), ENERGY) if energy else
        _scaled(a.get('totalEnergyBurned'), a.get('totalEnergyBurnedUnit'), ENERGY),
        elev_gain_m=float(elev.group(1)) * {'cm': 0.01, 'm': 1.0, 'ft': 0.3048}[elev.group(2)] if elev else None)
    if out['distance_m'] == 0:
        out['distance_m'] = None
    return {k: (round(v, 1) if isinstance(v, float) and k != 'duration_s' else v)
            for k, v in out.items() if v not in (None, '')}


def _overlap(a, b):
    """Whether two (start, end) spans are one session."""
    shared = min(a[1], b[1]) - max(a[0], b[0])
    return shared > timedelta() and shared >= OVERLAP * min(a[1] - a[0], b[1] - b[0])


def one_per_session(acts):
    """Workouts several apps wrote for one session -> the one with the most data (then the longest, then by app).
    Returns (kept, how many were dropped)."""
    rank = lambda a: (-len(a), -a['duration_s'], a.get('_app', ''))
    kept, by_day = [], {}   # the spans kept, under each day they touch: only those can overlap
    for a in sorted(acts, key=rank):
        start = datetime.fromisoformat(a['start_utc'])
        span = start, start + timedelta(seconds=a['duration_s'])
        days = [start.date() + timedelta(days=i) for i in range((span[1].date() - start.date()).days + 1)]
        if not any(_overlap(span, k) for d in days for k in by_day.get(d, ())):
            kept.append(a)
            for d in days:
                by_day.setdefault(d, []).append(span)
    return sorted(kept, key=lambda a: a['start_utc']), len(acts) - len(kept)


def read(path, options, progress=None):
    weights, rhr, sleep, acts = [], {}, {}, []
    # Health writes each time in the phone's offset at export: in the athlete's zone instead (the "tz" option, with
    # trips), so a night at home exported on a trip is still dated at home
    home = activity_files.resolve_tz(options) if (options or {}).get('tz') else None

    def at(s):
        t = _t(s)
        return t.astimezone(home) if t and home else t

    def record(a):
        typ, app, t = a.get('type'), a.get('sourceName') or '?', at(a.get('startDate'))
        if t is None:
            return
        if typ == WEIGHT:
            kg = _scaled(a.get('value'), a.get('unit'), MASS)
            if kg and 20 <= kg <= 400:
                weights.append((t, 'kg', kg))
        elif typ == FAT and _f(a.get('value')) is not None:
            v = _f(a['value'])
            weights.append((t, 'fat', round(v * 100 if v <= 1 else v, 1)))   # Health stores a fraction
        elif typ == BMI and _f(a.get('value')):
            weights.append((t, 'bmi', round(_f(a['value']), 1)))
        elif typ == RHR and _f(a.get('value')):
            rhr.setdefault(app, {})[t.strftime('%Y-%m-%d')] = round(_f(a['value']))   # the day's last
        elif typ == SLEEP:
            e = at(a.get('endDate'))
            if e and e > t:
                sleep.setdefault(app, []).append((t, e, a.get('value')))

    def on_workout(a, stats, meta):
        w = workout(a, stats, meta, home)
        if w:
            acts.append(dict(w, _app=a.get('sourceName') or ''))

    try:
        with _export(path) as (f, size, mtime, _):
            _, exported = _parse(_Counted(f, size, progress), record, on_workout)
    except (ValueError, *UNREADABLE) as e:
        return None, [str(e)], []
    kept, dropped = one_per_session(acts)
    for a in kept:
        a.pop('_app', None)
        sid = a['start_utc'].replace('-', '').replace(':', '').replace(' ', 'T')
        a.update(uid=f'{SOURCE}:{sid}', source=SOURCE, source_id=sid)
    t = _t(exported)
    pulled = t.astimezone().replace(tzinfo=None) if t else datetime.fromtimestamp(mtime)
    warns = ['HRV is not read from Apple Health: it is SDNN, a different measure from the overnight RMSSD the '
             'readiness rules use']
    if dropped:
        warns.append(f'{dropped} workouts that another app also wrote to Health were read once')
    bundle = dict(schema=schema.CANONICAL_SCHEMA,
                  meta=dict(source=SOURCE, adapter=KEY, mode='full', source_detail='Apple Health export',
                            pulled_at=pulled.isoformat(timespec='seconds')),
                  activities=kept, weight=weight_rows(weights), rhr=rhr_rows(rhr), sleep=sleep_nights(sleep))
    return bundle, [], warns
