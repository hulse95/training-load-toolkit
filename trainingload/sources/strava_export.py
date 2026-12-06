"""Strava bulk-export adapter: the zip from strava.com -> Settings -> My Account -> Download or delete your account.

  python3 scripts/ingest.py ingest ~/Downloads/export_<n>.zip
  python3 scripts/ingest.py ingest ~/Downloads/export_<n>.zip --option files=no      # summaries only (fast)
  python3 scripts/ingest.py ingest ~/Downloads/export_<n>.zip --option tz=Europe/London

Reads activities.csv for the summary of each activity and, unless files=no, its FIT/TCX/GPX file in activities/
for power and HR samples (power curve, NP) and the device's local time. Activity uids are "strava:<Activity ID>",
the same as the Strava API adapter, so an export and later API pulls update the same records.
Only training fields are read: descriptions, private notes, gear, media, other people and GPS points are not.
"""
import csv, io, os, zipfile
from datetime import datetime, timezone

from trainingload.domain import schema
from trainingload.platform.numbers import to_float
from trainingload.sources import activity_files, strava_api

KEY = 'strava_export'
SOURCE = 'strava'
EXTENSIONS = ('.zip',)
DATE_FORMATS = ('%b %d, %Y, %I:%M:%S %p', '%d %b %Y, %H:%M:%S', '%Y-%m-%d %H:%M:%S', '%b %d, %Y %I:%M:%S %p')


def _num(x):
    return to_float(x, thousands=True)   # Strava writes 1,234.5 in some locales


def _date(s):
    for f in DATE_FORMATS:
        try:
            return datetime.strptime(s.strip(), f).replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    raise ValueError(f'unrecognised Activity Date "{s}"')


def read(path, options):
    errs, warns = [], []
    try:
        z = zipfile.ZipFile(path)
    except zipfile.BadZipFile as e:
        return None, [f'not a zip file: {e}'], []
    names = z.namelist()
    csvs = sorted((n for n in names if n.lower().endswith('activities.csv')), key=lambda n: n.count('/'))
    if not csvs:
        return None, ['no activities.csv in the zip: is this a Strava account export?'], []
    root = csvs[0][:-len('activities.csv')]
    rows = list(csv.reader(io.TextIOWrapper(z.open(csvs[0]), encoding='utf-8-sig')))
    if not rows:
        return None, ['activities.csv is empty'], []
    head, idx = rows[0], {}
    for i, h in enumerate(head):
        idx.setdefault(h.strip(), []).append(i)
    need = [c for c in ('Activity ID', 'Activity Date', 'Activity Type', 'Elapsed Time') if c not in idx]
    if need:
        return None, [f'activities.csv lacks columns {need}'], []
    # Strava repeats some headers: the first "Distance" is in the display unit (km or mi), the last in metres
    km_only = len(idx.get('Distance', [])) == 1
    if km_only:
        warns.append('activities.csv has one Distance column; read as kilometres')

    def col(r, name, last=True):
        ix = idx.get(name)
        if not ix:
            return None
        i = ix[-1] if last else ix[0]
        return r[i] if i < len(r) and r[i] != '' else None

    tz = activity_files.resolve_tz(options)
    use_files = str(options.setdefault('files', 'yes')).lower() not in ('no', 'false', '0')
    member = {n.lower(): n for n in names}
    acts, file_errors, est_power, problems = [], 0, 0, []
    for r in rows[1:]:
        if not r or not col(r, 'Activity ID'):
            continue
        try:
            utc = _date(col(r, 'Activity Date'))
        except ValueError as e:
            errs.append(str(e))
            break
        dist = _num(col(r, 'Distance'))
        np_w, avg_w = _num(col(r, 'Weighted Average Power')), _num(col(r, 'Average Watts'))
        if avg_w and not np_w:
            est_power += 1      # Strava's estimate for rides without a power meter: not used
            avg_w = None
        sp_raw = col(r, 'Activity Type')
        a = dict(start_utc=utc.strftime('%Y-%m-%d %H:%M:%S'), start_local=utc.astimezone(tz).strftime('%Y-%m-%d %H:%M:%S'),
                 sport=strava_api.sport(sp_raw), sport_raw=sp_raw, name=col(r, 'Activity Name', last=False),
                 duration_s=_num(col(r, 'Elapsed Time', last=False)), moving_s=_num(col(r, 'Moving Time')),
                 distance_m=(dist * 1000 if km_only else dist) if dist is not None else None,
                 elev_gain_m=_num(col(r, 'Elevation Gain')), avg_hr=_num(col(r, 'Average Heart Rate')),
                 max_hr=_num(col(r, 'Max Heart Rate')), avg_power_w=avg_w, np_w=np_w, calories=_num(col(r, 'Calories')))
        fn = col(r, 'Filename')
        if use_files and fn:
            m = member.get((root + fn).lower())
            mine = []
            try:
                parsed = activity_files.parse(m, z.read(m), options, mine) if m else []
            except Exception:
                parsed, file_errors = [], file_errors + 1
            problems += [f'{fn}: {p}' for p in mine]
            if parsed:
                f = parsed[0]
                a['start_utc'], a['start_local'] = f['start_utc'], f['start_local']   # device clock and offset
                for k in ('streams', 'vendor_tss', 'np_w', 'avg_power_w', 'intensity_factor', 'avg_hr', 'max_hr',
                          'elev_gain_m', 'moving_s'):
                    if a.get(k) is None and f.get(k) is not None:
                        a[k] = f[k]
        acts.append(activity_files.finish(a, SOURCE, col(r, 'Activity ID').strip()))
    if est_power:
        warns.append(f'{est_power} activities had Strava-estimated power (no power meter); ignored')
    if problems:
        warns.append(f'{len(problems)} activity files are damaged and were read as far as possible, e.g. '
                     + '; '.join(problems[:3]))
    if file_errors:
        warns.append(f'{file_errors} activity files could not be read; their summaries from activities.csv are used')
    if not use_files:
        warns.append(f"files=no: summaries only, local time from time zone {options['tz']}")
    if errs:
        return None, errs, warns
    bundle = dict(schema=schema.CANONICAL_SCHEMA,
                  meta=dict(source=SOURCE, adapter=KEY, mode='full', source_detail='Strava account export',
                            pulled_at=datetime.fromtimestamp(os.path.getmtime(path)).isoformat(timespec='seconds')),
                  activities=acts)
    return bundle, [], warns
