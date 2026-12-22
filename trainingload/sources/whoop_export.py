"""WHOOP data-export adapter: the zip WHOOP emails after App Settings -> Data Export (my_whoop_data_<date>.zip).

  tl ingest ~/Downloads/my_whoop_data_<date>.zip      (or drop it, or the folder it unzips to, in the inbox)

Reads physiological_cycles.csv (one row per WHOOP day: the night's resting HR, HRV and sleep) and workouts.csv
(start, end, sport, average and max HR, calories). WHOOP has no per-second heart rate in its export, so workouts
carry summaries only. Times in the export are local, with the offset in "Cycle timezone" (UTCZ, UTC+01:00).

Daily rows are dated by the morning the night ended (Wake onset), as Garmin dates them. HRV is WHOOP's (RMSSD in
the last slow-wave sleep), which reads differently from Garmin's overnight average: keep one source for HRV per
period (config.json -> source_priority). WHOOP's "sleep performance" (sleep against need) is not a sleep score, so
sleep_score is left empty. Workout uids are "whoop:<UTC start, YYYYMMDDTHHMMSS>": WHOOP gives workouts no id.

trim() is what gets stored (ADR 0016): physiological_cycles.csv and workouts.csv. journal_entries.csv (your answers
to WHOOP's journal questions) and sleeps.csv (the same nights again, plus naps) never reach extracts/.
"""
import csv, io, os, re, zipfile
from contextlib import contextmanager
from datetime import datetime, timedelta

from trainingload.domain import schema
from trainingload.platform import unpack
from trainingload.sources import strava_sports
from trainingload.sources.strava_export import UNREADABLE, _FIXED_TIME, content_digest, stored_digest  # noqa: F401 - stored_digest is part of the trim interface (ADR 0016)

KEY = 'whoop_export'
METHOD = 'export'   # how the data was got; part of the extract folder's name
SOURCE = 'whoop'
EXTENSIONS = ('.zip',)
CYCLES, WORKOUTS = 'physiological_cycles.csv', 'workouts.csv'
KEEP = (CYCLES, WORKOUTS)
TRIM_NOTE = 'physiological_cycles.csv and workouts.csv; no journal entries (ADR 0016)'
SPORTS = {'cycling': 'ride', 'running': 'run', 'walking': 'walk', 'hiking': 'hike', 'swimming': 'swim',
          'activity': 'other', 'functional fitness': 'strength', 'weightlifting': 'strength', 'squash': 'racket',
          'tennis': 'racket', 'rowing': 'row', 'yoga': 'yoga', 'skiing': 'alpine_ski', 'snowboarding': 'alpine_ski',
          'mountain biking': 'mtb_ride', 'spin': 'indoor_ride', 'stationary bike': 'indoor_ride',
          # WHOOP's own names for variants (its developer docs' sport list); names Strava shares are found there
          'assault bike': 'indoor_ride', 'hiking/rucking': 'hike', 'dog walking': 'walk', 'stroller walking': 'walk',
          'stroller jogging': 'run', 'obstacle course racing': 'trail_run', 'cross country skiing': 'nordic_ski',
          'powerlifting': 'strength', 'strength trainer': 'strength', 'hiit': 'strength', 'f45 training': 'strength',
          'stairmaster': 'elliptical', 'stadium steps': 'elliptical', 'paddle tennis': 'racket', 'hot yoga': 'yoga',
          'stretching': 'yoga', 'barre': 'pilates', 'barre3': 'pilates', 'meditation': 'breathwork'}


def _name(n):
    return n.rsplit('/', 1)[-1].lower()


def is_export_folder(path):
    """An unzipped WHOOP export: a folder with physiological_cycles.csv at its top."""
    return os.path.isdir(path) and os.path.isfile(os.path.join(path, CYCLES))


def claims(path):
    """True for a WHOOP export zip (it holds physiological_cycles.csv); other zips are another adapter's."""
    try:
        with zipfile.ZipFile(path) as z:
            return any(_name(n) == CYCLES for n in z.namelist())
    except (zipfile.BadZipFile, OSError):
        return False


@contextmanager
def _members(src):
    if os.path.isdir(src):
        names = [n for n in os.listdir(src) if os.path.isfile(os.path.join(src, n))]

        def read_(n):
            with open(os.path.join(src, n), 'rb') as f:
                return f.read()
        yield names, read_, os.path.getmtime(os.path.join(src, CYCLES))
        return
    try:
        z = zipfile.ZipFile(src)
    except (zipfile.BadZipFile, OSError) as e:
        raise ValueError(f'not a zip file: {e}')
    with z:
        yield z.namelist(), lambda n: unpack.member(z, n), os.path.getmtime(src)


def trim(src, dest):
    """Write physiological_cycles.csv and workouts.csv of a WHOOP export (zip or folder) to dest, a zip, the same
    bytes every time. Returns {kept, left_out, unreadable, content_sha256}."""
    with _members(src) as (names, read_, mtime):
        found = {_name(n): n for n in names if _name(n) in KEEP}
        if CYCLES not in found:
            raise ValueError(f'no {CYCLES}: is this a WHOOP data export?')
        entries = []
        for k in KEEP:
            if k in found:
                try:
                    entries.append((k, read_(found[k])))
                except UNREADABLE as e:
                    raise ValueError(f'{k} could not be read: {e}')
    with zipfile.ZipFile(dest, 'w') as z:
        for name, data in entries:
            info = zipfile.ZipInfo(name, date_time=_FIXED_TIME)
            info.create_system, info.external_attr, info.compress_type = 3, 0o644 << 16, zipfile.ZIP_DEFLATED
            z.writestr(info, data, compresslevel=6)
    os.utime(dest, (mtime, mtime))
    return dict(kept=len(entries), left_out=len(names) - len(entries), unreadable=[],
                content_sha256=content_digest(entries))


def _offset(tz):
    """'UTCZ' -> 0, 'UTC+01:00' -> +1 h, 'UTC-05:30' -> -5.5 h; None if unreadable."""
    if tz in ('UTCZ', 'UTC', 'Z'):
        return timedelta(0)
    m = re.fullmatch(r'UTC([+-])(\d\d):?(\d\d)', tz or '')
    if not m:
        return None
    d = timedelta(hours=int(m.group(2)), minutes=int(m.group(3)))
    return d if m.group(1) == '+' else -d


def _t(s):
    try:
        return datetime.strptime((s or '').strip()[:19], '%Y-%m-%d %H:%M:%S')
    except ValueError:
        return None


def _f(s):
    try:
        return float(s) if s not in (None, '') else None
    except ValueError:
        return None


def _rows(z, name):
    m = next((n for n in z.namelist() if _name(n) == name), None)
    return list(csv.DictReader(io.StringIO(unpack.member(z, m).decode('utf-8-sig')))) if m else None


def read(path, options, progress=None):
    try:
        z = zipfile.ZipFile(path)
    except zipfile.BadZipFile as e:
        return None, [f'not a zip file: {e}'], []
    with z:
        return _read(z, path, progress)


def _read(z, path, progress):
    cycles, workouts = _rows(z, CYCLES), _rows(z, WORKOUTS) or []
    if cycles is None:
        return None, [f'no {CYCLES}: is this a WHOOP data export?'], []
    need = [c for c in ('Cycle timezone', 'Wake onset', 'Resting heart rate (bpm)', 'Heart rate variability (ms)')
            if cycles and c not in cycles[0]]
    if need:
        return None, [f'{CYCLES} lacks columns {need}'], []
    warns, hrv, rhr, sleep, seen, no_tz = [], [], [], [], set(), 0
    for i, r in enumerate(cycles, 1):
        if progress:
            progress(i, len(cycles) + len(workouts))
        wake = _t(r.get('Wake onset'))
        if not wake:
            continue   # a day without a night (the watch was off): nothing to date it by
        d = wake.strftime('%Y-%m-%d')
        if d in seen:
            continue
        seen.add(d)
        if _f(r.get('Heart rate variability (ms)')):
            hrv.append(dict(date=d, last_night_avg=_f(r['Heart rate variability (ms)'])))
        if _f(r.get('Resting heart rate (bpm)')):
            rhr.append(dict(date=d, resting_hr=_f(r['Resting heart rate (bpm)'])))
        if _f(r.get('Asleep duration (min)')):
            onset = _t(r.get('Sleep onset'))
            sleep.append(dict(date=d, total_min=_f(r['Asleep duration (min)']),
                              deep_min=_f(r.get('Deep (SWS) duration (min)')), light_min=_f(r.get('Light sleep duration (min)')),
                              rem_min=_f(r.get('REM duration (min)')), awake_min=_f(r.get('Awake duration (min)')),
                              need_min=_f(r.get('Sleep need (min)')), respiration=_f(r.get('Respiratory rate (rpm)')),
                              bedtime=onset.strftime('%H:%M') if onset else '', wake_time=wake.strftime('%H:%M')))
    acts = []
    for i, r in enumerate(workouts, len(cycles) + 1):
        if progress:
            progress(i, len(cycles) + len(workouts))
        start, end, off = _t(r.get('Workout start time')), _t(r.get('Workout end time')), _offset(r.get('Cycle timezone'))
        if not start or not end or end <= start:
            continue
        a = dict(start_local=start.strftime('%Y-%m-%d %H:%M:%S'), duration_s=float((end - start).total_seconds()),
                 sport_raw=r.get('Activity name') or '', name=r.get('Activity name') or 'WHOOP workout',
                 avg_hr=_f(r.get('Average HR (bpm)')), max_hr=_f(r.get('Max HR (bpm)')),
                 calories=_f(r.get('Energy burned (cal)')), distance_m=_f(r.get('Distance (meters)')),
                 elev_gain_m=_f(r.get('Altitude gain (meters)')))
        raw = (r.get('Activity name') or '').strip().lower()
        a['sport'] = SPORTS.get(raw) or strava_sports.sport(raw)
        if off is None:
            no_tz += 1
            sid = start.strftime('%Y%m%dT%H%M%SL')   # local time: still unique, marked as such
        else:
            utc = start - off
            a['start_utc'] = utc.strftime('%Y-%m-%d %H:%M:%S')
            sid = utc.strftime('%Y%m%dT%H%M%S')
        a = {k: v for k, v in a.items() if v not in (None, '')}
        acts.append(dict(a, uid=f'{SOURCE}:{sid}', source=SOURCE, source_id=sid))
    uids = {}
    for a in acts:   # two workouts can't start in the same second; if the export repeats one, keep the first
        uids.setdefault(a['uid'], a)
    if len(uids) < len(acts):
        warns.append(f'{len(acts) - len(uids)} repeated workouts in {WORKOUTS} were read once')
    if no_tz:
        warns.append(f'{no_tz} workouts had no readable time zone; their local time is used')
    warns.append('WHOOP exports no per-second heart rate: its workouts are summaries (average and max HR)')
    bundle = dict(schema=schema.CANONICAL_SCHEMA,
                  meta=dict(source=SOURCE, adapter=KEY, mode='full', source_detail='WHOOP data export',
                            pulled_at=datetime.fromtimestamp(os.path.getmtime(path)).isoformat(timespec='seconds')),
                  activities=list(uids.values()), hrv=hrv, rhr=rhr, sleep=sleep)
    return bundle, [], warns
