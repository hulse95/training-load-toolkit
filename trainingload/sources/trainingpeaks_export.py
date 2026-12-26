"""TrainingPeaks workout summary: the CSV (or the zip it comes in) from Settings -> Export Data -> Workout Summary.

  tl ingest ~/Downloads/WorkoutExport.zip      (or drop it in the inbox, or Import on the dashboard)

One row per workout, planned ones included: only those done (with a time) are read. The file gives the day but no time
of day, nor an id: a session's is made from its day, sport, length and distance, and a newer export replaces every day it covers
(meta activity_days), so one deleted or edited there doesn't stay. Sessions are marked day_only and stand at noon; one another source also has counts once (combine.match_day_only,
ADR 0105). An export covers a year at most: bring in one per year.

TSS counts as the source's own only with average power, as TrainingPeaks also gives a TSS from heart rate or pace. Rpe and
Feeling become rated_effort and rated_feel. The CSV's scales aren't documented: Feeling is taken to run from 1 (strong) to 9
(weak), as in TrainingPeaks' API.

trim() is what gets stored: the columns read, for workouts done. No comments, descriptions or plans.
"""
import collections, csv, hashlib, io, math, os, re, zipfile
from datetime import datetime

from trainingload.domain import ratings, schema
from trainingload.platform import unpack
from trainingload.sources.strava_export import _FIXED_TIME, UNREADABLE, content_digest, stored_digest  # noqa: F401 - stored_digest is part of the trim interface (ADR 0016)

KEY = 'trainingpeaks_export'
METHOD = 'export'
SOURCE = 'trainingpeaks'
EXTENSIONS = ('.csv', '.zip')
STORED = 'workouts.csv'
NEED = ('WorkoutDay', 'WorkoutType', 'TimeTotalInHours')
KEEP = ('Title', 'WorkoutType', 'WorkoutDay', 'TimeTotalInHours', 'DistanceInMeters', 'PowerAverage', 'HeartRateAverage',
        'HeartRateMax', 'Energy', 'IF', 'TSS', 'Rpe', 'Feeling')
TRIM_NOTE = 'the columns the analysis reads, of workouts done; no comments, descriptions or planned workouts (ADR 0105)'
HEAD = 8192   # enough of a file to hold its header row
SPORTS = {'bike': 'ride', 'mountain bike': 'mtb_ride', 'mtb': 'mtb_ride', 'run': 'run', 'swim': 'swim', 'walk': 'walk',
          'strength': 'strength', 'rowing': 'row', 'xc-ski': 'nordic_ski', 'crosstrain': 'elliptical', 'x-train': 'elliptical',
          'brick': 'unknown', 'custom': 'unknown', 'other': 'other'}
REST = ('day off', 'dayoff')


def _text(data):
    return data.decode('utf-8-sig', 'replace')


def _separator(text):
    line = text.split('\n', 1)[0]
    return max(',;\t', key=line.count)


def _is_summary(data):
    head = _text(data)
    names = next(csv.reader(io.StringIO(head), delimiter=_separator(head)), [])
    return all(c in [n.strip() for n in names] for c in NEED)


def _tables(z):
    """The members of a zip that are a workout summary."""
    out = []
    for n in z.namelist():
        if n.lower().endswith('.csv') and '__MACOSX' not in n:
            with z.open(n) as f:
                if _is_summary(f.read(HEAD)):
                    out.append(n)
    return sorted(out)


def claims(path):
    try:
        if path.lower().endswith('.csv'):
            with open(path, 'rb') as f:
                return _is_summary(f.read(HEAD))
        with zipfile.ZipFile(path) as z:
            return bool(_tables(z))
    except (*UNREADABLE, csv.Error):
        return False


def _load(path):
    """Every row of the summary, or summaries, in the file. Raises ValueError where there is none."""
    try:
        if zipfile.is_zipfile(path):
            with zipfile.ZipFile(path) as z:
                texts = [_text(unpack.member(z, n)) for n in _tables(z)]
        else:
            with open(path, 'rb') as f:
                texts = [_text(f.read())]
        tables = [[{(k or '').strip(): v for k, v in r.items()} for r in csv.DictReader(io.StringIO(t), delimiter=_separator(t))] for t in texts]
    except (*UNREADABLE, csv.Error) as e:
        raise ValueError(f'could not be read: {e}') from None
    rows, had = [], collections.Counter()   # two exports can cover the same weeks: a workout in both is one
    for table in tables:
        here = collections.Counter()
        for r in table:
            what = tuple(r.get(c) for c in KEEP)
            here[what] += 1
            if here[what] > had[what]:
                had[what] += 1
                rows.append(r)
    if not texts or (rows and any(c not in rows[0] for c in NEED)):
        raise ValueError(f"no workout summary with the columns {', '.join(NEED)}: is this TrainingPeaks' Workout Summary export?")
    return rows


def _num(s):
    s = (s or '').strip().replace(' ', '')
    if ',' in s:   # 1,5 in some languages
        s = s.replace(',', '.') if '.' not in s and s.count(',') == 1 else s.replace(',', '')
    try:
        return float(s) if math.isfinite(float(s)) else None
    except ValueError:
        return None


def _done(r):
    return (_num(r.get('TimeTotalInHours')) or 0) > 0 and (r.get('WorkoutType') or '').strip().lower() not in REST


def trim(src, dest):
    """Write the workouts done, in KEEP's columns, to dest, a zip: the same bytes every time. Returns {kept, left_out, unreadable,
    content_sha256}."""
    rows = _load(src)
    done = [r for r in rows if _done(r)]
    text = io.StringIO()
    w = csv.DictWriter(text, KEEP, extrasaction='ignore', restval='', lineterminator='\n')
    w.writeheader()
    w.writerows(done)
    data = text.getvalue().encode('utf-8')
    with zipfile.ZipFile(dest, 'w') as z:
        info = zipfile.ZipInfo(STORED, date_time=_FIXED_TIME)
        info.create_system, info.external_attr, info.compress_type = 3, 0o644 << 16, zipfile.ZIP_DEFLATED
        z.writestr(info, data, compresslevel=6)
    mtime = os.path.getmtime(src)
    os.utime(dest, (mtime, mtime))
    return dict(kept=len(done), left_out=len(rows) - len(done), unreadable=[], content_sha256=content_digest([(STORED, data)]))


def _day(s):
    try:
        return datetime.strptime((s or '').strip()[:10], '%Y-%m-%d').strftime('%Y-%m-%d')
    except ValueError:
        return None


def _kind(r, day):
    """What tells a workout from the day's others: no title or rating, which are often edited."""
    made = '|'.join(str(round(_num(r.get(c)) or 0, 2)) for c in ('TimeTotalInHours', 'DistanceInMeters'))
    sport = re.sub(r'[^a-z0-9]+', '-', (r.get('WorkoutType') or '').lower()).strip('-') or 'workout'
    return f"{day.replace('-', '')}-{sport}-{hashlib.sha256(made.encode()).hexdigest()[:8]}"


def _activity(r, day, sid):
    raw = (r.get('WorkoutType') or '').strip()
    power = _num(r.get('PowerAverage'))
    a = dict(uid=f'{SOURCE}:{sid}', source=SOURCE, source_id=sid, start_local=f'{day} 12:00:00', day_only=True,
             sport=SPORTS.get(raw.lower(), 'unknown'), sport_raw=raw, name=(r.get('Title') or '').strip() or raw or 'Workout',
             duration_s=round(_num(r['TimeTotalInHours']) * 3600, 1), distance_m=_num(r.get('DistanceInMeters')),
             avg_hr=_num(r.get('HeartRateAverage')), max_hr=_num(r.get('HeartRateMax')), avg_power_w=power,
             vendor_tss=_num(r.get('TSS')) if power else None, intensity_factor=_num(r.get('IF')) if power else None,
             **ratings.convert('trainingpeaks', _num(r.get('Rpe')), _num(r.get('Feeling'))))
    return {k: v for k, v in a.items() if v not in (None, '', 0)}


def read(path, options, progress=None):
    try:
        rows = [r for r in _load(path) if _done(r)]
    except ValueError as e:
        return None, [str(e)], []
    acts, undated, nth = [], 0, collections.Counter()
    for r in rows:
        day = _day(r.get('WorkoutDay'))
        if not day:
            undated += 1
            continue
        sid = _kind(r, day)
        nth[sid] += 1
        acts.append(_activity(r, day, sid if nth[sid] == 1 else f'{sid}-{nth[sid]}'))
    if undated and not acts:
        return None, ['WorkoutDay is not a date like 2026-05-31 in any row'], []
    warns = [f'{undated} workout(s) without a readable WorkoutDay were left out'] if undated else []
    if acts:
        warns.append('TrainingPeaks gives the day of a workout, not its time: one another source also has is matched by day, sport and length')
    days = [a['start_local'][:10] for a in acts]
    return dict(schema=schema.CANONICAL_SCHEMA, activities=acts,
                meta=dict(source=SOURCE, adapter=KEY, mode='incremental', since=min(days, default=None),
                          activity_days=[min(days), max(days)] if days else None,
                          source_detail='TrainingPeaks workout summary export',
                          pulled_at=datetime.fromtimestamp(os.path.getmtime(path)).isoformat(timespec='seconds'))), [], warns
