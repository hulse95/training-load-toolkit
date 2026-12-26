"""Strava bulk-export adapter: the zip from strava.com -> Settings -> My Account -> Download or delete your account.

  tl ingest ~/Downloads/export_<n>.zip
  tl ingest ~/Downloads/export_<n>.zip --option files=no      # summaries only (fast)
  tl ingest ~/Downloads/export_<n>.zip --option tz=Europe/London

Reads activities.csv for the summary of each activity and, unless files=no, its FIT/TCX/GPX file in activities/
for power and HR samples (power curve, NP) and the device's local time. Activity uids are "strava:<Activity ID>",
the same as the Strava API adapter, so an export and later API pulls update the same records.
Only training fields are read: descriptions, private notes, gear, media, other people and GPS points are not.

trim() is what gets stored (ADR 0016): the export, zipped or unzipped, cut down to activities.csv (without its
free-text and gear columns) and the activity files it names. Messages, contacts, logins, photos, routes and the
rest of the account never reach extracts/. The result is built the same way every time, so one export always
gives the same bytes, whichever form it came in, and a repeat is recognised before anything is read.
"""
import csv, hashlib, io, os, zipfile, zlib
from contextlib import contextmanager
from datetime import datetime, timezone

from trainingload.domain import ratings, schema
from trainingload.platform import parallel, unpack
from trainingload.platform.numbers import to_float
from trainingload.sources import activity_files, strava_sports

KEY = 'strava_export'
METHOD = 'export'   # how the data was got; part of the extract folder's name
SOURCE = 'strava'
EXTENSIONS = ('.zip',)
DATE_FORMATS = ('%b %d, %Y, %I:%M:%S %p', '%d %b %Y, %H:%M:%S', '%Y-%m-%d %H:%M:%S', '%b %d, %Y %I:%M:%S %p')


TRIM_NOTE = 'activities.csv (no descriptions, notes or gear) and the activity files it names; nothing else (ADR 0016)'
DROP_COLUMNS = {'activity description', 'activity private note', 'activity gear', 'bike', 'gear', 'media'}
_FIXED_TIME = (1980, 1, 1, 0, 0, 0)   # zip entries carry no real timestamps, so the same export gives the same bytes


def is_export_folder(path):
    """An unzipped Strava export (Safari unzips downloads): a folder with activities.csv at its top."""
    return os.path.isdir(path) and os.path.isfile(os.path.join(path, 'activities.csv'))


UNREADABLE = (zipfile.BadZipFile, zlib.error, OSError, EOFError, RuntimeError)   # a damaged member or file


@contextmanager
def _members(src):
    """(names, read(name) -> bytes, mtime) for a zip or an unzipped export folder; the zip is closed afterwards."""
    if os.path.isdir(src):
        names = [os.path.relpath(os.path.join(d, n), src).replace(os.sep, '/') for d, _, ns in os.walk(src) for n in ns]

        def read_(n):
            with open(os.path.join(src, *n.split('/')), 'rb') as f:
                return f.read()
        yield names, read_, os.path.getmtime(os.path.join(src, 'activities.csv'))
        return
    try:
        z = zipfile.ZipFile(src)
    except (zipfile.BadZipFile, OSError) as e:
        raise ValueError(f'not a zip file: {e}')
    with z:
        yield z.namelist(), lambda n: unpack.member(z, n), os.path.getmtime(src)


def _lists(names):
    """The members named activities.csv, the topmost first (not another list whose name ends the same)."""
    return sorted((n for n in names if n.rsplit('/', 1)[-1].lower() == 'activities.csv'), key=lambda n: n.count('/'))


def content_digest(entries):
    """A fingerprint of a trimmed export's contents, [(name, bytes)] in order: the same whatever compressed it, so an
    export is recognised again after a Python or zlib upgrade changes the zip's bytes."""
    h = hashlib.sha256()
    for name, data in entries:
        h.update(name.encode('utf-8') + b'\0' + hashlib.sha256(data).digest())
    return h.hexdigest()


def stored_digest(path):
    """content_digest of a stored trimmed zip (one written by trim())."""
    with zipfile.ZipFile(path) as z:
        return content_digest((n, z.read(n)) for n in z.namelist())


def trim(src, dest):
    """Write the training part of a Strava export (a zip, or the folder it unzips to) to dest, a zip:
    activities.csv without DROP_COLUMNS, and the activity files its Filename column names. Entries are sorted and
    carry fixed timestamps, so the same export always gives the same bytes. dest takes src's modification time
    (the export's date). An activity file that can't be read (a damaged zip member) is left out and counted.
    Returns {kept, left_out, unreadable: [names], content_sha256}."""
    with _members(src) as (names, read_, mtime):
        csvs = _lists(names)
        if not csvs:
            raise ValueError('no activities.csv: is this a Strava account export?')
        root = csvs[0][:-len('activities.csv')]
        try:
            rows = list(csv.reader(io.StringIO(read_(csvs[0]).decode('utf-8-sig'))))
        except UNREADABLE + (UnicodeDecodeError,) as e:
            raise ValueError(f'activities.csv could not be read: {e}')
        head = rows[0] if rows else []
        keep = [i for i, h in enumerate(head) if h.strip().lower() not in DROP_COLUMNS]
        fcol = next((i for i, h in enumerate(head) if h.strip() == 'Filename'), None)
        out = io.StringIO()
        w = csv.writer(out, lineterminator='\n')
        w.writerows([[r[i] if i < len(r) else '' for i in keep] for r in rows])
        by_lower = {n.lower(): n for n in names}
        wanted = sorted({by_lower[(root + r[fcol]).lower()] for r in rows[1:]
                         if fcol is not None and fcol < len(r) and r[fcol] and (root + r[fcol]).lower() in by_lower})

        def put(z, name, data):
            info = zipfile.ZipInfo(name, date_time=_FIXED_TIME)
            info.create_system, info.external_attr = 3, 0o644 << 16
            info.compress_type = zipfile.ZIP_STORED if name.lower().endswith('.gz') else zipfile.ZIP_DEFLATED
            z.writestr(info, data, compresslevel=6)
        entries, unreadable = [('activities.csv', out.getvalue().encode('utf-8'))], []
        with zipfile.ZipFile(dest, 'w') as z:
            put(z, *entries[0])
            for n in wanted:
                try:
                    data = read_(n)
                except UNREADABLE:
                    unreadable.append(n[len(root):])
                    continue
                put(z, n[len(root):], data)
                entries.append((n[len(root):], data))
    os.utime(dest, (mtime, mtime))
    return dict(kept=len(entries), left_out=len(names) - len(entries), unreadable=unreadable,
                content_sha256=content_digest(entries))


INDOOR_VARIANTS = {'ride': ('indoor_ride', 'virtual_ride'), 'run': ('treadmill_run', 'virtual_run')}


def _num(x):
    return to_float(x, thousands=True)   # Strava writes 1,234.5 in some locales


def _date(s):
    for f in DATE_FORMATS:
        try:
            return datetime.strptime(s.strip(), f).replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    raise ValueError(f'unrecognised Activity Date "{s}"')


READS_IN_PARALLEL = True   # its activity files are read in worker processes: sources.reads_in_parallel
PARALLEL_MIN_FILES = 64   # fewer files than this are read here: starting worker processes would cost more
_OPEN_ZIP = None           # a worker's open export: (path, ZipFile), kept for the rest of its share of the files


def _parse_from(z, name, options):
    """One activity file in the open zip -> (activities, problems, failed). A file that can't be read (a damaged
    member, a malformed file) fails alone; problems found before it failed are kept."""
    mine = []
    try:
        return activity_files.parse(name, unpack.member(z, name), options, mine), mine, False
    except Exception:   # noqa: BLE001 - a malformed file of any kind fails alone
        return [], mine, True


def _parse_member(job):
    """In a worker: (zip path, member, options) -> _parse_from, opening the zip once per process."""
    global _OPEN_ZIP
    path, name, options = job
    if _OPEN_ZIP is None or _OPEN_ZIP[0] != path:
        if _OPEN_ZIP is not None:
            _OPEN_ZIP[1].close()
        _OPEN_ZIP = (path, zipfile.ZipFile(path))
    return _parse_from(_OPEN_ZIP[1], name, options)


def read(path, options, progress=None):
    try:
        z = zipfile.ZipFile(path)
    except zipfile.BadZipFile as e:
        return None, [f'not a zip file: {e}'], []
    with z:
        return _read(z, path, options, progress)


def _read(z, path, options, progress):
    errs, warns = [], []
    names = z.namelist()
    csvs = _lists(names)
    if not csvs:
        return None, ['no activities.csv in the zip: is this a Strava account export?'], []
    root = csvs[0][:-len('activities.csv')]
    rows = list(csv.reader(io.StringIO(unpack.member(z, csvs[0]).decode('utf-8-sig'), newline=None)))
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
    acts, file_errors, est_power, problems, relative, timeless = [], 0, 0, [], 0, 0
    rows_in = []   # (summary, file named, its member) in activities.csv order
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
                 sport=strava_sports.sport(sp_raw), sport_raw=sp_raw, name=col(r, 'Activity Name', last=False),
                 duration_s=_num(col(r, 'Elapsed Time', last=False)), moving_s=_num(col(r, 'Moving Time')),
                 distance_m=(dist * 1000 if km_only else dist) if dist is not None else None,
                 elev_gain_m=_num(col(r, 'Elevation Gain')), avg_hr=_num(col(r, 'Average Heart Rate')),
                 max_hr=_num(col(r, 'Max Heart Rate')), avg_power_w=avg_w, np_w=np_w, calories=_num(col(r, 'Calories')),
                 **ratings.convert('strava', _num(col(r, 'Perceived Exertion'))))
        fn = col(r, 'Filename') if use_files else None
        rows_in.append((a, fn, member.get((root + fn).lower()) if fn else None, col(r, 'Activity ID').strip()))
    if errs:
        return None, errs, warns
    # the activity files, read in worker processes when there are many (parallel.py); results in this order
    jobs = [(path, m, options) for _, _, m, _ in rows_in if m]
    parsed_files = parallel.map_ordered(_parse_member, jobs, min_items=PARALLEL_MIN_FILES, chunksize=8,
                                        local=lambda job: _parse_from(z, job[1], job[2]))
    for n_row, (a, fn, m, aid) in enumerate(rows_in, start=1):
        if progress:
            progress(n_row, len(rows_in))
        if fn:
            parsed, mine, failed = next(parsed_files) if m else ([], [], False)
            file_errors += failed
            undated = [p for p in mine if 'no date' in p]
            problems += [f'{fn}: {p}' for p in mine if p not in undated]
            relative += bool(undated)
            if parsed:
                f = parsed[0]
                if f.get('start_utc'):   # device clock and offset; a file with no date keeps activities.csv's time
                    a['start_utc'], a['start_local'] = f['start_utc'], f['start_local']
                if f.get('sport') in INDOOR_VARIANTS.get(a['sport'], ()):
                    a['sport'] = f['sport']   # the export has no trainer flag; the device's file knows (ADR 0039)
                for k in ('streams', 'vendor_tss', 'np_w', 'avg_power_w', 'intensity_factor', 'avg_hr', 'max_hr',
                          'elev_gain_m', 'duration_s', 'moving_s', 'recorded', 'device', 'power_meter', 'power_meter_id',
                          'avg_temp_c', 'max_temp_c', *(() if ratings.rated(a) else ratings.FIELDS)):
                    if a.get(k) is None and f.get(k) is not None:
                        a[k] = f[k]
        if a['duration_s'] is None:
            a['duration_s'] = a['moving_s']
        if a['duration_s'] is None:
            timeless += 1
            continue
        acts.append(activity_files.finish(a, SOURCE, aid))
    if timeless:
        warns.append(f'{timeless} activities have no duration, in activities.csv or a file, and were left out')
    if est_power:
        warns.append(f'{est_power} activities had Strava-estimated power (no power meter); ignored')
    if problems:
        warns.append(f'{len(problems)} activity files are damaged and were read as far as possible, e.g. '
                     + '; '.join(problems[:3]))
    if relative:
        warns.append(f'{relative} activity files had no date (a clock counting from switch-on, as some indoor apps '
                     "write); their time comes from activities.csv, in time zone " + options['tz'])
    if file_errors:
        warns.append(f'{file_errors} activity files could not be read; their summaries from activities.csv are used')
    if not use_files:
        warns.append(f"files=no: summaries only, local time from time zone {options['tz']}")
    bundle = dict(schema=schema.CANONICAL_SCHEMA,
                  meta=dict(source=SOURCE, adapter=KEY, mode='full', source_detail='Strava account export',
                            pulled_at=datetime.fromtimestamp(os.path.getmtime(path)).isoformat(timespec='seconds')),
                  activities=acts)
    return bundle, [], warns
