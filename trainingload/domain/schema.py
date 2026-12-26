"""Canonical data model: the only shape the master dataset, analysis and dashboard read.

Every source (Garmin, Strava, FIT files, CSV, an agent using an MCP connector, ...) is turned into a
canonical bundle by an adapter in trainingload/sources/. docs/SCHEMA.md documents the format for adapter authors.

Canonical bundle (schema 2)
  {"schema": 2,
   "meta": {"source": "strava", "adapter": "canonical", "pulled_at": ISO, "mode": "full|incremental", "since": date|null},
   "activities": [activity, ...],
   "hrv": [row, ...], "rhr": [row, ...], "sleep": [row, ...], "weight": [row, ...],   # optional, keyed by "date"
   "thresholds": {...} | null}                                      # optional snapshot
"""
import math, re
from datetime import date, datetime, timezone

CANONICAL_SCHEMA = 2
MASTER_SCHEMA = 4   # 3: daily rows keyed by (date, source); 4: every record carries when it was observed, and the
                    #    master records which manifest state it was built from

# ---------------------------------------------------------------- activities
# field -> (type, required). Units are SI-ish and named in the field: _s seconds, _m metres, _w watts.
ACTIVITY_FIELDS = {
    'uid':              (str,   True),   # "<source>:<source_id>", unique across all sources
    'source':           (str,   True),   # short source key: garmin, strava, fit, ...
    'source_id':        (str,   True),   # the source's own activity id
    'start_local':      (str,   True),   # "YYYY-MM-DD HH:MM:SS", athlete's local time
    'day_only':         (bool,  False),  # true when the source gives the day but no time: start_local is then noon (ADR 0105)
    'start_utc':        (str,   False),  # "YYYY-MM-DD HH:MM:SS", UTC
    'sport':            (str,   True),   # one of SPORTS below
    'sport_raw':        (str,   False),  # the source's own type name, kept for reference
    'name':             (str,   False),
    'duration_s':       (float, True),   # elapsed time
    'moving_s':         (float, False),
    'signal_gap_s':     (float, False),  # seconds under way that moving_s leaves out: the distance signal was lost (ADR 0043)
    'elapsed_s':        (float, False),  # start to finish with stops, where duration_s leaves them out (Garmin's timer)
    'distance_m':       (float, False),
    'elev_gain_m':      (float, False),
    'avg_hr':           (float, False),
    'max_hr':           (float, False),
    'hr_close_10min':   (float, False),  # average HR over the last 10 minutes (sessions of 15 min or more): benchmarks
    'avg_power_w':      (float, False),
    'np_w':             (float, False),  # normalised power
    'intensity_factor': (float, False),
    'vendor_tss':       (float, False),  # power-based TSS as reported by the source, if any
    'mean_max_power':   (dict,  False),  # {"<seconds>": watts}, best average power per duration
    'calories':         (float, False),
    'race':             (bool,  False),  # true when the source marks it as a race (Garmin event type, Strava workout type)
    'rpe':              (float, False),  # the athlete's session RPE, 0-10: scores the session when no TSS is given (ADR 0036)
    'rated_effort':     (float, False),  # how hard the athlete rated it at the source, 0-10: shown, never scored (ADR 0092)
    'rated_feel':       (float, False),  # and how they felt: 1 very weak, 2 weak, 3 normal, 4 strong, 5 very strong
    'rated_source':     (str,   False),  # where they rated it: garmin, strava, ... (ADR 0101); ingest fills in the source
    'manual_tss':       (float, False),  # the athlete's own TSS for the session: scores it ahead of everything (ADR 0036)
    'recorded':         (list,  False),  # the data types its samples hold, from RECORDED (ADR 0043)
    'device':           (str,   False),  # the model it was recorded on, never a serial number (ADR 0043)
    'power_meter':      (str,   False),  # the sensor its power came from, as far as the file names it (ADR 0056)
    'power_meter_id':   (str,   False),  # which of your meters: a 4-character code, not its serial number (ADR 0059)
    'avg_temp_c':       (float, False),  # at the device, once it has settled: the air's, not the body's (ADR 0058)
    'max_temp_c':       (float, False),
    'streams':          (dict,  False),  # optional raw samples, reduced at ingest (see STREAM_KEYS), never stored
}
# streams: equal-length lists. "time" = seconds from start (omit for 1 Hz samples). At ingest the toolkit computes
# avg_power_w, np_w, mean_max_power, avg_hr and max_hr from them where the activity doesn't already have them.
STREAM_KEYS = ('time', 'watts', 'heartrate')
RECORDED = ('hr', 'power', 'cadence', 'speed', 'distance', 'altitude', 'temp')   # position is never read (ADR 0030)
NOT_NEGATIVE = ('duration_s', 'moving_s', 'elapsed_s', 'distance_m')   # a negative one would score a negative load
ABOUT_RECORDING = ('day_only', 'recorded', 'device', 'power_meter', 'power_meter_id', 'signal_gap_s', 'avg_temp_c', 'max_temp_c')   # true of one recording only: not counted as data, nor lent to another

# canonical sport -> analysis group (bike / run / swim / low / other). A group picks how a session is scored
# (domain/load.py: which thresholds apply, the flat-rate fallback) and how volume is reported.
# "other" is the source saying "unspecified activity"; it has always counted as light (low) activity.
# Sports a source can't classify become "unknown" (group other) and keep their name in sport_raw.
SPORTS = {
    'ride': 'bike', 'virtual_ride': 'bike', 'indoor_ride': 'bike', 'mtb_ride': 'bike', 'gravel_ride': 'bike',
    'ebike_ride': 'bike',
    'run': 'run', 'trail_run': 'run', 'treadmill_run': 'run', 'track_run': 'run', 'virtual_run': 'run',
    'walk': 'low', 'hike': 'low', 'yoga': 'low', 'pilates': 'low', 'breathwork': 'low', 'horse_riding': 'low',
    'other': 'low',
    'swim': 'swim', 'open_water_swim': 'swim', 'row': 'other', 'strength': 'other', 'alpine_ski': 'other',
    'nordic_ski': 'other', 'snowshoe': 'other', 'racket': 'other', 'elliptical': 'other', 'climb': 'other',
    'unknown': 'other',
}
INDOOR_RIDES = {'virtual_ride', 'indoor_ride'}
GROUPS = ('bike', 'run', 'swim', 'low', 'other')   # in reporting order (the same list as athlete/config_checks.GROUPS)
# the aerobic-efficiency trend uses only comparable sessions: road-style rides (no MTB/gravel noise) and road or
# track runs (no trail runs; no treadmill, whose speed depends on its calibration)
EF_SPORTS = {'ride', 'virtual_ride', 'indoor_ride'}
EF_RUN_SPORTS = {'run', 'track_run'}

# ---------------------------------------------------------------- daily datasets
# one row per date. Only "date" plus the first value column are needed; the rest are optional and may be blank.
DAILY = {
    'hrv': ['date', 'last_night_avg', 'weekly_avg', 'baseline_low', 'baseline_high', 'status'],
    'rhr': ['date', 'resting_hr', 'min_avg_hr', 'max_avg_hr'],
    'sleep': ['date', 'sleep_score', 'quality', 'total_min', 'deep_min', 'light_min', 'rem_min', 'awake_min', 'need_min',
              'bedtime', 'wake_time', 'avg_hr', 'respiration', 'body_battery_change'],
    # a day's latest weigh-in, and its lowest and highest when there were several (ADR 0037). kg, body fat/water in %
    'weight': ['date', 'weight_kg', 'min_kg', 'max_kg', 'entries', 'bmi', 'body_fat_pct', 'body_water_pct',
               'muscle_mass_kg', 'bone_mass_kg'],
}
DAILY_PROVENANCE = ['source', 'extract_id', 'observed_at']   # appended to each master CSV


def observed_at(pulled_at, fallback):
    """When a bundle's data was observed at its source, as a sortable UTC time 'YYYY-MM-DDTHH:MM:SSZ'.
    pulled_at is the bundle's meta.pulled_at (validated ISO; a time without an offset is local time); fallback (the
    ingest time) is used when it is missing. The master orders competing values by this, not by ingest order."""
    for v in (pulled_at, fallback):
        if not v:
            continue
        s = str(v).strip().replace('Z', '+00:00')
        try:
            t = datetime.fromisoformat(s if len(s) > 10 else s + 'T00:00:00')
        except ValueError:
            continue
        return t.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    return ''


def bundle_observed(meta, ingested_at):
    """observed_at of a whole bundle. One marked fills_only (a Garmin account export, whose units are undocumented) counts as
    observed before everything, '': it adds what the source hasn't given otherwise and never replaces it (ADR 0105)."""
    return '' if meta.get('fills_only') else observed_at(meta.get('pulled_at'), ingested_at)


# text columns; every other daily column is a number (or blank)
DAILY_TEXT = {'hrv': {'status'}, 'rhr': set(), 'sleep': {'quality', 'bedtime', 'wake_time'}, 'weight': set()}

# ---------------------------------------------------------------- thresholds
THRESHOLD_FIELDS = ('ftp_w', 'ftp_date', 'lthr', 'resting_hr', 'max_hr', 'weight_kg',
                    'run_ftp_w', 'run_ftp_date', 'run_lthr', 'run_threshold_pace', 'swim_css')
# run_threshold_pace: seconds per km; swim_css: seconds per 100 m (critical swim speed)
THRESHOLD_NUMBERS = ('ftp_w', 'lthr', 'resting_hr', 'max_hr', 'weight_kg', 'run_ftp_w', 'run_lthr',
                     'run_threshold_pace', 'swim_css')

SOURCE_KEY = re.compile(r'^[a-z][a-z0-9_]*$')        # also names files and uids, so no separators or dots
DATE = re.compile(r'^\d{4}-\d{2}-\d{2}$')
CLOCK = re.compile(r'^\d{2}:\d{2}:\d{2}$')
MODES = (None, 'full', 'incremental')


_CONTROL = re.compile(r'[\x00-\x1f\x7f-\x9f]+')   # ESC among them: a terminal reads what follows it as a command


def clean_text(v):
    """Text from outside (an activity's name, a device's, a calendar title) without control characters, on one line."""
    return ' '.join(_CONTROL.sub(' ', v).split()) if isinstance(v, str) and _CONTROL.search(v) else v


def clean_bundle(bundle):
    """A valid bundle with every text in its activities and daily rows cleaned (clean_text)."""
    tidy = lambda row: {k: clean_text(v) for k, v in row.items()}
    return {**bundle, 'activities': [tidy(a) for a in bundle['activities']],
            **{k: [tidy(r) for r in bundle[k]] for k in DAILY if bundle.get(k)}}


def sport_group(sport, overrides=None):
    return (overrides or {}).get(sport) or SPORTS.get(sport, 'other')


def _is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


_SAMPLE_TYPES = frozenset((int, float, type(None)))   # a stream sample: a JSON number or null (bool is its own type)


def _is_date(v):
    """'YYYY-MM-DD', and a day that exists."""
    if not (isinstance(v, str) and DATE.match(v)):
        return False
    try:
        date.fromisoformat(v)
        return True
    except ValueError:
        return False


def _is_time(v):
    """'HH:MM:SS', and a time that exists."""
    try:
        return bool(CLOCK.match(v)) and bool(datetime.strptime(v, '%H:%M:%S'))
    except ValueError:
        return False


def _numeric(v):
    """A JSON number, or a numeric string (CSV values), or blank."""
    if v is None or v == '' or _is_num(v):
        return True
    try:
        return isinstance(v, str) and math.isfinite(float(v))
    except (TypeError, ValueError):
        return False


def _limited(errs, label, problems, limit=5):
    errs += [f'{label}: {p}' for p in problems[:limit]]
    if len(problems) > limit:
        errs.append(f'{label}: ... {len(problems) - limit} more')


def validate(bundle):
    """Check a canonical bundle. Returns (errors, warnings); any error rejects the bundle.
    Everything stored in the master is checked here, because an extract is immutable: a bad value that got in
    would come back on every rebuild."""
    errs, warns = [], []
    if not isinstance(bundle, dict):
        return ['bundle must be a JSON object'], warns
    if bundle.get('schema') != CANONICAL_SCHEMA:
        errs.append(f"canonical schema {bundle.get('schema')} != {CANONICAL_SCHEMA}")
    meta, acts = bundle.get('meta') or {}, bundle.get('activities')
    if not isinstance(meta, dict):
        return errs + ['meta must be an object'], warns
    _check_meta(meta, errs)
    if not isinstance(acts, list):
        errs.append('activities missing or not a list')
        return errs, warns
    if any(not isinstance(a, dict) for a in acts):
        errs.append(f'{sum(not isinstance(a, dict) for a in acts)} activities are not objects')
        return errs, warns
    _check_activities(acts, meta, errs, warns)
    _check_daily(bundle, errs, warns)
    _check_thresholds(bundle.get('thresholds'), errs)
    return errs, warns


def _check_meta(meta, errs):
    if not meta.get('source'):
        errs.append('meta.source missing (short source key, e.g. "strava")')
    elif not (isinstance(meta['source'], str) and SOURCE_KEY.match(meta['source'])):
        errs.append(f"meta.source {meta['source']!r}: lowercase letters, digits and _ only, starting with a letter")
    pa = meta.get('pulled_at')
    if pa is not None and not (isinstance(pa, str) and _is_date(pa[:10]) and (len(pa) == 10 or pa[10] in 'T ')):
        errs.append(f'meta.pulled_at {pa!r}: expected an ISO date-time, e.g. "2026-12-06T08:00:00"')
    span = meta.get('activity_days')
    if span is not None and not (isinstance(span, list) and len(span) == 2 and all(_is_date(x) for x in span)):
        errs.append(f'meta.activity_days {span!r}: expected the first and last day, ["YYYY-MM-DD", "YYYY-MM-DD"]')
    if meta.get('mode') not in MODES:
        errs.append(f"meta.mode {meta.get('mode')!r}: expected \"full\", \"incremental\" or absent")
    for k in ('since', *(f'{d}_since' for d in DAILY)):
        if meta.get(k) is not None and not _is_date(meta[k]):
            errs.append(f'meta.{k} {meta[k]!r}: expected "YYYY-MM-DD" or null')
    # daily datasets this pull checked completely from <name>_since to its pull date: rows it lacks there are gone
    done = meta.get('complete')
    if done is not None and not (isinstance(done, list) and all(d in DAILY and meta.get(f'{d}_since') for d in done)):
        errs.append(f'meta.complete {done!r}: expected a list of daily datasets, each with its meta.<name>_since')


def _check_activities(acts, meta, errs, warns):
    uids = [a.get('uid') for a in acts]
    if len(uids) != len(set(uids)):
        errs.append(f'{len(uids) - len(set(uids))} duplicate activity uids inside bundle')
    bad = [(a.get('uid'), issues) for a in acts if (issues := _activity_issues(a, meta))]
    errs.extend(f'activity {clean_text(uid)}: ' + '; '.join(issues) for uid, issues in bad[:5])
    if len(bad) > 5:
        errs.append(f'... {len(bad) - 5} more invalid activities')
    unknown = sorted({a.get('sport_raw') or '?' for a in acts if a.get('sport') == 'unknown'})
    if unknown:
        warns.append(f'unclassified activity types counted as "unknown" (group other): {unknown}')
    since = meta.get('since')
    if since and acts and _is_date(since):
        carried = set(meta.get('backfilled') or [])   # older activities a tranche fetched samples for, on purpose
        early = [a for a in acts if isinstance(a.get('start_local'), str) and a['start_local'][:10] < since
                 and a.get('uid') not in carried]
        if early:
            warns.append(f'{len(early)} activities start before since={since} (kept)')


def _activity_issues(a, meta):
    """What is wrong with one activity."""
    issues = []
    miss = [k for k, (_, req) in ACTIVITY_FIELDS.items() if req and a.get(k) in (None, '')]
    if miss:
        issues.append(f'missing {miss}')
    wrong = [k for k, (t, _) in ACTIVITY_FIELDS.items() if a.get(k) is not None
             and not (_is_num(a[k]) if t is float else isinstance(a[k], t))]
    if wrong:
        issues.append(f'wrong type for {wrong} (numbers must be JSON numbers, not strings)')
    if a.get('uid') != f"{a.get('source')}:{a.get('source_id')}":
        issues.append("uid must be '<source>:<source_id>'")
    elif clean_text(a['uid']) != a['uid']:   # refused, not cleaned: it is what corrections and links refer to
        issues.append("source_id can't hold control characters")
    elif meta.get('source') and a.get('source') != meta['source']:   # it would overwrite the other source's record
        issues.append(f"source {a.get('source')!r} must be the same as meta.source ({meta['source']!r})")
    below = [k for k in NOT_NEGATIVE if _is_num(a.get(k)) and a[k] < 0]
    if below:
        issues.append(f"{', '.join(below)} can't be negative")
    st = a.get('streams')
    if isinstance(st, dict):
        bad = [k for k in st if k not in STREAM_KEYS]
        lens = {len(v) for v in st.values() if isinstance(v, list)}
        if bad:
            issues.append(f'streams: unknown keys {bad} (use {list(STREAM_KEYS)})')
        if len(lens) > 1 or any(not isinstance(v, list) for v in st.values()):
            issues.append('streams: every stream must be a list, all the same length')
        elif not all(_SAMPLE_TYPES.issuperset(map(type, v)) for v in st.values()):
            issues.append('streams: samples must be numbers or null')
        elif isinstance(st.get('time'), list) and any(t is None for t in st['time']):
            issues.append('streams: time must be a number at every sample (other streams may have nulls)')
    for k in ('start_local', 'start_utc'):
        v = a.get(k)
        if isinstance(v, str) and not (_is_date(v[:10]) and (len(v) == 10 or (len(v) == 19 and v[10] == ' ' and _is_time(v[11:])))):
            issues.append(f"{k} must be 'YYYY-MM-DD HH:MM:SS', a real date and time")
    if isinstance(a.get('recorded'), list) and any(x not in RECORDED for x in a['recorded']):
        issues.append(f'recorded: use only {list(RECORDED)}')
    if _is_num(a.get('rpe')) and not 0 <= a['rpe'] <= 10:
        issues.append('rpe must be from 0 to 10')
    for k, lo, hi in (('rated_effort', 0, 10), ('rated_feel', 1, 5)):
        if _is_num(a.get(k)) and not lo <= a[k] <= hi:   # another platform's scale, not converted
            issues.append(f'{k} must be from {lo} to {hi}')
    if _is_num(a.get('manual_tss')) and not 0 <= a['manual_tss'] <= 1000:
        issues.append('manual_tss must be from 0 to 1000')
    if a.get('sport') and a['sport'] not in SPORTS:
        issues.append(f"sport '{clean_text(a['sport'])}' is not canonical; use one of schema.SPORTS or 'unknown' "
                      "(keep the source's name in sport_raw)")
    return issues


def _check_daily(bundle, errs, warns):
    for k, cols in DAILY.items():
        rows = bundle.get(k) or []
        if not isinstance(rows, list):
            errs.append(f'{k} is not a list')
            continue
        bad = []
        for r in rows:
            if not isinstance(r, dict):
                bad.append(f'row {r!r} is not an object')
            elif not _is_date(r.get('date')):
                bad.append(f"date {r.get('date')!r}: expected \"YYYY-MM-DD\"")
            else:
                wrong = [c for c in cols[1:] if c not in DAILY_TEXT[k] and not _numeric(r.get(c))]
                if wrong:
                    bad.append(f"{r['date']}: {wrong} must be numbers or blank")
        _limited(errs, k, bad)
        if not bad and len({r['date'] for r in rows}) != len(rows):
            warns.append(f'{k}: duplicate dates inside bundle (last one wins)')


def _check_thresholds(th, errs):
    if th is not None and not isinstance(th, dict):
        errs.append('thresholds must be an object or null')
    elif th:
        bad = [f'{f} {th[f]!r} must be a number' for f in THRESHOLD_NUMBERS if th.get(f) is not None and not _is_num(th[f])]
        for f in ('ftp_date', 'run_ftp_date'):   # read as dates by the threshold series on every analysis
            if th.get(f) is not None and not (isinstance(th[f], str) and _is_date(th[f][:10])):
                bad.append(f"{f} {th[f]!r} must be \"YYYY-MM-DD\"")
        _limited(errs, 'thresholds', bad)


# Web pages for one activity, by source. Only numeric ids are linked: a FIT/TCX/GPX file filed under one of these
# source names has a time-based id (e.g. 20261206T070000) that is not the platform's, so it gets no link.
ACTIVITY_PAGES = {
    'garmin': 'https://connect.garmin.com/modern/activity/{id}',
    'strava': 'https://www.strava.com/activities/{id}',
}


def activity_url(uid):
    """'garmin:123' -> the activity's page on Garmin Connect; None when the source has no web page for it."""
    source, _, sid = uid.partition(':')
    page = ACTIVITY_PAGES.get(source)
    return page.format(id=sid) if page and sid.isdigit() else None
